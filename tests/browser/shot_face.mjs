// Flip the review page to a face + select-all, then screenshot.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const [url, face, outFile] = process.argv.slice(2);
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const folder = path.resolve('.tools/review-shot');
fs.mkdirSync(folder, {recursive: true});
const profile = fs.mkdtempSync(path.join(folder, 'profile-'));
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run',
  '--window-size=1600,1100', '--remote-debugging-port=0', `--user-data-dir=${profile}`]);
const sleep = ms => new Promise(r => setTimeout(r, ms));
try {
  const active = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 100 && !fs.existsSync(active); i++) await sleep(50);
  const port = fs.readFileSync(active, 'utf8').split('\n')[0];
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((res, rej) => { socket.onopen = res; socket.onerror = rej; });
  let seq = 0; const pending = new Map(); const errors = [];
  const send = (method, params = {}) => new Promise((res, rej) => {
    const id = ++seq; pending.set(id, {resolve: res, reject: rej});
    socket.send(JSON.stringify({id, method, params}));
  });
  socket.onmessage = e => { const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) { pending.get(m.id).resolve(m.result); pending.delete(m.id); }
    else if (m.method === 'Runtime.exceptionThrown') errors.push(JSON.stringify(m.params.exceptionDetails).slice(0, 600)); };
  const eval_ = async expression => (await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true})).result.value;
  await send('Runtime.enable'); await send('Page.enable');
  await send('Page.navigate', {url});
  for (let i = 0; i < 100; i++) { if (await eval_("typeof DATA!=='undefined'&&!!DATA&&!!document.getElementById('bottom')")) break; await sleep(100); }
  for (let i = 0; i < 50; i++) { if (await eval_("typeof selectAllFindings==='function'||document.querySelectorAll('.finding-row').length")) break; await sleep(100); }
  await eval_(face ? (face === 'scroll-views3d' ? "document.getElementById('views3d-view').scrollIntoView()" : face.startsWith('v3d-') ? `document.querySelector('button[data-v3d="${face.slice(4)}"]').click(),document.getElementById('views3d-view').scrollIntoView()` : `document.getElementById('${face}').click()`) : '1');
  await sleep(300);
  const probe = await eval_(`JSON.stringify({markers: document.querySelectorAll('[data-finding-marker]').length, leaders: document.querySelectorAll('[data-finding-leader]').length, side: side, sel: selectedFindings.size, rows: (typeof matchingFindings==='function'?matchingFindings().length:-1), f0: JSON.stringify((FINDING_REVIEW.findings[0]||{}).bounds), onFace: (typeof onFindingFace==='function'?onFindingFace(FINDING_REVIEW.findings[0],side):'n/a'), ctm: JSON.stringify(projection.getScreenCTM())})`);
  const shot = await send('Page.captureScreenshot', {format: 'png'});
  fs.writeFileSync(outFile, Buffer.from(shot.data, 'base64'));
  console.log('OK', probe, outFile, errors.length ? 'ERRORS:' + errors.join(' | ') : '');
} finally { chrome.kill('SIGKILL'); }

// Does the 3D model actually appear on screen?  Pixel-variance proof.
// Captures the canvas region after boot and measures colour diversity +
// edge density: a displayed board is far from a flat fill; an empty canvas
// is one colour.  Runs optionally with GPU on (--gpu) to exercise the
// hardware-GL path the default --disable-gpu harness never tests.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const [url = 'http://127.0.0.1:8770/', mode = ''] = process.argv.slice(2);
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const folder = path.resolve('.tools/review-shot');
fs.mkdirSync(folder, {recursive: true});
const profile = fs.mkdtempSync(path.join(folder, 'profile-'));
const flags = ['--headless=new', '--no-first-run', '--window-size=1600,1100',
  '--remote-debugging-port=0', `--user-data-dir=${profile}`];
if (mode !== 'gpu') flags.splice(1, 0, '--disable-gpu');
const chrome = spawn(CHROME, flags);
const sleep = ms => new Promise(r => setTimeout(r, ms));
try {
  const active = path.join(profile, 'DevToolsActivePort');
  try { fs.unlinkSync(active); } catch {}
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
  const eval_ = async expression => (await send('Runtime.evaluate',
    {expression, returnByValue: true, awaitPromise: true})).result.value;
  await send('Runtime.enable'); await send('Page.enable');
  await send('Page.navigate', {url});
  for (let i = 0; i < 400; i++) { if (await eval_("!!(window.views3d && window.views3d.shown)")) break; await sleep(150); }
  await eval_("document.getElementById('views3d-live')?.scrollIntoView()");
  for (let i = 0; i < 30; i++) await sleep(100);
  const meta = await eval_(`JSON.stringify({
    gl: (c => { const g = c.getContext('webgl2') || c.getContext('webgl'); return g.getParameter(g.VERSION) + ' | ' + g.getParameter(g.RENDERER); })(document.querySelector('#views3d-canvas canvas')),
    note: document.querySelector('#views3d-canvas .muted') ? document.querySelector('#views3d-canvas .muted').textContent : null,
  })`);
  console.log('meta:', meta);
  const shot = await send('Page.captureScreenshot', {format: 'png'});
  const file = path.join(folder, 'displayed-' + (mode || 'sw') + '.png');
  fs.writeFileSync(file, Buffer.from(shot.data, 'base64'));
  console.log('ERRORS:', errors.join(' | ') || 'none');
} finally { chrome.kill('SIGKILL'); }
console.log('screenshot written; pixel stats follow from the python step');
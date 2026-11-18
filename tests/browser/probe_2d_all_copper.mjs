// Screenshot of the served 2D board with every copper route layer and every
// pour switched on, so the page can be compared by eye with KiCad's own render
// of the same board.  Usage: node probe_2d_all_copper.mjs <url> [out.png]
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawn} from 'node:child_process';

const url = process.argv[2];
const out = path.resolve(process.argv[3] || '.tools/review-shot/board2d-all-copper.png');
fs.mkdirSync(path.dirname(out), {recursive: true});
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'shot-prof-'));
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run',
  '--window-size=1600,1100', '--force-device-scale-factor=2',
  '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], {stdio: 'ignore'});
const sleep = ms => new Promise(r => setTimeout(r, ms));
try {
  let port; const active = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 300 && !port; i++) { try { port = fs.readFileSync(active, 'utf8').split('\n')[0]; } catch { await sleep(200); } }
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((res, rej) => { socket.onopen = res; socket.onerror = rej; });
  let seq = 0; const q = new Map();
  const send = (m, p = {}) => new Promise(r => { const id = ++seq; q.set(id, r); socket.send(JSON.stringify({id, method: m, params: p})); });
  socket.onmessage = e => { const m = JSON.parse(e.data); if (m.id && q.has(m.id)) { q.get(m.id)(m.result); q.delete(m.id); } };
  const ev = async x => (await send('Runtime.evaluate', {expression: x, returnByValue: true})).result.value;
  await send('Runtime.enable'); await send('Page.enable');
  await send('Page.navigate', {url});
  for (let i = 0; i < 100; i++) { if (await ev("!!(window.DATA && document.querySelector('#board svg'))")) break; await sleep(300); }
  const report = await ev(`(() => {
    const clicked = [];
    // A plain click on a layer row is single-select; "All layers" turns every
    // layer on, which is what a side-by-side with KiCad needs.
    for (const el of document.querySelectorAll('button')) {
      if ((el.textContent || '').trim() === 'All layers') { el.click(); clicked.push('All layers'); break; }
    }
    const all = document.getElementById('pours-all'); if (all) all.click();
    const shown = [...document.querySelectorAll('#board [data-layer]')].map(g => g.dataset.layer + ':' + (g.style.display || 'shown'));
    return JSON.stringify({clicked, shown});
  })()`);
  console.log(report);
  await ev("document.querySelector('#board').scrollIntoView({block:'center'})");
  await sleep(1500);
  const shot = await send('Page.captureScreenshot', {format: 'png'});
  fs.writeFileSync(out, Buffer.from(shot.data, 'base64'));
  console.log('screenshot:', out);
} finally { chrome.kill('SIGKILL'); process.exit(0); }

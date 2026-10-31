// Zoomed screenshot of the 2D board: round pads must stay round at high zoom.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const url = process.argv[2] || 'http://127.0.0.1:8793/';
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const folder = path.resolve('.tools/review-shot');
fs.mkdirSync(folder, {recursive: true});
const profile = fs.mkdtempSync(path.join(folder, 'profile-'));
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run',
  '--window-size=1600,1100', '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], {stdio: 'ignore'});
const sleep = ms => new Promise(r => setTimeout(r, ms));
try {
  const active = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 100 && !fs.existsSync(active); i++) await sleep(50);
  const port = fs.readFileSync(active, 'utf8').split('\n')[0];
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((res, rej) => { socket.onopen = res; socket.onerror = rej; });
  let seq = 0; const pending = new Map();
  const send = (m, p = {}) => new Promise(res => {
    const id = ++seq; pending.set(id, res);
    socket.send(JSON.stringify({id, method: m, params: p}));
  });
  socket.onmessage = e => { const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result); pending.delete(m.id); } };
  const eval_ = async exp => (await send('Runtime.evaluate', {expression: exp, returnByValue: true})).result.value;
  await send('Runtime.enable'); await send('Page.enable');
  await send('Page.navigate', {url});
  for (let i = 0; i < 300; i++) {
    const r = await eval_("!!(window.DATA && document.querySelector('#board svg'))");
    if (r) break;
    await sleep(300);
  }
  // Hide everything except the board stage, zoom in on the BGA region (centre).
  await eval_(`(() => {
    // Artwork comparison: drop the finding overlays (review aids, not art).
    const clear = [...document.querySelectorAll('button')]
      .find(b => b.textContent.trim() === 'Clear selection');
    if (clear) clear.click();
    // choose() centers its view on the component; ref from argv[3] if given,
    // else the pad-densest part.
    const wanted = ${JSON.stringify(process.argv[3] || null)};
    const comps = (typeof DATA !== 'undefined' && DATA.components) ? DATA.components
      : (window.DATA && window.DATA.components);
    const dense = wanted && comps.some(c => c.reference === wanted)
      ? comps.find(c => c.reference === wanted)
      : comps.slice().sort((a, b) =>
          ((b.bounds[2]-b.bounds[0]) * (b.bounds[3]-b.bounds[1])) -
          ((a.bounds[2]-a.bounds[0]) * (a.bounds[3]-a.bounds[1])))[0];
    const row = [...document.querySelectorAll('#components tr')]
      .find(r => r.dataset.ref === dense.reference);
    row.querySelector('button').click();
    const board = document.querySelector('#board');
    for (let i = 0; i < 5; i++) {
      board.dispatchEvent(new KeyboardEvent('keydown', {key: '+', bubbles: true, cancelable: true}));
    }
    return dense.reference;
  })()`);
  await sleep(1200);
  const r = await eval_(`(() => {
    for (let n = document.querySelector('#board'); n; n = n.parentElement) {
      if (n.hidden !== undefined) n.hidden = false;
      const cs = getComputedStyle(n);
      if (cs.display === 'none') n.style.display = 'block';
    }
    const el = document.querySelector('#board');
    const b = el.getBoundingClientRect();
    return JSON.stringify({x: b.x, y: b.y, width: b.width, height: b.height});
  })()`);
  await eval_("document.querySelector('#board').scrollIntoView({block:'center'})");
  await sleep(800);
  const shot = await send('Page.captureScreenshot', {format: 'png'});
  fs.writeFileSync(path.join(folder, 'board2d-zoom.png'), Buffer.from(shot.data, 'base64'));
  console.log('screenshot:', path.join(folder, 'board2d-zoom.png'));
} finally { chrome.kill('SIGKILL'); }

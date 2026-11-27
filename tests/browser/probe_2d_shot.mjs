// Close-up screenshot of the served 2D board element only.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const url = process.argv[2] || 'http://127.0.0.1:8770/';
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const folder = path.resolve('.tools/review-shot');
fs.mkdirSync(folder, {recursive: true});
const profile = fs.mkdtempSync(path.join(folder, 'profile-'));
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run',
  '--window-size=1600,1100', '--force-device-scale-factor=2',
  '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], {stdio: 'ignore'});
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
  const clip = await eval_(`(() => {
    const el = document.querySelector('#board');
    if (!el) return JSON.stringify({missing: true});
    for (let n = el; n; n = n.parentElement) {
      if (n.hidden !== undefined) n.hidden = false;
      const cs = getComputedStyle(n);
      if (cs.display === 'none') n.style.display = 'block';
      if (cs.position === 'fixed') n.style.position = 'static';
    }
    const r = el.getBoundingClientRect();
    return JSON.stringify({x: r.x, y: r.y, width: r.width, height: r.height});
  })()`);
  console.log('clip:', clip);
  // captureBeyondViewport hangs on this headless build; scroll the unhidden
  // board into the real viewport and take a plain capture instead.
  await eval_("document.querySelector('#board').scrollIntoView({block:'center'})");
  await sleep(1500);
  const shotResp = await send('Page.captureScreenshot', {format: 'png'});
  fs.writeFileSync(path.join(folder, 'board2d-closeup.png'), Buffer.from(shotResp.data, 'base64'));
  console.log('screenshot:', path.join(folder, 'board2d-closeup.png'));
} finally { chrome.kill('SIGKILL'); }

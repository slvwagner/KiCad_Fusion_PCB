// Screenshot of the served review page's 3D viewer region (canvas).
// Read-only: no DOM mutation needed -- the v3 section is visible by default
// when the page's schema gates pass; we only scroll it into the viewport.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const url = process.argv[2] || 'http://127.0.0.1:8770/';
const out = process.argv[3] || 'trail3d-view.png';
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
  const view = process.argv[4] || null;   // optional data-v3dlive button value
  // 3D canvas host is #views3d-canvas (viewer3d.js appends a WebGL canvas)
  let seen = null;
  for (let i = 0; i < 300; i++) {
    seen = await eval_("(() => { const s = document.querySelector('#views3d-canvas'); "
      + "const c = s ? s.querySelector('canvas') : null; "
      + "return JSON.stringify({canvas: !!c, host: !!s, hidden: s ? !!s.closest('[hidden]') : null}); })()");
    const st = JSON.parse(seen);
    if (st.canvas) break;
    await sleep(300);
  }
  console.log('state:', seen);
  if (view) {
    const clicked = await eval_(`(() => {
      const b = document.querySelector('#views3d-live-buttons button[data-v3dlive="${view}"]');
      if (!b) return 'missing';
      b.click();
      return 'clicked';
    })()`);
    console.log('view button:', view, clicked);
    await sleep(1200);
  }
  const clip = await eval_(`(() => {
    const el = document.querySelector('#views3d-canvas') || document.querySelector('#views3d-live');
    if (!el) return JSON.stringify({missing: true});
    el.scrollIntoView({block: 'center'});
    const r = el.getBoundingClientRect();
    return JSON.stringify({x: r.x, y: r.y, width: r.width, height: r.height});
  })()`);
  console.log('clip:', clip);
  await sleep(2500);
  const shotResp = await send('Page.captureScreenshot', {format: 'png'});
  fs.writeFileSync(path.join(folder, out), Buffer.from(shotResp.data, 'base64'));
  console.log('screenshot:', path.join(folder, out));
} finally { chrome.kill('SIGKILL'); }
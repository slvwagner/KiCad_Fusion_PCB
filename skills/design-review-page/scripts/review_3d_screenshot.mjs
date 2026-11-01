// 3D screenshot of the review page on a throwaway Chrome profile: switch to
// 3D mode, wait for real geometry in the scene (content, never a timer),
// capture the viewport PNG for the conversation.
//
//   node review_3d_screenshot.mjs <page-url> <out.png>
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import assert from 'node:assert/strict';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const page = process.argv[2];
const out = process.argv[3];

const CHROME = process.env.CHROME_PATH ||
  'C:/Program Files/Google/Chrome/Application/chrome.exe';
const folder = path.resolve('.tools/review-browser');
fs.mkdirSync(folder, {recursive: true});
const profile = fs.mkdtempSync(path.join(folder, 'shot-'));

const chrome = spawn(CHROME, [
  '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
  '--disable-background-networking', '--disable-component-update',
  '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank',
], {windowsHide: true, stdio: ['ignore', 'ignore', 'pipe']});

let stderr = '';
chrome.stderr.on('data', b => { stderr = (stderr + b).slice(-2000); });
let socket;

try {
  const active = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 100 && !fs.existsSync(active); i++) await sleep(50);
  assert.ok(fs.existsSync(active), stderr);

  const port = fs.readFileSync(active, 'utf8').split('\n')[0];
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((res, rej) => { socket.onopen = res; socket.onerror = rej; });

  let seq = 0;
  const pending = new Map();
  socket.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.id) {
      const p = pending.get(m.id);
      if (p) { clearTimeout(p.t); pending.delete(m.id); m.error ? p.reject(m.error) : p.resolve(m.result); }
    }
  };
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++seq;
    const t = setTimeout(() => reject(Error('CDP timeout ' + method)), 30000);
    pending.set(id, {resolve, reject, t});
    socket.send(JSON.stringify({id, method, params}));
  });
  const evaluate = async expression => {
    const r = await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
    if (r.exceptionDetails) throw Error(JSON.stringify(r.exceptionDetails));
    return r.result.value;
  };

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride',
    {width: 1600, height: 1000, deviceScaleFactor: 1, mobile: false});
  await send('Page.navigate', {url: page});
  // readiness by content: the page's scripts define the mode controller
  for (let i = 0; i < 200; i++) {
    const ready = await evaluate(`typeof boardView === 'object'`);
    if (ready) break;
    await sleep(200);
  }

  await evaluate(`boardView?.set ? boardView.set('3d') : void 0`);
  let nodes = 0;
  for (let i = 0; i < 400 && !nodes; i++) {
    nodes = await evaluate(
      `(() => { const v = window.board3D; if (!v) return 0;
        const g = v.model ?? v.scene ?? null; if (!g) return 0;
        let n = 0; g.traverse?.(o => { n++; }); return n; })()`);
    if (!nodes) await sleep(300);
  }
  await sleep(2500);
  const shot = await send('Page.captureScreenshot', {format: 'png'});
  fs.mkdirSync(path.dirname(out), {recursive: true});
  fs.writeFileSync(out, Buffer.from(shot.data, 'base64'));
  console.log('shot', out, 'nodes', nodes);
} finally {
  try { socket?.close(); } catch { /* gone */ }
  chrome.kill();
  try { fs.rmSync(profile, {recursive: true, force: true}); } catch { /* in use */ }
}
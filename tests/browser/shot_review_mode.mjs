// Read-only screenshot of one served review mode.
//
//   node shot_review_mode.mjs <served-url> <2d|3d|kicad> <out.png> [wait-ms]
//
// A visual instrument, not a verdict: it clicks the page's own mode button,
// waits for the mode to settle, scrolls the relevant panel into view and
// captures the viewport.  Runtime exceptions are printed; none is expected.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const url = process.argv[2];
const mode = process.argv[3] || '2d';
const out = process.argv[4] || `review-${mode}.png`;
const waitMs = Number(process.argv[5] || 3000);
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const sleep = ms => new Promise(r => setTimeout(r, ms));

const profile = fs.mkdtempSync(path.join(process.cwd(), '.tools', 'review-shot', 'profile-'));
fs.mkdirSync(path.dirname(out), {recursive: true});
const chrome = spawn(CHROME, [
  '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
  '--window-size=1600,1100', '--force-device-scale-factor=2',
  '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank',
], {windowsHide: true, stdio: ['ignore', 'ignore', 'pipe']});

let socket;
try {
  const active = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 200 && !fs.existsSync(active); i++) await sleep(50);
  const port = fs.readFileSync(active, 'utf8').split('\n')[0];
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((res, rej) => { socket.onopen = res; socket.onerror = rej; });
  let seq = 0; const pending = new Map(); const errors = [];
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++seq;
    pending.set(id, {resolve, reject});
    socket.send(JSON.stringify({id, method, params}));
  });
  socket.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) {
      const p = pending.get(m.id); pending.delete(m.id);
      m.error ? p.reject(m.error) : p.resolve(m.result);
    } else if (m.method === 'Runtime.exceptionThrown') {
      errors.push(m.params?.exceptionDetails?.exception?.description ||
                  m.params?.exceptionDetails?.text);
    }
  };
  const evaluate = async expression => {
    const r = await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
    if (r.exceptionDetails) throw Error(JSON.stringify(r.exceptionDetails));
    return r.result.value;
  };
  await send('Page.enable'); await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride',
             {width: 1600, height: 1100, deviceScaleFactor: 2, mobile: false});
  await send('Page.navigate', {url});
  for (let i = 0; i < 300; i++) {
    if (await evaluate('!!window.boardView')) break;
    await sleep(100);
  }
  if (!await evaluate('!!window.boardView'))
    throw Error('the page has no board view; page errors: ' + JSON.stringify(errors));
  if (mode !== '2d') {
    await evaluate(`document.getElementById('board-view-${mode}')?.click()`);
    if (mode === '3d') {
      for (let i = 0; i < 600; i++) {
        if (await evaluate('!!window.board3D?.ready')) break;
        await sleep(100);
      }
    } else {
      await sleep(waitMs);
      await evaluate("document.getElementById('kicad-review-panel')?.scrollIntoView({block:'start'})");
      await sleep(500);
    }
  }
  // Optional page controls to press before capture, separated by '|': an
  // element id (SHOT_CLICK=layers-all shows routed copper, which the viewer
  // hides by default) or a CSS selector (anything with '[', '.' or '#').
  // The page's own controls only; nothing is injected.
  for (const id of (process.env.SHOT_CLICK || '').split('|').filter(Boolean)) {
    const find = /[\[.#]/.test(id) ? `document.querySelector(${JSON.stringify(id)})`
                                    : `document.getElementById(${JSON.stringify(id)})`;
    if (!await evaluate(`(b=>{if(!b)return false;b.click();return true})(${find})`))
      throw Error('no control matches ' + id);
    await sleep(400);
  }
  const shot = await send('Page.captureScreenshot', {format: 'png', captureBeyondViewport: false});
  fs.writeFileSync(out, Buffer.from(shot.data, 'base64'));
  console.log(JSON.stringify({mode, out, errors}));
} finally {
  try { socket?.close(); } catch {}
  chrome.kill('SIGKILL');
}

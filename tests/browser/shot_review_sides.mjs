// Read-only screenshots of BOTH sides of the served board, 2D and 3D, in one run.
//
//   node shot_review_sides.mjs <served-url> <out-dir> [prefix] [wait-ms]
//
// Writes four images: <prefix>2d-top.png, <prefix>2d-bottom.png,
// <prefix>3d-top.png and <prefix>3d-bottom.png.  A board has two sides and a
// view of one of them shows nothing about the other; shot_review_mode.mjs
// captures one view, this captures the set.
//
// A visual instrument, not a verdict.  Only the page's own controls are
// pressed, nothing is injected: the mode buttons (#board-view-2d,
// #board-view-3d), the 2D side buttons (#top, #bottom) and the 3D camera
// buttons ([data-v3dlive="top"], [data-v3dlive="bottom"]).  A control that is
// missing is an error (exit 2), never a silently repeated image; each record
// also carries the side the page itself reports after the press and the
// image's sha256, and two captures with the same bytes fail the run (exit 5):
// four pictures of the same thing are not four views.  The view's own panel
// is scrolled into the viewport before each capture (scrolling only).
//
// SHOT_CLICK works as in shot_review_mode.mjs ('|'-separated ids or CSS
// selectors) and is pressed once per mode, before that mode's two captures.
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawn} from 'node:child_process';

const url = process.argv[2];
const outDir = process.argv[3];
const prefix = process.argv[4] || '';
const waitMs = Number(process.argv[5] || 1500);
if (!url || !outDir) {
  console.error('usage: node shot_review_sides.mjs <served-url> <out-dir> [prefix] [wait-ms]');
  process.exit(2);
}
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const sleep = ms => new Promise(r => setTimeout(r, ms));

const SIDES = {
  '2d': {mode: '#board-view-2d', top: '#top', bottom: '#bottom', panel: '#board-view'},
  '3d': {mode: '#board-view-3d', top: '[data-v3dlive="top"]', bottom: '[data-v3dlive="bottom"]',
         panel: '#board-view-mode'},
};

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'review-sides-profile-'));
fs.mkdirSync(outDir, {recursive: true});
const chrome = spawn(CHROME, [
  '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
  '--window-size=1600,1100', '--force-device-scale-factor=2',
  '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank',
], {windowsHide: true, stdio: ['ignore', 'ignore', 'pipe']});

let socket;
let code = 0;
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
  // Press one of the page's own controls; say what the control reports afterwards.
  const press = async selector => {
    const found = await evaluate(`(b=>{if(!b)return false;b.click();return true})(
      document.querySelector(${JSON.stringify(selector)}))`);
    if (!found) throw Object.assign(Error('the page has no control ' + selector), {missing: true});
    await sleep(waitMs);
    return evaluate(`(b=>({text:(b.textContent||'').trim(),
      pressed:b.getAttribute('aria-pressed'), active:b.classList.contains('active')}))(
      document.querySelector(${JSON.stringify(selector)}))`);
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

  const shots = [];
  for (const [mode, controls] of Object.entries(SIDES)) {
    await press(controls.mode);
    if (mode === '3d') {
      for (let i = 0; i < 600; i++) {
        if (await evaluate('!!window.board3D?.ready')) break;
        await sleep(100);
      }
      if (!await evaluate('!!window.board3D?.ready'))
        throw Error('the 3D view did not become ready; page errors: ' + JSON.stringify(errors));
    }
    for (const id of (process.env.SHOT_CLICK || '').split('|').filter(Boolean)) {
      const selector = /[\[.#]/.test(id) ? id : '#' + id;
      if (await evaluate(`!!document.querySelector(${JSON.stringify(selector)})`))
        await press(selector);
    }
    for (const side of ['top', 'bottom']) {
      const control = await press(controls[side]);
      const visible = await evaluate(`(e=>{if(!e||e.hidden)return false;
        e.scrollIntoView({block:'start'});const r=e.getBoundingClientRect();
        return r.width>0&&r.height>0})(document.querySelector(${JSON.stringify(controls.panel)}))`);
      if (!visible)
        throw Object.assign(Error('the page shows no panel ' + controls.panel), {missing: true});
      await sleep(400);
      const out = path.join(outDir, `${prefix}${mode}-${side}.png`);
      const shot = await send('Page.captureScreenshot',
                              {format: 'png', captureBeyondViewport: false});
      const bytes = Buffer.from(shot.data, 'base64');
      fs.writeFileSync(out, bytes);
      shots.push({mode, side, out, control: controls[side], reported: control,
                  sha256: crypto.createHash('sha256').update(bytes).digest('hex')});
    }
  }
  console.log(JSON.stringify({url, shots, errors}, null, 1));
  const seen = new Map();
  for (const shot of shots) {
    if (seen.has(shot.sha256))
      throw Object.assign(Error(`${shot.mode} ${shot.side} is byte-identical to ` +
                                `${seen.get(shot.sha256)}: the view did not change`),
                          {repeated: true});
    seen.set(shot.sha256, `${shot.mode} ${shot.side}`);
  }
} catch (error) {
  console.error(String(error.message || error));
  code = error.missing ? 2 : error.repeated ? 5 : 1;
} finally {
  try { socket?.close(); } catch {}
  chrome.kill('SIGKILL');
  await sleep(300);
  try { fs.rmSync(profile, {recursive: true, force: true}); } catch {}
}
process.exit(code);

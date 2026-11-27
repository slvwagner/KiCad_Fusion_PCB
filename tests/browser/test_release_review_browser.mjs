// Headless-Chrome check for a rendered release-review page.
//
//   node test_release_review_browser.mjs <served-url> [--gates N] [--checks N] [--downloads N]
//
// Modeled on skills/design-review-page/scripts/review_browser_check.mjs: a
// throwaway profile under .tools/release-review-browser (never the user's), a
// content-condition wait, and Runtime.exceptionThrown collected as failure.
// Opt-in: run via `KFR_BROWSER_TESTS=1 python -m unittest tests.test_review_browser`.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import assert from 'node:assert/strict';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const opt = (flag, dflt = null) => {
  const i = process.argv.indexOf(flag);
  return i > -1 ? Number(process.argv[i + 1]) : dflt;
};
const url = process.argv[2];
assert.ok(url && url.startsWith('http://127.0.0.1:'), 'expected a loopback review URL');
const expect = {gates: opt('--gates'), checks: opt('--checks'), downloads: opt('--downloads'), viewer: opt('--viewer')};

const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const folder = path.resolve('.tools/release-review-browser');
fs.mkdirSync(folder, {recursive: true});
const profile = fs.mkdtempSync(path.join(folder, 'profile-'));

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
  const errors = [];
  const send = (method, params = {}) => new Promise((res, rej) => {
    const id = ++seq;
    pending.set(id, {resolve: res, reject: rej, t: setTimeout(() => rej(new Error('timeout ' + method)), 15000)});
    socket.send(JSON.stringify({id, method, params}));
  });
  socket.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.id) {
      const p = pending.get(m.id);
      if (p) { clearTimeout(p.t); pending.delete(m.id); m.error ? p.reject(m.error) : p.resolve(m.result); }
    } else if (m.method === 'Runtime.exceptionThrown') {
      const d = m.params.exceptionDetails;
      errors.push(d.exception?.description || `${d.text} at ${d.url}:${d.lineNumber}:${d.columnNumber}`);
    }
  };
  await send('Runtime.enable');
  await send('Page.enable');
  await send('Page.navigate', {url});
  for (let i = 0; i < 100; i++) {
    const r = await send('Runtime.evaluate', {expression: "document.querySelectorAll('#prep-gates > article').length", returnByValue: true});
    if (r.result.value > 0) break;
    await sleep(100);
  }
  if (expect.viewer != null) {
    // The viewer boots only after the GLB round-trip; wait on the status
    // line's finished state or a rendered scene, never a timer.  A stalled
    // or failed load must fail here, not sit on "Loading…".
    let lastStatus = null;
    for (let i = 0; i < 300; i++) {
      const r = await send('Runtime.evaluate', {returnByValue: true,
        expression: `JSON.stringify({
          canvas: document.querySelectorAll('#views3d-canvas canvas').length,
          built: !!(window.board3D?.ready && window.board3DModel?.state().phase === 'ready'),
          status: document.querySelector('#views3d-canvas .muted') ? document.querySelector('#views3d-canvas .muted').textContent : null})`});
      const s = JSON.parse(r.result.value);
      lastStatus = s.status;
      if (s.canvas && s.built) break;
      await sleep(100);
    }
    var viewerStatus = {v3dStatus: lastStatus};
  }
  const probe = await send('Runtime.evaluate', {returnByValue: true, expression: `JSON.stringify({
    gates: document.querySelectorAll('#prep-gates > article').length,
    checks: document.querySelectorAll('#prep-gates details').length,
    downloads: document.querySelectorAll('a[download]').length,
    viewer: document.querySelectorAll('#views3d-canvas canvas').length,
    modelReady: !!(window.board3D?.ready && window.board3DModel?.state().phase === 'ready'),
    v3dStatus: document.querySelector('#views3d-canvas .muted') ? document.querySelector('#views3d-canvas .muted').textContent : null,
    health: document.querySelector('#badges') ? document.querySelector('#badges').children.length : 0,
    iframes: document.querySelectorAll('iframe').length,
  })`});
  const drawn = Object.assign(JSON.parse(probe.result.value),
                              typeof viewerStatus === 'object' ? viewerStatus : {});
  assert.equal(errors.length, 0, 'page threw: ' + errors.join('; '));
  for (const k of ['gates', 'checks', 'downloads', 'viewer']) {
    if (expect[k] != null) assert.equal(drawn[k], expect[k], k + ' count');
  }
  if (expect.viewer != null) {
    assert.ok(drawn.viewer, 'the 3D canvas never mounted');
    assert.ok(drawn.modelReady,
      'the 3D model never reached its loaded state; last status: ' + drawn.v3dStatus);
  }
  assert.equal(drawn.iframes, 0, 'the page must never embed another page');
  const report = {url, drawn, passed: true};
  fs.writeFileSync(path.join(folder, 'last-check.json'), JSON.stringify(report, null, 1));
  console.log('OK', JSON.stringify(drawn));
} finally {
  socket?.close();
  chrome.kill('SIGKILL');
}

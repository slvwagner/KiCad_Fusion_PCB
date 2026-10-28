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
      errors.push(m.params.exceptionDetails.text);
    }
  };
  await send('Runtime.enable');
  await send('Page.enable');
  await send('Page.navigate', {url});
  for (let i = 0; i < 100; i++) {
    const r = await send('Runtime.evaluate', {expression: "document.querySelectorAll('.gate').length", returnByValue: true});
    if (r.result.value > 0) break;
    await sleep(100);
  }
  if (expect.viewer != null) {
    // The viewer boots only after the GLB round-trip; wait on content, never a timer.
    for (let i = 0; i < 300; i++) {
      const r = await send('Runtime.evaluate', {returnByValue: true,
        expression: "document.querySelectorAll('#views3d-canvas canvas').length && !document.querySelector('#views3d-canvas .muted')"});
      if (r.result.value) break;
      await sleep(100);
    }
  }
  const probe = await send('Runtime.evaluate', {returnByValue: true, expression: `JSON.stringify({
    gates: document.querySelectorAll('.gate').length,
    checks: document.querySelectorAll('input[data-check]').length,
    downloads: document.querySelectorAll('a[download]').length,
    viewer: document.querySelectorAll('#views3d-canvas canvas').length,
    health: document.querySelector('#badges') ? document.querySelector('#badges').children.length : 0,
    iframes: document.querySelectorAll('iframe').length,
  })`});
  const drawn = JSON.parse(probe.result.value);
  assert.equal(errors.length, 0, 'page threw: ' + errors.join('; '));
  for (const k of ['gates', 'checks', 'downloads', 'viewer']) {
    if (expect[k] != null) assert.equal(drawn[k], expect[k], k + ' count');
  }
  assert.equal(drawn.iframes, 0, 'the page must never embed another page');
  const report = {url, drawn, passed: true};
  fs.writeFileSync(path.join(folder, 'last-check.json'), JSON.stringify(report, null, 1));
  console.log('OK', JSON.stringify(drawn));
} finally {
  chrome.kill('SIGKILL');
}

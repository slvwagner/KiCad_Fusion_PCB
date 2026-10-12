// Headless-Chrome check for a generated design-review page.
//
//   node review_browser_check.mjs <page.html> [--parts N] [--trial N] [--opens N]
//
// A rendering regression is otherwise invisible until a human opens the file and
// finds it broken, so assert exact counts through CDP. Uses a THROWAWAY browser
// profile under .tools/ - never the user's profile - so the run is reproducible and
// the user's working browser is untouched.
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {spawn} from 'node:child_process';
import assert from 'node:assert/strict';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const opt = (flag, dflt = null) => {
  const i = process.argv.indexOf(flag);
  return i > -1 ? Number(process.argv[i + 1]) : dflt;
};
const page = path.resolve(process.argv[2] || 'review-page.html');
const expect = {parts: opt('--parts'), trial: opt('--trial'), opens: opt('--opens')};

const CHROME = process.env.CHROME_PATH ||
  'C:/Program Files/Google/Chrome/Application/chrome.exe';
const folder = path.resolve('.tools/review-browser');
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
  // Readiness: poll for the port file, never sleep a fixed amount.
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
  socket.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.id) {
      const p = pending.get(m.id);
      if (p) { clearTimeout(p.t); pending.delete(m.id); m.error ? p.reject(m.error) : p.resolve(m.result); }
    } else if (m.method === 'Runtime.exceptionThrown') {
      errors.push(m.params.exceptionDetails.text);   // any page exception is a failure
    }
  };
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++seq;
    const t = setTimeout(() => reject(Error('CDP timeout ' + method)), 15000);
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
    {width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false});
  await send('Page.navigate', {url: pathToFileURL(page).href});

  const count = sel => evaluate(`document.querySelectorAll(${JSON.stringify(sel)}).length`);
  const browser = await evaluate(`navigator.userAgent.match(/Chrome\\/[\\d.]+/)?.[0] || 'unknown'`);

  const got = {};
  const targets = [['parts', '#board .part'], ['trial', '#detail .part'], ['opens', '#detail .open']];
  for (const [key, sel] of targets) {
    if (expect[key] === null) { got[key] = await count(sel); continue; }
    // Readiness by CONTENT, not by timer.
    for (let i = 0; i < 100 && await count(sel) !== expect[key]; i++) await sleep(50);
    got[key] = await count(sel);
    assert.equal(got[key], expect[key], `${key}: expected ${expect[key]}, got ${got[key]}`);
  }

  // Assert behaviour, not just the initial render.
  if (await count('#detail .open') > 0) {
    await evaluate(`$('showOpens').checked = false; detail()`);
    assert.equal(await count('#detail .open'), 0,
      'unchecking "Unconnected" must hide the open items');
  }
  assert.deepEqual(errors, [], 'page threw: ' + errors.join('; '));

  const out = path.join(path.dirname(page), 'review-browser-check.json');
  fs.writeFileSync(out,
    JSON.stringify({browser, page: path.basename(page), ...got, errors, passed: true}, null, 2));
  console.log('PASS', JSON.stringify({browser, ...got}), '->', out);
} finally {
  try { socket?.close(); } catch { /* already gone */ }
  chrome.kill();
  fs.rmSync(profile, {recursive: true, force: true});   // leave nothing behind
}

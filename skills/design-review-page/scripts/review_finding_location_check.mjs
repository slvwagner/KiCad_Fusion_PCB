// Headless-Chrome check: selecting a finding must SHOW the problem in the
// graphical area — rings in the artwork, the view centred on the finding
// bounds, and the numbered marker machinery alive.
//
//   node review_finding_location_check.mjs <review.html>
//
// Uses a throwaway browser profile under .tools/ (never the user's profile).
// Asserts through CDP, by content, never by timer.
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {spawn} from 'node:child_process';
import assert from 'node:assert/strict';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const page = path.resolve(process.argv[2]);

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
      errors.push(m.params.exceptionDetails.text);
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

  // Readiness by content: the findings list is rendered.
  let rows = 0;
  for (let i = 0; i < 200 && (rows = await evaluate(
      `document.querySelectorAll('.finding-row').length`)) === 0; i++) await sleep(50);
  assert.ok(rows > 0, 'no findings rendered');

  // Initial overview selection: rings for selected located findings exist.
  const initialRings = await evaluate(
    `document.querySelectorAll('#finding-overlay circle').length`);
  assert.ok(initialRings > 0, 'no overlay rings on the initial overview');

  // Click the first current (non-resolved) finding: the view must centre on
  // its bounds and the detail must show real text, not 'undefined'.
  const click = await evaluate(`(() => {
    const row=[...document.querySelectorAll('.finding-row')]
      .find(r=>findingById.get(r.dataset.findingId)?.status!=='resolved');
    if(!row)return null;
    const before=[...document.getElementById('board').getAttribute('viewBox').split(' ').map(Number)];
    row.click();
    const f=findingById.get(row.dataset.findingId);
    const after=[...document.getElementById('board').getAttribute('viewBox').split(' ').map(Number)];
    const b=f.bounds;
    const cx=(b[0]+b[2])/2, cy=DATA.height-(b[1]+b[3])/2;
    return {id:f.id, before, after, inside:
      cx>=after[0]&&cx<=after[0]+after[2]&&cy>=after[1]&&cy<=after[1]+after[3],
      rings: document.querySelectorAll('[data-selected-finding="'+CSS.escape(f.id)+'"] circle').length,
      detail: document.getElementById('finding-detail').textContent.slice(0,80),
      boundsSet: Array.isArray(f.bounds)};
  })()`);
  assert.ok(click, 'no current finding row to click');
  assert.ok(click.boundsSet, 'finding carries no bounds');
  assert.ok(click.inside, 'view not centred on the finding bounds');
  assert.ok(click.rings > 0, 'no rings drawn for the selected finding');
  assert.ok(click.detail && !click.detail.includes('undefined'),
    'detail text broken: ' + click.detail);

  // Numbered markers exist for the selection (marker machinery alive).
  await evaluate(`focusFinding(findingById.get(${JSON.stringify(click.id)}), true)`);
  const markers = await evaluate(`document.querySelectorAll('[data-finding-marker]').length`);
  assert.ok(markers > 0, 'no numbered finding markers after zoom-to-finding');

  assert.deepEqual(errors, [], 'page threw: ' + errors.join('; '));
  console.log('PASS', JSON.stringify({rows, initialRings, ...click, markers}));
} finally {
  try { socket?.close(); } catch { /* already gone */ }
  chrome.kill();
  // Chrome can hold the profile dir briefly on Windows; the check's outcome
  // is decided before this, so a failed sweep must not mask a PASS.
  try { fs.rmSync(profile, {recursive: true, force: true}); } catch { /* in use */ }
}
// Headless-Chrome check for the review's gate subpages (docs/plan.md, Phase 9).
//
//   node test_gate_pages.mjs <served-url> --gates G0,G2 [--features G2=N,...]
//
// For every named gate: the card link, the workflow pill and the navigation
// "Gates" entry exist; opening #gate/<id> shows the subpage with the gate's
// title, its checks section and a feature table with the expected number of
// rows; every "Where the work is" link resolves to an element on the page;
// "All gates" hides the subpage again.  Page exceptions are reported with
// their source location, and any exception raised from the gate-page code
// fails the check.  Throwaway Chrome profile under .tools/ (never the user's).
// Opt-in: KFR_BROWSER_TESTS=1 python -m unittest tests.test_review_gate_pages_browser
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import assert from 'node:assert/strict';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const arg = flag => { const i = process.argv.indexOf(flag); return i > -1 ? process.argv[i + 1] : null; };
const url = process.argv[2];
assert.ok(url && url.startsWith('http://127.0.0.1:'), 'expected a loopback review URL');
const gates = (arg('--gates') || '').split(',').filter(Boolean);
assert.ok(gates.length, '--gates is required');
const features = Object.fromEntries((arg('--features') || '').split(',').filter(Boolean)
  .map(s => s.split('=')).map(([g, n]) => [g, Number(n)]));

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
      errors.push({text: (d.exception && d.exception.description || d.text || '').split('\n')[0],
                   line: d.lineNumber, column: d.columnNumber,
                   stack: (d.stackTrace && d.stackTrace.callFrames || []).slice(0, 3)
                     .map(f => `${f.functionName || '<anon>'}@${f.lineNumber}:${f.columnNumber}`)});
    }
  };
  const evaluate = async expression => (await send('Runtime.evaluate', {expression, returnByValue: true})).result.value;
  await send('Runtime.enable');
  await send('Page.enable');
  await send('Page.navigate', {url});
  for (let i = 0; i < 100; i++) {
    if (await evaluate("!!document.getElementById('gate-page')")) break;
    await sleep(100);
  }
  assert.ok(await evaluate("!!document.getElementById('gate-page')"),
    'the gate subpage container never mounted; page exceptions: ' + JSON.stringify(errors));
  assert.ok(await evaluate("!!document.querySelector('#review-navigation a[href=\"#prep-gates\"]')"),
    'navigation lost its Gates entry');
  const results = {};
  for (const gate of gates) {
    const href = '#gate/' + encodeURIComponent(gate);
    const entry = JSON.parse(await evaluate(`JSON.stringify({
      card: !!document.querySelector('#prep-gates a[href="${href}"]'),
      pill: !!document.querySelector('#release-workflow a[href="${href}"]')})`));
    assert.ok(entry.card, gate + ': card link missing');
    assert.ok(entry.pill, gate + ': workflow pill does not open the gate page');
    await evaluate(`location.hash = ${JSON.stringify(href)}`);
    let view = null;
    for (let i = 0; i < 50; i++) {
      view = JSON.parse(await evaluate(`(() => { const p = document.getElementById('gate-page');
        return JSON.stringify({hidden: p.hidden, title: (p.querySelector('h2') || {}).textContent || '',
          headings: [...p.querySelectorAll('h3')].map(h => h.textContent),
          rows: p.querySelectorAll('table.gate-features tbody tr').length,
          links: [...p.querySelectorAll('h3 + p a.pill')].map(a => a.getAttribute('href')),
          dead: [...p.querySelectorAll('h3 + p a.pill')].filter(a => !document.getElementById(a.getAttribute('href').slice(1))).length}); })()`));
      if (!view.hidden && view.title.includes(gate)) break;
      await sleep(100);
    }
    assert.ok(!view.hidden, gate + ': subpage stayed hidden');
    assert.ok(view.title.startsWith(gate + ' '), gate + ': wrong subpage title ' + view.title);
    for (const h of ['Checks for this snapshot', 'What this gate requires', 'Where the work is']) {
      assert.ok(view.headings.includes(h), gate + ': missing section ' + h);
    }
    if (features[gate] != null) assert.equal(view.rows, features[gate], gate + ': feature rows');
    assert.equal(view.dead, 0, gate + ': a shortcut points at nothing');
    results[gate] = view;
  }
  await evaluate("location.hash = '#prep-gates'");
  await sleep(200);
  assert.ok(await evaluate("document.getElementById('gate-page').hidden"), '"All gates" must hide the subpage');
  const ours = errors.filter(e => e.stack.some(s => s.startsWith('render@') || s.startsWith('route@')));
  assert.equal(ours.length, 0, 'gate-page code threw: ' + JSON.stringify(ours));
  const report = {url, gates: results, page_exceptions: errors, passed: true};
  fs.writeFileSync(path.join(folder, 'gate-pages-check.json'), JSON.stringify(report, null, 1));
  console.log('OK', JSON.stringify({gates: Object.keys(results), page_exceptions: errors}));
} finally {
  chrome.kill('SIGKILL');
}

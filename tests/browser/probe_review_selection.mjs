// The component-selection contract of the review page (and of any page hosting its viewers), on its own.
//
//   node tests/browser/probe_review_selection.mjs <served page URL> [output folder] [--window=WxH]
//
// Runs the UNEDITED contract check exported by probe_component_selection.mjs
// (real pointer clicks on board, schematic and 3D, the separate schematic tab,
// foreign-revision rejection) and nothing else. probe_schematic_review.mjs
// reaches that check only after its theme, notes and workspace assertions; on a
// project whose schematic lacks what those assert, the selection contract was
// never exercised. This driver asserts nothing of its own beyond "no page
// exception": every selection assertion is the existing one, so the two cannot
// drift. It replaces neither probe and relaxes none of their assertions.
// The same check runs on the workbench page, which hosts the same viewers: give
// it a window that shows schematic and board side by side (--window=2000x1100
// or wider). In a narrower window the workbench shows one view at a time, the
// check's schematic clicks land on the board and it fails -- correctly.
// Reads only: an isolated browser profile, no task API write, no note saved.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {probeComponentSelection} from './probe_component_selection.mjs';

const [url, folderArg] = process.argv.slice(2).filter(arg => !arg.startsWith('--'));
if (!url || !url.startsWith('http://127.0.0.1:')) { console.error('usage: probe_review_selection.mjs <loopback review.html URL> [output folder]'); process.exit(2); }
const folder = path.resolve(folderArg || '.tools/review-selection'); fs.mkdirSync(folder, {recursive: true});
const profile = fs.mkdtempSync(path.join(folder, 'profile-'));
// Default: the window of probe_schematic_review.mjs, the driver the check was written under.
const windowSize = (process.argv.find(arg => arg.startsWith('--window=')) || '--window=1600x1100').slice(9).replace('x', ',');
const chrome = spawn(process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  ['--headless=new', '--disable-gpu', '--no-first-run', '--disable-background-networking',
   `--window-size=${windowSize}`, '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'],
  {windowsHide: true, stdio: 'ignore'});
const sleep = ms => new Promise(r => setTimeout(r, ms));
let socket, failed = null, report = null;
const presses = [];
try {
  const active = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 200 && !fs.existsSync(active); i++) await sleep(50);
  assert.ok(fs.existsSync(active), 'Chrome started');
  const port = fs.readFileSync(active, 'utf8').split('\n')[0];
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
  let seq = 0; const pending = new Map(), errors = [];
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++seq, t = setTimeout(() => reject(Error('CDP timeout ' + method)), 15000);
    pending.set(id, {resolve, reject, t}); socket.send(JSON.stringify({id, method, params}));
  });
  socket.onmessage = event => {
    const m = JSON.parse(event.data);
    if (m.id) { const p = pending.get(m.id); if (p) { clearTimeout(p.t); pending.delete(m.id); m.error ? p.reject(m.error) : p.resolve(m.result); } }
    else if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails);
  };
  const ev = async expression => {
    const r = await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
    if (r.exceptionDetails) throw Error(JSON.stringify(r.exceptionDetails));
    return r.result.value;
  };
  const until = async expression => {
    for (let i = 0; i < 200; i++) {
      try { if (await ev(expression)) return; }
      catch (error) { if (!/Inspected target navigated|Cannot find context|Execution context was destroyed/.test(error.message || '')) throw error; }
      await sleep(50);
    }
    throw Error('Not ready: ' + expression);
  };
  await send('Runtime.enable'); await send('Page.enable');
  await send('Page.navigate', {url});
  await until(`document.readyState==='complete'&&!!document.querySelector('#sch-canvas path')&&!!window.reviewComponentSelection`);
  // Diagnostic only: what lay under each real press, printed when the check fails.
  const traced = async (method, params = {}) => {
    if (method === 'Input.dispatchMouseEvent' && params.type === 'mousePressed') {
      presses.push(await ev(`(()=>{const n=document.elementFromPoint(${Number(params.x)},${Number(params.y)});if(!n)return 'nothing at ${Math.round(params.x)},${Math.round(params.y)}';const names=[];for(let e=n;e&&names.length<6;e=e.parentElement)names.push(e.tagName.toLowerCase()+(e.id?'#'+e.id:'')+(e.dataset&&e.dataset.ref?'[ref='+e.dataset.ref+']':''));return '${Math.round(params.x)},${Math.round(params.y)} in '+innerWidth+'x'+innerHeight+': '+names.join(' < ');})()`));
    }
    return send(method, params);
  };
  await probeComponentSelection({ev, until, send: traced, folder, port});
  assert.deepEqual(errors, [], 'no page exception');
  report = JSON.parse(fs.readFileSync(path.join(folder, 'component-selection-check.json'), 'utf8'));
} catch (error) { failed = error; }
finally { socket?.close(); chrome.kill('SIGKILL'); }
if (failed) {
  console.error('FAILED: ' + (failed.stack || JSON.stringify(failed)));
  for (const line of presses.slice(-4)) console.error('press ' + line);
  process.exit(1);
}
for (const line of report.checks) console.log('ok  ' + line);
console.log('review selection probe passed: ' + report.first + ', ' + report.second + ' · board ' + report.board_sha256.slice(0, 12) + ' · schematic ' + report.schematic_sha256.slice(0, 12));
process.exit(0);

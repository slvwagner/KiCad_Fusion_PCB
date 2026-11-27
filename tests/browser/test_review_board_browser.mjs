// Headless-Chrome check for the combined review page's board+findings view.
//
//   node test_review_board_browser.mjs <served-url> [--parts N] [--findings N]
//
// Asserts the display-chain invariants the sibling browser suites pin, through
// CDP with a throwaway profile: no page exceptions, marker<->leader pairing ==
// visible selected on-face findings, selection survives re-render, double-click
// zooms to the finding bounds (bottom face included), x-ray default, and the
// task API round trip from the page's own controls.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import assert from 'node:assert/strict';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const argv = process.argv;
const url = argv[2];
assert.ok(url && url.startsWith('http://127.0.0.1:'), 'expected a loopback review URL');
const opt = f => { const i = argv.indexOf(f); return i > -1 ? Number(argv[i + 1]) : null; };
const expect = {parts: opt('--parts'), findings: opt('--findings')};
const refIndex=argv.indexOf('--references');
const expectedReferences=refIndex<0?null:argv[refIndex+1].split(',').sort();

const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const outIndex=argv.indexOf('--out-dir');
const folder = path.resolve(outIndex<0?'.tools/review-browser':argv[outIndex+1]);
fs.mkdirSync(folder, {recursive: true});
const profile = fs.mkdtempSync(path.join(folder, 'profile-'));

const chrome = spawn(CHROME, [
  '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check', '--window-size=1600,1100',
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
      errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
    }
  };
  const evalValue = async expression => (await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true})).result.value;
  await send('Runtime.enable');
  await send('Page.enable');
  await send('Page.navigate', {url});
  for (let i = 0; i < 100; i++) {
    const ready = await evalValue("document.readyState==='complete'&&typeof DATA!=='undefined'&&DATA&&document.querySelectorAll('#components tr').length");
    if (ready) break;
    await sleep(100);
  }
  assert.equal(errors.length, 0, 'page initialization threw: '+errors.join('; '));
  const probe = await evalValue(`JSON.stringify({
    rows: document.querySelectorAll('#components tr').length,
    routes: projection.querySelectorAll('[data-face]').length,
    findingsRows: document.querySelectorAll('.finding-row').length,
    markers: document.querySelectorAll('[data-finding-marker]').length,
    leaders: document.querySelectorAll('[data-finding-leader]').length,
    xray: document.getElementById('xray').checked,
    opacity: Number(document.getElementById('opacity').value),
    firstRow: document.querySelector('.finding-row')?.dataset.findingId || null,
    side0: side, view0: view.slice(),
    comps: DATA.components.length,
    references: DATA.components.map(c=>c.reference).sort(),
    selectedFindings: selectedFindings.size,
    selectedRows: document.querySelectorAll('.finding-row[aria-selected="true"]').length,
    chosenFinding,
  })`);
  const d = JSON.parse(probe);
  if (expect.parts != null) assert.equal(d.comps, expect.parts, 'component count');
  if(expectedReferences)assert.deepEqual(d.references,expectedReferences,'component identities');
  if (expect.findings != null) assert.equal(d.findingsRows, expect.findings, 'finding rows');
  assert.ok(d.rows >= 1, 'components table populated');
  assert.equal(d.routes, 2, 'two data-face groups');
  assert.equal(d.xray, true, 'x-ray defaults on');
  assert.equal(d.markers, d.leaders, 'every badge has a leader');
  assert.equal(d.selectedFindings,0,'startup selects no findings');
  assert.equal(d.selectedRows,0,'startup marks no finding rows selected');
  assert.equal(d.chosenFinding,null,'startup has no active finding');
  assert.equal(d.markers,0,'startup draws no finding markers');
  await evalValue(`document.getElementById('finding-select-all').click()`);
  assert.equal(await evalValue('selectedFindings.size'),d.findingsRows,'Select all remains an explicit action');
  await evalValue(`document.documentElement.dataset.reloadPending='yes'`);
  await send('Page.reload');
  for(let i=0;i<100;i++){
    if(await evalValue(`document.documentElement?.dataset.reloadPending!=='yes'&&document.readyState==='complete'&&typeof assignmentReady!=='undefined'&&assignmentReady`))break;
    await sleep(100);
  }
  assert.equal(await evalValue('selectedFindings.size'),0,'reload after Select all also starts empty');
  await evalValue('loadAssignments()');
  assert.equal(await evalValue('selectedFindings.size'),0,'assignment polling does not select findings');
  const {checkBoardControls}=await import('./check_board_controls.mjs');
  await checkBoardControls({send,ev:evalValue});
  // Double-click the first finding: keep view, land on its bounds.
  if (d.firstRow) {
    await evalValue(`document.querySelector('[data-finding-id="${d.firstRow}"]').dispatchEvent(new MouseEvent('dblclick',{bubbles:true}))`);
    await sleep(200);
    const landed = JSON.parse(await evalValue(
      "(()=>{const f=findingById.get('" + d.firstRow + "');const b=f.bounds;"
      + "const cx=(b[0]+b[2])/2, cy=(b[1]+b[3])/2;"
      + "const vx=side==='bottom'?DATA.width-cx:cx;"
      + "return JSON.stringify({okx: vx>=view[0]-.5&&vx<=view[0]+view[2]+.5,"
      + " oky: cy>=view[1]-.5&&cy<=view[1]+view[3]+.5})})()"));
    assert.ok(landed.okx, 'zoom centres finding: x');
    assert.ok(landed.oky, 'zoom centres finding: y');
  }
  assert.equal(errors.length, 0, 'page threw: ' + errors.join('; '));
  const {checkDrcFindings}=await import('./check_drc_findings.mjs');
  await checkDrcFindings({send,ev:evalValue,url,folder,taskActions:argv.includes('--task-actions')});
  assert.equal(errors.length, 0, 'DRC review threw: '+errors.join('; '));
  fs.writeFileSync(path.join(folder, 'board-check.json'), JSON.stringify({url, ...d, passed: true}, null, 1));
  console.log('OK', JSON.stringify({comps: d.comps, rows: d.findingsRows, markers: d.markers}));
} finally {
  chrome.kill('SIGKILL');
}

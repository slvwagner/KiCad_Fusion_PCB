// Selection + kin-aware 90-degree rotation in the interactive 3D viewer.
//   node test_select_rotate.mjs <served-url>
// Asserts, through CDP against headless Chrome (throwaway profile, content
// conditions, exceptions fatal -- the doctrine harness):
//   1. the viewer boots and the page carries the reference -> family map;
//   2. clicking a projected component selects it (status names the ref);
//   3. pressing R steps that family and turns EVERY instance of the same
//      model -- not just the picked one;
//   4. an unrelated family is untouched, the download link appears, Escape
//      deselects.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import assert from 'node:assert/strict';

const url = process.argv[2] || 'http://127.0.0.1:8770/';
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const folder = path.resolve('.tools/release-review-browser');
fs.mkdirSync(folder, {recursive: true});
const profile = fs.mkdtempSync(path.join(folder, 'profile-'));

const sleep = ms => new Promise(r => setTimeout(r, ms));
const chrome = spawn(CHROME, [
  '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
  '--disable-background-networking', '--disable-component-update',
  '--window-size=1600,1100',
  '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank',
], {windowsHide: true, stdio: ['ignore', 'ignore', 'pipe']});

let stderr = '';
chrome.stderr.on('data', b => { stderr = (stderr + b).slice(-2000); });
try {
  const active = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 100 && !fs.existsSync(active); i++) await sleep(50);
  assert.ok(fs.existsSync(active), stderr);
  const port = fs.readFileSync(active, 'utf8').split('\n')[0];
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((res, rej) => { socket.onopen = res; socket.onerror = rej; });
  let seq = 0; const pending = new Map(); const errors = [];
  const send = (method, params = {}) => new Promise((res, rej) => {
    const id = ++seq; pending.set(id, {resolve: res, reject: rej,
      t: setTimeout(() => rej(new Error('timeout ' + method)), 20000)});
    socket.send(JSON.stringify({id, method, params}));
  });
  socket.onmessage = e => { const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) { const p = pending.get(m.id);
      clearTimeout(p.t); pending.delete(m.id); m.error ? p.reject(m.error) : p.resolve(m.result); }
    else if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails.text); };
  const eval_ = async expression => (await send('Runtime.evaluate',
    {expression, returnByValue: true, awaitPromise: true})).result.value;
  await send('Runtime.enable'); await send('Page.enable');
  const t0 = Date.now();
  await send('Page.navigate', {url: url + (url.includes('?') ? '&' : '?') + 'open=' + (Date.now() & 0x7fffffff)});
  for (let i = 0; i < 400; i++) { if (await eval_("!!(window.views3d && window.views3d.shown)")) break; await sleep(200); }
  assert.ok(await eval_("!!(window.views3d && window.views3d.shown)"), 'viewer never booted');
  const loadSeconds = (Date.now() - t0) / 1000;
  // The canvas sits far down the page; CDP input events land in viewport
  // coordinates, so bring it into view first (probe_displayed does the same).
  await eval_("document.getElementById('views3d-live').scrollIntoView()");
  await sleep(300);
  console.log('load-to-shown:', loadSeconds.toFixed(1), 's');

  const kinJson = await eval_(`(() => { const out = {};
    if (!(window.views3d && window.views3d.kin)) return null;
    window.views3d.kin.forEach((list, f) => { out[f] = list.length; });
    return JSON.stringify(out); })()`);
  assert.ok(kinJson, 'no family map bound in the viewer');
  const kin = JSON.parse(kinJson);
  assert.ok(Object.keys(kin).length > 0, 'family map is empty');
  const multi = Object.entries(kin).filter(([, n]) => n > 1).sort((a, b) => b[1] - a[1])[0];
  const otherKey = Object.keys(kin).find(f => f !== multi?.[0]);
  if (!multi) { console.log('OK: no multi-instance family bound; single-family rotation still asserted'); }
  const fam = multi ? multi[0] : Object.keys(kin)[0];
  const nInst = kin[fam];

  // Project one instance of the family to screen coordinates and click it.
  const spot = JSON.parse(await eval_(`(() => {
    const list = window.views3d.kin.get(${JSON.stringify(fam)});
    const g0 = list[0];
    const box = new THREE.Box3().setFromObject(g0);
    const c = box.getCenter(new THREE.Vector3());
    const p = c.clone().project(window.views3d.camera);
    const r = window.views3d.renderer.domElement.getBoundingClientRect();
    return JSON.stringify({x: (p.x + 1) / 2 * r.width + r.left,
                           y: (1 - (p.y + 1) / 2) * r.height + r.top, ref: g0.name});
  })()`));
  assert.ok(Number.isFinite(spot.x) && spot.x >= 0 && spot.y >= 0, 'projected pick point off-screen');

  await send('Input.dispatchMouseEvent', {type: 'mousePressed', x: spot.x, y: spot.y, button: 'left', clickCount: 1});
  await send('Input.dispatchMouseEvent', {type: 'mouseReleased', x: spot.x, y: spot.y, button: 'left', clickCount: 1});
  await sleep(150);
  assert.equal(await eval_("window.views3d.selectedRef()"), spot.ref,
    'click did not select the projected instance');

  const snapshots = JSON.parse(await eval_(`JSON.stringify({
    family: (window.views3d.kin.get(${JSON.stringify(fam)}) || []).map(g => g.matrix.elements.slice(0, 16)),
    otherSteps: (window.views3d.familySteps.get(${JSON.stringify(otherKey)}) || 0),
    link: !!document.querySelector('#views3d-canvas a[download="board3d-rotations.json"]') })`));

  for (const type of ['rawKeyDown', 'keyUp']) {
    await send('Input.dispatchKeyEvent', {type, key: 'r', code: 'KeyR',
      windowsVirtualKeyCode: 82, nativeVirtualKeyCode: 82, text: 'r'});
  }
  await sleep(200);

  const after = JSON.parse(await eval_(`JSON.stringify({
    family: (window.views3d.kin.get(${JSON.stringify(fam)}) || []).map(g => g.matrix.elements.slice(0, 16)),
    step: window.views3d.familySteps.get(${JSON.stringify(fam)}) || 0,
    otherSteps: (window.views3d.familySteps.get(${JSON.stringify(otherKey)}) || 0),
    link: !!document.querySelector('#views3d-canvas a[download="board3d-rotations.json"]') })`));
  assert.equal(after.family.length, nInst, 'family instance count changed');
  // Kin rotation: every instance of the family must have turned.
  const movedAll = after.family.every((m, i) =>
    m.some((v, j) => Math.abs(v - (snapshots.family[i] || m)[j]) > 1e-9));
  assert.ok(movedAll || nInst === 1 && after.step === 1,
    'not every family instance rotated');
  await send('Input.dispatchKeyEvent', {type: 'rawKeyDown', key: 'Escape', windowsVirtualKeyCode: 27});
  assert.equal(await eval_("window.views3d.selectedRef()"), null, 'Escape did not deselect');
  assert.equal(after.link, true, 'rotation download link never appeared');
  assert.equal(after.step, 1, 'family step counter did not advance by one');
  assert.ok(!otherKey || after.otherSteps === 0, 'unrelated family was rotated');
  assert.equal(errors.length, 0, 'page threw: ' + errors.join('; '));
  console.log('OK', JSON.stringify({family: fam, instances: nInst, step: after.step,
    loadSeconds: +loadSeconds.toFixed(1)}));
} finally {
  chrome.kill('SIGKILL');
}
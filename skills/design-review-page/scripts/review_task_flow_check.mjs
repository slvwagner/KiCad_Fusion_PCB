// Headless-Chrome check: assignment must WORK on the served review page —
// the task API the page wires to, driven through the page's own UI, and
// each choice must survive a full page reload.
//
//   node review_task_flow_check.mjs <http://127.0.0.1:8770/.../review.html>
//
// The served URL is required (a file:// page has no /api/tasks to wire to;
// running the check against the live serving host is the point).
// Uses a throwaway browser profile under .tools/ (never the user's profile).
// Asserts through CDP, by content, never by timer. Touched rows are restored
// at the end — unassigned, active, instructions cleared — so the queue the
// reviewer opens is as it was found (the ledger keeps the history).
// PRECONDITION (measured 2026-11-02): the flow needs at least TWO UNASSIGNED
// rows (one user flow, one AI flow). An instruction-staged reviewer queue
// (every row owner 'ai') cannot run the check as-is: free two rows with the
// assign API first (owner unassigned, the row's current revision), run, then
// re-stage. The check restores to unassigned + instructions cleared — its
// as-found contract assumes a PRISTINE queue, not a prepared reviewer queue.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import assert from 'node:assert/strict';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const target = process.argv[2];
const origin = new URL(target).origin;
assert.ok(target && /^https?:\/\//.test(target),
  'usage: review_task_flow_check.mjs <http URL of review.html>');
const INSTRUCTIONS = 'Check the pad anchor before shortening.';
const IGNORE_NOTE = 'covered by the routing review';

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
let reviewId = null;
let token = null;
const touched = [];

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
  // Poll on CONTENT — a condition the page itself renders — never a bare timer.
  const until = async (expr, what) => {
    let v = null;
    for (let i = 0; i < 240 && (v = await evaluate(expr)) === null; i++) await sleep(50);
    assert.ok(v !== null, 'never converged: ' + what);
    return v;
  };
  // A fresh navigation must reach the shared task queue before any click.
  const open = async () => {
    await send('Page.navigate', {url: target});
    await until(
      `document.querySelectorAll('.finding-row').length>0 && assignmentReady===true ? true : null`,
      'findings rendered and task queue wired (assignmentReady)');
    const ids = await evaluate(`[FINDING_REVIEW.review_id, assignmentToken]`);
    reviewId = ids[0];
    token = ids[1];
  };
  const row = id =>
    `document.querySelector('.finding-row[data-finding-id='+JSON.stringify(${JSON.stringify(id)})+']')`;
  // First selectable current finding, in row order — still unassigned.
  const firstFree = async () => evaluate(`[...document.querySelectorAll('.finding-row')]
    .map(r=>r.dataset.findingId)
    .filter(id=>{const f=findingById.get(id);
      return f?.status!=='resolved'&&f?.status!=='out_of_scope'
        &&(assignedTasks.get(id)?.owner||'unassigned')==='unassigned';})[0]`);

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride',
    {width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false});
  await open();

  // ---- 1. Assign to me, and the choice must survive a reload ------------
  const userPick = await firstFree();
  assert.ok(userPick, 'no selectable finding row');
  touched.push(userPick);
  await evaluate(`${row(userPick)}.click(); $('assign-user').click();`);
  await until(`assignmentBusy===false && assignedTasks.get(${JSON.stringify(userPick)})?.owner==='user' ? true : null`,
    'assign-to-me round trip');
  await open(); // a full reload, like the reviewer closing and reopening
  const badge = await until(
    `(()=>{const b=document.querySelector('.finding-row[data-finding-id='+JSON.stringify(${JSON.stringify(userPick)})+'] .assignment-badge');
      return b&&assignedTasks.get(${JSON.stringify(userPick)})?.owner==='user'?b.textContent:null})()`,
    'assignment persists after reload');
  assert.ok(badge && badge.includes('Assigned to me'), 'owner did not persist across reload: ' + badge);

  // ---- 2. Assign to AI with instructions; both survive a reload ---------
  const aiPick = await firstFree();
  assert.ok(aiPick && aiPick !== userPick, 'no free finding row for the AI flow');
  touched.push(aiPick);
  await evaluate(`${row(aiPick)}.click(); $('assign-ai').click();`);
  await until(`document.getElementById('finding-instructions-dialog')?.open ? true : null`,
    'AI instruction dialog opened');
  await evaluate(`(() => {
    const f=document.getElementById('finding-instructions-message');
    f.value=${JSON.stringify(INSTRUCTIONS)};
    f.dispatchEvent(new Event('input',{bubbles:true}));
    document.getElementById('finding-instructions-save').click();
  })()`);
  await until(`assignmentBusy===false && assignedTasks.get(${JSON.stringify(aiPick)})?.owner==='ai'
      && assignedTasks.get(${JSON.stringify(aiPick)})?.instruction_message===${JSON.stringify(INSTRUCTIONS)} ? true : null`,
    'AI assignment + instructions round trip');
  await open();
  await until(`assignedTasks.get(${JSON.stringify(aiPick)})?.owner==='ai' ? true : null`,
    'AI assignment persists after reload');
  const preview = await until(
    `(()=>{const r=${row(aiPick)};return r?.querySelector('.instruction-preview')?.textContent||null})()`,
    'instruction preview rendered');
  assert.ok(preview.startsWith('AI instructions:'), 'instruction preview missing on the row');

  // ---- 3. Ignore with a message; it survives a reload -------------------
  await evaluate(`${row(userPick)}.click(); $('ignore-findings').click();`);
  await until(`document.getElementById('ignore-dialog')?.open ? true : null`, 'ignore dialog opened');
  await evaluate(`(() => {
    const f=document.getElementById('ignore-message');
    f.value=${JSON.stringify(IGNORE_NOTE)};
    document.getElementById('ignore-confirm').click();
  })()`);
  await until(`assignedTasks.get(${JSON.stringify(userPick)})?.disposition==='ignored' ? true : null`,
    'ignore round trip');
  await open();
  assert.ok(await until(
    `assignedTasks.get(${JSON.stringify(userPick)})?.disposition==='ignored' ? true : null`,
    'ignore persists after reload'), 'ignore did not persist across reload');
  // An ignored row leaves the default "active" view by design; show all
  // states before looking at its rendered note.
  await evaluate(`(() => {
    const s=$('finding-state');
    if(s.value==='all')return;
    s.value='all';
    s.dispatchEvent(new Event('change',{bubbles:true}));
  })()`);
  const note = await until(
    `(()=>{const r=${row(userPick)};return r?.querySelector('.ignore-note')?.textContent||null})()`,
    'ignore note rendered');
  assert.ok(note.includes(IGNORE_NOTE), 'ignore message missing on the row');

  // ---- 4. Edit AI instructions opens prefilled on an AI-owned finding ---
  await evaluate(`${row(aiPick)}.click();`);
  assert.equal(await until(`!$('edit-ai-instructions').disabled ? true : null`,
    'edit-ai-instructions enabled for an AI-owned finding'), true);
  await evaluate(`$('edit-ai-instructions').click();`);
  await until(`document.getElementById('finding-instructions-dialog')?.open ? true : null`,
    'edit dialog opened');
  const prefilled = await evaluate(
    `document.getElementById('finding-instructions-message').value`);
  assert.equal(prefilled, INSTRUCTIONS, 'edit dialog did not load the saved instructions');
  await evaluate(`document.getElementById('finding-instructions-cancel').click();`);

  assert.deepEqual(errors, [], 'page threw: ' + errors.join('; '));
  console.log('PASS', JSON.stringify({
    userPick, aiPick, badge, preview, ignoreMessage: IGNORE_NOTE}));
} finally {
  try { socket?.close(); } catch { /* already gone */ }
  chrome.kill();
  // Leave the queue as it was found; the ledger keeps the history.
  let outcome;
  try {
    if (reviewId && token && touched.length) {
      const restored = await restore(touched);
      outcome = restored ?? 'null';
    } else {
      outcome = 'skipped: ' + JSON.stringify({
        touched: touched.length, reviewId: Boolean(reviewId), token: Boolean(token)});
    }
  } catch (e) {
    outcome = 'FAILED: ' + e.message;
  }
  console.log('CLEANUP', outcome);
  try { fs.rmSync(profile, {recursive: true, force: true}); } catch { /* in use */ }
}

async function restore(ids) {
  if (!ids.length || !reviewId || !token) return null;
  const done = [];
  const post = async (op, body) => {
    const r = await fetch(origin + op, {method: 'POST',
      headers: {'Content-Type': 'application/json',
        'X-Review-Token': token, 'Origin': origin},
      body: JSON.stringify({review_id: reviewId, ...body})});
    const text = await r.text();
    if (!r.ok) throw Error(`${op} -> ${r.status} ${text.slice(0, 200)}`);
    return JSON.parse(text);
  };
  const read = async () =>
    (await (await fetch(origin + '/api/tasks?review=' +
      encodeURIComponent(reviewId))).json()).tasks;
  // Op, refresh, repeat: every save bumps a revision, so each step reads the
  // current state. A cleared instruction (empty message) is done: clearing
  // bumps the revision but ownership still has to round trip on its own.
  for (const id of ids) {
    for (let pass = 0; pass < 8; pass++) {
      const t = (await read()).find(x => x.id === id);
      if (!t) break;
      // an instruction can survive on ANY owner; but the platform law is
      // edit_only clears need the AI owner. A message sitting under another
      // owner is first CLAIMED (one post sets owner ai and the message —
      // here the empty replacement — then the next pass edits it clean).
      if (t.instruction_message && t.owner !== 'ai') {
        await post('/api/tasks/instructions', {items: [{
          finding_id: id, expected_revision: t.revision,
          expected_instruction_revision: t.instruction_revision}],
          message: '', edit_only: false});
      } else if (t.instruction_message) {
        await post('/api/tasks/instructions', {items: [{
          finding_id: id, expected_revision: t.revision,
          expected_instruction_revision: t.instruction_revision}],
          message: '', edit_only: true});
      } else if (t.disposition === 'ignored') {
        await post('/api/tasks/disposition', {items: [{
          finding_id: id, expected_revision: t.disposition_revision}],
          disposition: 'active'});
      } else if (t.owner !== 'unassigned') {
        await post('/api/tasks/assign', {assignments: [{
          finding_id: id, expected_revision: t.revision}], owner: 'unassigned'});
      } else break;
    }
    const t = (await read()).find(x => x.id === id);
    if (t && (t.owner !== 'unassigned' || t.disposition === 'ignored' || t.instruction_message)) {
      throw Error('the check could not restore ' + id);
    }
    done.push(id);
  }
  return done;
}
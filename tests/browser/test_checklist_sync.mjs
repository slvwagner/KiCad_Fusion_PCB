// Durable checklist behavior on an isolated fixture; restores saved answers.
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
  const evaluate=async expression=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;};
  const until=async(fn,label)=>{for(let i=0;i<180;i++){const v=await fn();if(v)return v;await sleep(50);}throw Error('Timeout: '+label);};
  const read=async()=>await(await fetch(new URL('/api/review-checklist',url))).json();
  const save=async changes=>{const current=await read();const r=await fetch(new URL('/api/review-checklist',url),{method:'POST',headers:{'Content-Type':'application/json','Origin':new URL(url).origin,'X-Review-Token':current.csrf_token},body:JSON.stringify({key:current.key,expected_revision:current.revision,changes})});assert.ok(r.ok,await r.text());};
  await send('Page.enable');await send('Runtime.enable');
  const open=async()=>{await send('Page.navigate',{url});await until(()=>evaluate(`document.getElementById('review-checklist-status')?.textContent==='Saved to review history.'`),'checklist ready');};
  await open();const original=(await read()).value;
  try {
    await evaluate(`document.getElementById('prep-reviewer').value='Fixture reviewer';document.getElementById('prep-reviewer').dispatchEvent(new Event('input'));document.getElementById('prep-notes').value='First note';document.getElementById('prep-notes').dispatchEvent(new Event('input'));const box=document.querySelector('#release-checklist [data-step]');box.checked=true;box.dispatchEvent(new Event('change'));`);
    await until(async()=>{const v=(await read()).value;return v.notes==='First note'&&v.reviewer==='Fixture reviewer'&&v.checks[0];},'durable save');
    await open();assert.equal(await evaluate(`document.getElementById('prep-notes').value`),'First note');
    await save({reviewer:'Remote reviewer'});
    await evaluate(`document.getElementById('prep-notes').value='Independent local note';document.getElementById('prep-notes').dispatchEvent(new Event('input'));`);
    await until(async()=>{const v=(await read()).value;return v.reviewer==='Remote reviewer'&&v.notes==='Independent local note';},'three-way independent merge');
    await until(()=>evaluate(`document.getElementById('review-checklist-status').textContent==='Saved to review history.'`),'merged ready');
    await save({notes:'Remote conflicting note'});
    await evaluate(`document.getElementById('prep-notes').value='Local conflicting draft';document.getElementById('prep-notes').dispatchEvent(new Event('input'));`);
    await until(()=>evaluate(`document.getElementById('review-checklist-status').textContent.includes('Another saved review differs')`),'conflict shown');
    assert.equal(await evaluate(`document.getElementById('prep-notes').value`),'Local conflicting draft');
    assert.equal((await read()).value.notes,'Remote conflicting note');
    await evaluate(`Array.from(document.querySelectorAll('button')).find(b=>b.textContent==='Use saved review').click()`);
    assert.equal(await evaluate(`document.getElementById('prep-notes').value`),'Remote conflicting note');
    const activity=await(await fetch(new URL('/api/review-activity',url))).json();
    assert.ok(activity.events.some(e=>e.kind==='checklist'));
    assert.deepEqual(errors,[]);console.log('PASS checklist persistence, reload, independent-edit merge, conflict preservation and activity history');
  } finally { await save(original);await open();assert.deepEqual((await read()).value,original); }
} finally {try{socket?.close();}catch{}chrome.kill('SIGKILL');}

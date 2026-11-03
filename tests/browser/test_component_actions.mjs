// Component actions on an isolated served fixture. Restores touched component state.
//
//   node test_component_actions.mjs <isolated-served-url> [--work]
//
// Modeled on skills/design-review-page/scripts/review_browser_check.mjs: a
// throwaway profile under .tools/release-review-browser (never the user's), a
// content-condition wait, and Runtime.exceptionThrown collected as failure.
// Run only on disposable fixtures; user queues are not test data.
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
  const until=async fn=>{for(let i=0;i<160;i++){const r=await fn();if(r)return r;await sleep(50);}throw Error('component state timeout');};
  await send('Page.enable');await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  const open=async()=>{await send('Page.navigate',{url});await until(()=>evaluate(`document.getElementById('component-task-status')?.textContent.includes('saved locally')`));};
  await open();
  const review=await evaluate('COMPONENT_REVIEW.review_id');
  const read=async()=>await(await fetch(new URL('/api/tasks?review='+review,url))).json();
  const free=(await read()).tasks.find(t=>t.owner==='unassigned'&&t.disposition==='active'&&!t.instruction_message&&!t.ignore_message);
  assert.ok(free,'Use an isolated fixture with an untouched component');
  const ref=free.id.slice(10),id=free.id;
  const state=async()=> (await read()).tasks.find(t=>t.id===id);
  const select=async()=>{await evaluate(`(()=>{const s=document.getElementById('component-search');s.value=${JSON.stringify(ref)};s.dispatchEvent(new Event('input',{bubbles:true}));document.querySelector('#component-table tbody tr').click();})()`);};
  const click=async name=>{await until(()=>evaluate(`!document.getElementById(${JSON.stringify(name)}).disabled`));await evaluate(`document.getElementById(${JSON.stringify(name)}).click()`);};
  const post=async(op,body)=>{const q=await read();const r=await fetch(new URL('/api/tasks/'+op,url),{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':q.csrf_token,'Origin':new URL(url).origin},body:JSON.stringify({review_id:review,...body})});assert.ok(r.ok,await r.text());};
  try {
    await select();await click('component-me');await until(async()=> (await state()).owner==='user');
    await open();assert.equal((await state()).owner,'user');await select();
    await click('component-ai');await until(()=>evaluate(`document.getElementById('component-instructions-dialog')?.open`));
    await evaluate(`document.getElementById('component-instructions-message').value='Check the connector pins';document.getElementById('component-instructions-save').click()`);
    await until(async()=> (await state()).instruction_message==='Check the connector pins');
    await select();await click('component-edit-instructions');
    await evaluate(`document.getElementById('component-instructions-message').value='Verify pin 1 against the schematic';document.getElementById('component-instructions-save').click()`);
    await until(async()=> (await state()).instruction_message==='Verify pin 1 against the schematic');
    await open();assert.equal((await state()).instruction_message,'Verify pin 1 against the schematic');await select();
    await click('component-ignore');await evaluate(`document.getElementById('component-ignore-message').value='Fixture decision';document.getElementById('component-ignore-save').click()`);
    await until(async()=> (await state()).disposition==='ignored');await select();await click('component-edit-ignore');
    await evaluate(`document.getElementById('component-ignore-message').value='Updated fixture decision';document.getElementById('component-ignore-save').click()`);
    await until(async()=> (await state()).ignore_message==='Updated fixture decision');
    await open();assert.equal((await state()).ignore_message,'Updated fixture decision');await select();await click('component-restore');
    await until(async()=> (await state()).disposition==='active');await select();await click('component-unassign');await until(async()=> (await state()).owner==='unassigned');
    await evaluate(`document.getElementById('component-table').dispatchEvent(new KeyboardEvent('keydown',{key:'Home',bubbles:true}));document.getElementById('component-table').dispatchEvent(new KeyboardEvent('keydown',{key:'m',bubbles:true}));`);
    await until(async()=> (await state()).owner==='user');
    await evaluate(`document.getElementById('component-review').scrollIntoView({block:'start'})`);
    let shot=await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
    fs.writeFileSync(path.join(folder,'components.png'),Buffer.from(shot.data,'base64'));
    if(process.argv.includes('--work')) {
      assert.ok(await evaluate(`document.querySelectorAll('#work-outcomes [data-work-item]').length>0`));
      assert.ok(await evaluate(`Boolean(document.getElementById('workflow'))`));
      await evaluate(`document.getElementById('work-outcomes').scrollIntoView({block:'start'})`);
      shot=await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
      fs.writeFileSync(path.join(folder,'work-outcomes.png'),Buffer.from(shot.data,'base64'));
      if(await evaluate(`Boolean(document.querySelector('#work-outcomes [data-work-finding]'))`)){
        await evaluate(`document.querySelector('#work-outcomes [data-work-finding]').click()`);
        assert.ok(await evaluate(`selectedFindings.size>0`));
      }
    }
    assert.deepEqual(errors,[]);
    console.log('PASS component assignment, keyboard action, edited instructions and ignore messages, reload persistence and restore');
  } finally {
    let t=await state();
    if(t.disposition==='ignored'||t.ignore_message)await post('disposition',{items:[{finding_id:id,expected_revision:t.disposition_revision}],disposition:'active'});
    t=await state();
    if(t.owner!=='ai')await post('assign',{owner:'ai',assignments:[{finding_id:id,expected_revision:t.revision}]});
    t=await state();await post('instructions',{items:[{finding_id:id,expected_revision:t.revision,expected_instruction_revision:t.instruction_revision||0}],message:'',edit_only:true});
    t=await state();await post('assign',{owner:'unassigned',assignments:[{finding_id:id,expected_revision:t.revision}]});
  }
} finally { try{socket?.close();}catch{} chrome.kill('SIGKILL'); }

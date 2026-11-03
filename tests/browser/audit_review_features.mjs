// Read-only feature inventory from rendered 2D, 3D and native-project modes.
//
//   node audit_review_features.mjs <active-served-url> <output.json>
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
      errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
    }
  };
  await send('Runtime.enable');
  const evaluate=async expression=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;};
  await send('Page.enable');await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await send('Page.navigate',{url});
  for(let i=0;i<300;i++){if(await evaluate(`!!window.boardView`))break;await sleep(100);}
  assert.ok(await evaluate(`!!window.boardView`),'The URL is not an active board review (it may have been superseded)');
  const probe=()=>evaluate(`({mode:window.boardView?.mode?.()||'unavailable',buttons:[...document.querySelectorAll('button[id]')].map(e=>({id:e.id,label:e.textContent.trim().slice(0,90),disabled:e.disabled,visible:!!e.getClientRects().length})),selects:[...document.querySelectorAll('select[id]')].map(e=>({id:e.id,options:[...e.options].map(o=>({value:o.value,label:o.textContent}))})),inputs:[...document.querySelectorAll('input[id],textarea[id]')].map(e=>({id:e.id,type:e.type})),sections:[...document.querySelectorAll('section[id],nav[id]')].map(e=>e.id),downloads:[...document.querySelectorAll('a[download]')].map(e=>({label:e.textContent.trim().slice(0,100),href:e.getAttribute('href')})),links:[...document.querySelectorAll('#review-navigation a')].map(e=>({text:e.textContent,href:e.getAttribute('href')}))})`);
  const result={url,resolved_url:await evaluate('location.href'),title:await evaluate('document.title'),views:{},page_errors:errors};
  result.views['2d']=await probe();
  await evaluate(`window.boardView?.set('3d')`);
  for(let i=0;i<300;i++){if(await evaluate(`!!window.board3D?.ready`))break;await sleep(100);}
  result.views['3d']=await probe();
  if(await evaluate(`!!document.getElementById('board-view-kicad')`)){await evaluate(`document.getElementById('board-view-kicad').click()`);result.views.kicad=await probe();}
  fs.writeFileSync(process.argv[3],JSON.stringify(result,null,2));
  console.log(JSON.stringify({views:Object.keys(result.views),buttons:result.views['3d'].buttons.length,page_errors:errors}));
} finally{try{socket?.close();}catch{}chrome.kill('SIGKILL');}

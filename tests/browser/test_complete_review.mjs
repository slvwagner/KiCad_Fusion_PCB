// Complete review: real 3D geometry and real browser CAD/model downloads.
//
//   node test_complete_review.mjs <isolated-served-url>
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
  const until=async (fn,label)=>{for(let i=0;i<300;i++){const r=await fn();if(r)return r;await sleep(100);}throw Error('Timeout: '+label);};
  await send('Page.enable');await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await send('Page.navigate',{url});
  await until(()=>evaluate(`Boolean(window.boardView&&document.getElementById('board-view-3d'))`),'3D controls');
  await evaluate(`window.boardView.set('3d')`);
  const meshes=await until(()=>evaluate(`(()=>{let n=0;const v=window.board3D;const g=v?.model??v?.scene;g?.traverse(o=>{if(o.isMesh&&o.geometry?.attributes?.position?.count>0)n++;});return n;})()`),'loaded model geometry');
  assert.ok(meshes>0);
  assert.ok(await evaluate(`Boolean(document.querySelector('#review-header #kicad-open-header'))`),'sticky native project action missing');
  assert.ok(await evaluate(`Boolean(document.querySelector('#kicad-review-panel #kicad-open'))`),'reference panel launch button missing');
  const nav=await evaluate(`Array.from(document.querySelectorAll('#review-navigation a[href^="#"]'),a=>({href:a.getAttribute('href'),exists:!!document.getElementById(a.hash.slice(1))}))`);
  assert.ok(nav.every(a=>a.exists),'Broken header anchors: '+JSON.stringify(nav));
  await evaluate(`document.querySelector('#review-navigation a[href="#downloads"]').click()`);
  await until(()=>evaluate(`(()=>{const section=document.getElementById('downloads').getBoundingClientRect(),header=document.getElementById('review-header').getBoundingClientRect();return location.hash==='#downloads'&&section.top>=header.bottom-2&&section.top<header.bottom+60;})()`),'Downloads header click and visible heading');
  // Intercept only the launch request: verify the actual click's package identity
  // without opening a desktop window as a browser-test side effect.
  let launchRequest=null,launchError=null;
  const previousMessage=socket.onmessage;
  socket.onmessage=event=>{
    const message=JSON.parse(event.data);
    if(message.method==='Fetch.requestPaused') {
      try {launchRequest=JSON.parse(message.params.request.postData);}catch(error){launchError=error;}
      send('Fetch.fulfillRequest',{requestId:message.params.requestId,responseCode:200,responseHeaders:[{name:'Content-Type',value:'application/json'}],body:Buffer.from(JSON.stringify({opened:true,project:'isolated-browser-launch-stub',pid:0})).toString('base64')}).catch(error=>launchError=error);
    } else previousMessage(event);
  };
  await send('Fetch.enable',{patterns:[{urlPattern:'*/api/kicad/open',requestStage:'Request'}]});
  await until(()=>evaluate(`!document.getElementById('kicad-open').disabled`),'KiCad availability');
  const expectedArchive=await evaluate('window.KICAD_REVIEW.archive.sha256');
  await evaluate(`document.querySelector('#review-header #kicad-open-header').click()`);
  await until(async()=>launchRequest||launchError,'native launch request');
  assert.equal(launchError,null);assert.equal(launchRequest.archive_sha256,expectedArchive);
  await until(()=>evaluate(`document.getElementById('kicad-workspace').textContent==='isolated-browser-launch-stub'`),'launch callback');
  launchRequest=null;
  await until(()=>evaluate(`!document.getElementById('kicad-open').disabled`),'panel launch ready');
  await evaluate(`document.querySelector('#kicad-review-panel #kicad-open').click()`);
  await until(async()=>launchRequest||launchError,'panel launch request');
  assert.equal(launchError,null);assert.equal(launchRequest.archive_sha256,expectedArchive);
  await send('Fetch.disable');socket.onmessage=previousMessage;

  await evaluate(`window.boardView.set('2d')`);assert.equal(await evaluate(`window.boardView.mode()`),'2d');
  await evaluate(`window.boardView.set('3d')`);assert.equal(await evaluate(`window.boardView.mode()`),'3d');
  assert.ok(await evaluate(`Boolean(document.getElementById('board-view-kicad'))`),'KiCad view mode missing');
  await evaluate(`window.__automaticNativeLaunches=0;const previous=window.fetch;window.fetch=(input,...args)=>{if(String(input).endsWith('/api/kicad/open'))window.__automaticNativeLaunches++;return previous(input,...args);};document.getElementById('board-view-kicad').click()`);
  assert.equal(await evaluate('window.boardView.mode()'),'kicad');
  assert.ok(await evaluate(`!document.getElementById('kicad-review-panel').hidden&&document.getElementById('views3d-live').hidden&&document.querySelector('#board-column .stage').hidden`),'KiCad panel visibility');
  assert.equal(await evaluate(`document.getElementById('board-view-kicad').getAttribute('aria-pressed')`),'true');
  await evaluate(`window.boardView.set('invalid-mode')`);assert.equal(await evaluate('window.boardView.mode()'),'kicad');
  await evaluate(`document.getElementById('board-view-2d').click()`);assert.equal(await evaluate('window.boardView.mode()'),'2d');
  assert.ok(await evaluate(`document.getElementById('kicad-review-panel').hidden&&!document.querySelector('#board-column .stage').hidden`));
  assert.equal(await evaluate('window.__automaticNativeLaunches'),0,'Mode switching must not launch native applications');
  const downloads=path.resolve(folder,'downloads-'+Date.now());fs.mkdirSync(downloads,{recursive:true});
  await send('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:downloads});
  const files=await evaluate(`Array.from(document.querySelectorAll('a[download][data-sha256]'),a=>({href:a.href,sha256:a.dataset.sha256,name:a.textContent.trim()}))`);
  const checked=[];
  for(const ext of ['.zip','.step','.glb','.f3z']) {
    const item=files.find(x=>new URL(x.href).pathname.toLowerCase().endsWith(ext));
    assert.ok(item,'Missing downloadable '+ext);
    const previous=new Set(fs.readdirSync(downloads));
    await evaluate(`Array.from(document.querySelectorAll('a[download][data-sha256]')).find(a=>a.href===${JSON.stringify(item.href)}).click()`);
    const name=await until(async()=>fs.readdirSync(downloads).find(n=>!previous.has(n)&&!n.endsWith('.crdownload')&&!n.endsWith('.tmp')),'browser download '+ext);
    const bytes=fs.readFileSync(path.join(downloads,name));
    const digest=(await import('node:crypto')).createHash('sha256').update(bytes).digest('hex');
    assert.equal(digest,item.sha256,'Downloaded bytes differ: '+name);
    checked.push({name,bytes:bytes.length,sha256:digest});
  }
  if(process.argv.includes('--readback')) {
    await evaluate(`window.boardView.set('kicad')`);
    await until(()=>evaluate(`document.getElementById('kicad-workspaces').options.length>0&&!document.getElementById('kicad-scan').disabled`),'saved workspace selector');
    assert.ok(await evaluate(`document.getElementById('kicad-prepare').disabled&&document.getElementById('kicad-publish').disabled`),'unqualified apply must stay disabled');
    await evaluate(`document.getElementById('kicad-scan').click()`);
    await until(()=>evaluate(`document.getElementById('kicad-job-status').textContent.startsWith('Saved changes captured.')`),'immutable saved-file capture');
    const links=await evaluate(`Array.from(document.querySelectorAll('#kicad-readback-downloads a'),a=>({href:a.href,label:a.textContent}))`);
    assert.equal(links.length,3);
    for(const item of links) {
      const response=await fetch(item.href);assert.equal(response.status,200);
      assert.ok((await response.arrayBuffer()).byteLength>0);
    }
    await evaluate(`document.getElementById('kicad-review-panel').scrollIntoView({block:'start'})`);
    const screenshot=await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
    fs.writeFileSync(path.join(folder,'native-readback.png'),Buffer.from(screenshot.data,'base64'));
  }
  await evaluate(`(document.getElementById('review-downloads')||document.getElementById('downloads')).scrollIntoView({block:'start'})`);
  const shot=await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
  fs.writeFileSync(path.join(folder,'complete-downloads.png'),Buffer.from(shot.data,'base64'));
  assert.deepEqual(errors,[]);
  const result={passed:true,meshes,actual_browser_downloads:checked,native_project_action_present:true,sticky_download_navigation_verified:true,launch_package_identity_verified:true,desktop_launch_suppressed:true,both_launch_controls_verified:true};
  fs.writeFileSync(path.join(folder,'complete-review-check.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result,null,2));
} finally {try{socket?.close();}catch{}chrome.kill('SIGKILL');}

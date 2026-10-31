// Verify the 3D viewer's new controls: standing light = dusk (exposure),
// bodies/board split present, the components toggle flips visibility.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const [url = 'http://127.0.0.1:8793/'] = process.argv.slice(2);
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const folder = path.resolve('.tools/review-shot');
fs.mkdirSync(folder, {recursive: true});
const profile = fs.mkdtempSync(path.join(folder, 'profile-'));
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run',
  '--window-size=1600,1100', '--remote-debugging-port=0', `--user-data-dir=${profile}`]);
const sleep = ms => new Promise(r => setTimeout(r, ms));
try {
  const active = path.join(profile, 'DevToolsActivePort');
  try { fs.unlinkSync(active); } catch {}
  for (let i = 0; i < 100 && !fs.existsSync(active); i++) await sleep(50);
  const port = fs.readFileSync(active, 'utf8').split('\n')[0];
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((res, rej) => { socket.onopen = res; socket.onerror = rej; });
  let seq = 0; const pending = new Map(); const errors = [];
  const send = (method, params = {}) => new Promise((res, rej) => {
    const id = ++seq; pending.set(id, {resolve: res, reject: rej});
    socket.send(JSON.stringify({id, method, params}));
  });
  socket.onmessage = e => { const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) { pending.get(m.id).resolve(m.result); pending.delete(m.id); }
    else if (m.method === 'Runtime.exceptionThrown') errors.push(JSON.stringify(m.params.exceptionDetails).slice(0, 600)); };
  const eval_ = async expression => (await send('Runtime.evaluate',
    {expression, returnByValue: true, awaitPromise: true})).result.value;
  await send('Runtime.enable'); await send('Page.enable');
  await send('Page.navigate', {url});
  for (let i = 0; i < 400; i++) { if (await eval_("!!(window.views3d && window.views3d.shown)")) break; await sleep(150); }

  const state = await eval_(`(() => {
    const {renderer, shown} = window.views3d;
    const bodies = shown.getObjectByName('bodies');
    const board = shown.getObjectByName('board');
    let bm = 0, bom = 0;
    if (bodies) bodies.traverse(o => { if (o.isMesh) bm++; });
    if (board) board.traverse(o => { if (o.isMesh) bom++; });
    const duskBtn = document.querySelector('button[data-v3dlight="dusk"]');
    const compBtn = document.querySelector('button[data-v3dshow="bodies"]');
    return JSON.stringify({
      exposure: renderer.toneMappingExposure,     // dusk = 0.7, studio = 0.95
      bodiesGroup: !!bodies, boardGroup: !!board,
      bodyMeshes: bm, boardMeshes: bom,
      duskMarkedActive: !!(duskBtn && duskBtn.classList.contains('active')),
      compBtnPresent: !!compBtn,
      compPressed: compBtn ? compBtn.getAttribute('aria-pressed') : null,
    });
  })()`);
  console.log('boot state:', state);

  // toggle off, measure, toggle back on
  await eval_("document.querySelector('button[data-v3dshow=\"bodies\"]').click()");
  for (let i = 0; i < 10; i++) await sleep(100);
  const off = await eval_(`(() => {
    const shown = window.views3d.shown;
    const bodies = shown.getObjectByName('bodies');
    return JSON.stringify({bodiesVisible: !!(bodies && bodies.visible),
      pressed: document.querySelector('button[data-v3dshow="bodies"]').getAttribute('aria-pressed')});
  })()`);
  console.log('after toggle off:', off);
  await eval_("document.querySelector('button[data-v3dshow=\"bodies\"]').click()");
  for (let i = 0; i < 10; i++) await sleep(100);
  const on = await eval_(`(() => {
    const shown = window.views3d.shown;
    return JSON.stringify({bodiesVisible: !!(shown.getObjectByName('bodies') || {}).visible,
      pressed: document.querySelector('button[data-v3dshow="bodies"]').getAttribute('aria-pressed')});
  })()`);
  console.log('after toggle on:', on);
  console.log('ERRORS:', errors.join(' | ') || 'none');
} finally { chrome.kill('SIGKILL'); }
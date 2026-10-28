// Screenshot the live 3D viewer at a chosen camera preset and lighting.
// Mirrors shot_face.mjs's throwaway-profile rules.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const [url, view = 'iso-top', light = 'studio', outFile = 'shot-v3dlive.png'] = process.argv.slice(2);
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const folder = path.resolve('.tools/review-shot');
fs.mkdirSync(folder, {recursive: true});
const profile = fs.mkdtempSync(path.join(folder, 'profile-'));
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run',
  '--window-size=1600,1100', '--remote-debugging-port=0', `--user-data-dir=${profile}`]);
const sleep = ms => new Promise(r => setTimeout(r, ms));
try {
  const active = path.join(profile, 'DevToolsActivePort');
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
  for (let i = 0; i < 400; i++) { if (await eval_("!!document.querySelector('#views3d-canvas canvas')")) break; await sleep(150); }
  if (!(await eval_("!!document.querySelector('#views3d-canvas canvas')"))) throw new Error('viewer canvas never mounted');
  await sleep(500);  // first frames after camera placement
  await eval_(`document.querySelector('button[data-v3dlive="${view}"]').click()`);
  await eval_(`document.querySelector('button[data-v3dlight="${light}"]').click()`);
  await eval_("document.getElementById('views3d-live').scrollIntoView()");
  await sleep(400);
  const canvasProbe = await eval_(`(() => { const c = document.querySelector('#views3d-canvas canvas'); const g = c.getContext('webgl2') || c.getContext('webgl'); const px = new Uint8Array(4 * 16); g.readPixels(Math.floor(c.width/2)-2, Math.floor(c.height/2)-2, 4, 4, g.RGBA, g.UNSIGNED_BYTE, px); let lum = 0; for (let i = 0; i < 16; i++) lum += (px[i*4]*0.3 + px[i*4+1]*0.59 + px[i*4+2]*0.11); return lum / 16 / 255; })()`);
  const shot = await send('Page.captureScreenshot', {format: 'png'});
  fs.writeFileSync(outFile, Buffer.from(shot.data, 'base64'));
  console.log('OK', JSON.stringify({view, light, centreLuma: canvasProbe}), outFile, errors.length ? 'ERRORS:' + errors.join(' | ') : '');
} finally { chrome.kill('SIGKILL'); }

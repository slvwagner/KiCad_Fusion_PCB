// Full-scene silk attribution: hide ONE silk layer (by world side) at a time
// and screenshot the full scene from the 'top' preset. Whichever screenshot
// loses legends on the top face says whose ink renders there.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const [url = 'http://127.0.0.1:8770/', camX, camY, camZ, targetX, targetY, targetZ] = process.argv.slice(2);
if ([camX, camY, camZ, targetX, targetY, targetZ].some(v => v === undefined || v.trim() === '' || !Number.isFinite(+v))) { process.stderr.write('usage: probe_silk_attribution.mjs <url> <camera x> <camera y> <camera z> <target x> <target y> <target z> (metres)\n'); process.exit(2); }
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
  await eval_("document.getElementById('views3d-live')?.scrollIntoView()");

  for (const hide of ['none', 'top', 'bottom']) {
    await eval_(`(() => {
      const {scene, camera, controls} = window.views3d;
      scene.traverse(o => {
        if (!o.isMesh || !o.material) return;
        o.geometry.computeBoundingBox();
        const bb = o.geometry.boundingBox;
        const m = o.material;
        const isSilk = m.transparent && m.opacity < 0.95 && m.color.r > 0.9
          && m.color.g > 0.9 && m.color.b > 0.9 && bb.max.y - bb.min.y <= 0.0002;
        const silkSide = bb.min.y > 0 ? 'top' : 'bottom';
        o.visible = !(isSilk && (silkSide === ${JSON.stringify(hide)}));
      });
      camera.position.set(${+camX}, ${+camY}, ${+camZ});   // over the part to inspect
      controls.target.set(${+targetX}, ${+targetY}, ${+targetZ});
      controls.update();
      return true;
    })()`);
    for (let i = 0; i < 25; i++) await sleep(100);
    const s = await send('Page.captureScreenshot', {format: 'png'});
    fs.writeFileSync(`.tools/review-shot/full-hide-silk-${hide}.png`, Buffer.from(s.data, 'base64'));
  }
  console.log('OK: full-hide-silk-{none,top,bottom}.png, camera fixed at the given position');
  console.log('ERRORS:', errors.join(' | ') || 'none');
} finally { chrome.kill('SIGKILL'); }

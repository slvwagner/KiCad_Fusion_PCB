// Isolate the silkscreen layer in the live viewer and screenshot it alone.
// Mirrors probe_v3dlive.mjs's throwaway-profile rules.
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
  for (let i = 0; i < 400; i++) { if (await eval_("!!(window.views3d && window.views3d.scene)")) break; await sleep(150); }
  if (!(await eval_("!!(window.views3d && window.views3d.scene)"))) throw new Error('scene never exposed');

  const report = await eval_(`(() => {
    const scene = window.views3d.scene;
    const silk = [];      // white translucent sheet materials
    const others = [];
    scene.traverse(o => {
      if (!o.isMesh || !o.material || !o.geometry.boundingBox) {
        if (o.isMesh && o.material && !o.geometry.boundingBox) o.geometry.computeBoundingBox();
        if (!o.isMesh || !o.material) return;
      }
      o.geometry.computeBoundingBox();
      const bb = o.geometry.boundingBox;
      const m = o.material;
      const rec = {color: [m.color.r, m.color.g, m.color.b].map(v => +v.toFixed(2)),
                   transparent: m.transparent, opacity: m.opacity,
                   yLo: +bb.min.y.toFixed(5), yHi: +bb.max.y.toFixed(5),
                   xSpan: +((bb.max.x - bb.min.x) * 1000).toFixed(1),
                   zSpan: +((bb.max.z - bb.min.z) * 1000).toFixed(1),
                   tris: Math.round(o.geometry.attributes.position.count / 3)};
      (m.transparent && m.color.r > 0.9 && m.color.g > 0.9 && m.color.b > 0.9
        ? silk : others).push(rec);
    });
    return JSON.stringify({silkSheets: silk.slice(0, 8), others: others.length});
  })()`);
  console.log('silk candidates:', report);
  const hid = await eval_(`(() => {
    const scene = window.views3d.scene;
    let kept = 0, hidden = 0;
    scene.traverse(o => {
      if (!o.isMesh || !o.material) return;
      o.geometry.computeBoundingBox();
      const bb = o.geometry.boundingBox;
      const m = o.material;
      const isSilk = m.transparent && m.color.r > 0.9 && m.color.g > 0.9 && m.color.b > 0.9;
      o.userData._kept = isSilk;
      if (isSilk) { kept++; } else { o.visible = false; hidden++; }
    });
    // re-anchor camera tight on the board
    const {camera} = window.views3d;
    camera.position.set(0.058, 0.06, -0.066);
    camera.lookAt(0.058, 0.0015, -0.066);
    camera.updateProjectionMatrix();
    return JSON.stringify({kept, hidden});
  })()`);
  console.log('isolation:', hid);
  await eval_("document.getElementById('views3d-live')?.scrollIntoView()");
  for (let i = 0; i < 30; i++) await sleep(100);   // let ~30 frames render
  const shot = await send('Page.captureScreenshot', {format: 'png'});
  fs.writeFileSync('.tools/review-shot/silk-isolated.png', Buffer.from(shot.data, 'base64'));
  console.log('OK silk isolated', errors.length ? 'ERRORS:' + errors.join(' | ') : '');
} finally { chrome.kill('SIGKILL'); }
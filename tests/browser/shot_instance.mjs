// Point the live camera straight down at a named instance and sample pixels.
// Pre-merge-era tool: the split-aware merge replaces instance node names with
// material buckets, so this only aims reliably on a page whose merge failed
// (probe_u3mat.mjs is the same trade). Kept for unmerged-scene forensics.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const [url = 'http://127.0.0.1:8770/', refName, hideSilk = ''] = process.argv.slice(2);
if (!refName) { process.stderr.write('usage: shot_instance.mjs <url> <reference>\n'); process.exit(2); }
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
  for (let i = 0; i < 400; i++) { if (await eval_("!!(window.views3d && window.views3d.shown)")) break; await sleep(150); }
  await eval_("document.getElementById('views3d-live')?.scrollIntoView()");

  const info = await eval_(`(() => {
    const {scene, shown, camera, controls} = window.views3d;
    let node = null;
    shown.traverse(o => { if (o.name === ${JSON.stringify(refName)}) node = o; });
    if (!node) return JSON.stringify({err: 'node not found'});
    const box = new THREE.Box3().setFromObject(node);
    if (${JSON.stringify(hideSilk === 'hide-node')}) node.visible = false;
    const c = box.getCenter(new THREE.Vector3());
    if (${JSON.stringify(hideSilk)}) {
      let nk = 0;
      scene.traverse(o => {
        if (!o.isMesh || !o.material) return;
        o.geometry.computeBoundingBox?.();
        const bb = o.geometry.boundingBox;
        if (bb && o.material.transparent && o.material.color.r > 0.9
            && o.material.color.g > 0.9 && o.material.color.b > 0.9
            && bb.max.y - bb.min.y <= 0.0002) { o.visible = false; nk++; }
      });
      var silkHidden = nk;
    }
    camera.position.set(c.x, c.y + 0.05, c.z);        // 50 mm overhead
    controls.target.set(c.x, c.y, c.z);
    controls.update();
    return JSON.stringify({name: node.name, centre: [c.x, c.y, c.z].map(v => +v.toFixed(4)),
                           size: box.getSize(new THREE.Vector3()).toArray().map(v => +v.toFixed(4)),
                           silkHidden: (typeof silkHidden === 'number' ? silkHidden : 0)});
  })()`);
  console.log(refName, info);
  for (let i = 0; i < 40; i++) await sleep(100);
  const px = await eval_(`(() => {
    const c = document.querySelector('#views3d-canvas canvas');
    const g = c.getContext('webgl2') || c.getContext('webgl');
    const s = Math.min(window.devicePixelRatio || 1, 2);
    const cx = Math.floor(c.width / 2 / 1) , cy = Math.floor(c.height / 2);
    const px = new Uint8Array(4);
    const out = [];
    for (const [dx, dy] of [[0,0],[30,0],[-30,0],[0,30],[0,-30]]) {
      g.readPixels(cx + dx*s/2|0, cy + dy*s/2|0, 1, 1, g.RGBA, g.UNSIGNED_BYTE, px);
      out.push([px[0], px[1], px[2]]);
    }
    return JSON.stringify(out);
  })()`);
  console.log('centre pixels (centre,+x,-x,+y,-y):', px);
  const shot = await send('Page.captureScreenshot', {format: 'png'});
  fs.writeFileSync('.tools/review-shot/inst-' + refName + '-' + hideSilk + '.png',
                   Buffer.from(shot.data, 'base64'));
  console.log('OK', errors.length ? 'ERRORS:' + errors.join(' | ') : '');
} finally { chrome.kill('SIGKILL'); }
// Which mesh occupies the square at the named part's centre, and what does its
// material carry after the display passes? In-page instrument.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const [url = 'http://127.0.0.1:8770/', refName] = process.argv.slice(2);
if (!refName) { process.stderr.write('usage: probe_u3mat.mjs <url> <reference>\n'); process.exit(2); }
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

  const out = await eval_(`(() => {
    const {scene} = window.views3d;
    const found = [];
    scene.updateMatrixWorld(true);
    scene.traverse(o => {
      if (!o.isMesh || !o.material) return;
      let p = o, ok = false;
      const want = ${JSON.stringify(refName)};
      for (let d = 0; d < 4 && p; d++, p = p.parent) {
        if (p.name && p.name.replace(/^=>*[\[\]]*/g, '').split(':').pop() === want) { ok = true; break; }
        if (p.name && p.name === want) { ok = true; break; }
      }
      if (!ok) return;
      if (!o.geometry.boundingBox) o.geometry.computeBoundingBox();
      const bb = o.geometry.boundingBox;
      const m = o.material;
      found.push({name: o.name + ' < ' + (o.parent?.name || '?'),
                  cols: [m.color.r, m.color.g, m.color.b].map(v => +v.toFixed(3)),
                  transparent: m.transparent, opacity: m.opacity,
                  metal: m.metalness, rough: m.roughness,
                  order: o.renderOrder,
                  tris: Math.round((o.geometry.index ? o.geometry.index.count : o.geometry.attributes.position.count) / 3),
                  yLo: +bb.min.y.toFixed(4), yHi: +bb.max.y.toFixed(4),
                  xSpan: +((bb.max.x - bb.min.x) * 1000).toFixed(1),
                  zSpan: +((bb.max.z - bb.min.z) * 1000).toFixed(1)});
    });
    return JSON.stringify(found.slice(0, 40), null, 1);
  })()`);
  console.log(out);
  console.log('ERRORS:', errors.join(' | ') || 'none');
} finally { chrome.kill('SIGKILL'); }
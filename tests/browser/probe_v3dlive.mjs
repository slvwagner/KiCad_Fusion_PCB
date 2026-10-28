// List the live viewer's merged meshes: material colour, transparency, size.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const [url, hideIdx] = process.argv.slice(2);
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
  if (hideIdx !== undefined) {
    await eval_(`window.views3d.scene.children[${hideIdx}].visible = false`);
    await sleep(300);
  }
  const list = await eval_(`(() => {
    const out = [];
    window.views3d.scene.children.forEach((g, gi) => {
      if (!g.traverse) return;
      g.traverse(o => {
        if (!o.isMesh || !o.material) return;
        const m = o.material;
        if (!o.geometry.boundingBox) o.geometry.computeBoundingBox();
        const bb = o.geometry.boundingBox;
        out.push({group: gi, color: [m.color.r, m.color.g, m.color.b].map(v => v.toFixed(3)),
                  transparent: m.transparent, opacity: m.opacity, metal: m.metalness,
                  mm2: Math.round((bb.max.x - bb.min.x) * (bb.max.z - bb.min.z) * 1e6),  // metres->mm
                  tris: Math.round((o.geometry.attributes.position || {count: 0}).count / 3)});
      });
    });
    return JSON.stringify(out.filter(r => r.mm2 > 3000).slice(0, 30));
  })()`);
  console.log(list);
  const shot = await send('Page.captureScreenshot', {format: 'png'});
  fs.writeFileSync('.tools/review-shot/v3d-probe' + (hideIdx || '') + '.png', Buffer.from(shot.data, 'base64'));
  console.log('OK', hideIdx === undefined ? '(nothing hidden)' : ('hid group ' + hideIdx));
} finally { chrome.kill('SIGKILL'); }

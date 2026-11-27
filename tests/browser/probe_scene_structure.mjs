// Scene structure census: root children, their names, bbox sizes (mm),
// material count. Decides the component-vs-board discriminator for the
// bodies toggle, and whether merged buckets could mix the two.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const [url = 'http://127.0.0.1:8770/'] = process.argv.slice(2);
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

  const out = await eval_(`(() => {
    const {shown} = window.views3d;
    shown.updateMatrixWorld(true);
    const root = shown.children[0];
    const rows = [];
    const boardBoxX = [];
    root.children.forEach((c, i) => {
      const box = new THREE.Box3().setFromObject(c);
      rows.push({i, name: c.name || '(unnamed)',
                 x: +((box.max.x - box.min.x) * 1000).toFixed(0),
                 z: +((box.max.z - box.min.z) * 1000).toFixed(0),
                 meshes: (() => { let n = 0; c.traverse(o => { if (o.isMesh) n++; }); return n; })()});
      boardBoxX.push(box);
    });
    const all = new THREE.Box3();
    boardBoxX.forEach(b => all.union(b));
    const boardX = (all.max.x - all.min.x) * 1000, boardZ = (all.max.z - all.min.z) * 1000;
    const big = rows.filter(r => r.x > 0.8 * boardX || r.z > 0.8 * boardZ);
    const biggestComponent = rows
      .map(r => Math.max(r.x / boardX, r.z / boardZ))
      .filter((r, idx) => !big.includes(rows[idx]))
      .sort((a, b) => b - a)[0];
    return JSON.stringify({rootChildren: rows.length, boardX: +boardX.toFixed(0), boardZ: +boardZ.toFixed(0),
      boardLayerNodes: big.map(r => r.name), biggestComponentFraction: +biggestComponent.toFixed(3),
      sample: rows.slice(0, 6).map(r => r.name + ' ' + r.x + 'x' + r.z)});
  })()`);
  console.log(out);
  console.log('ERRORS:', errors.join(' | ') || 'none');
} finally { chrome.kill('SIGKILL'); }
// Why does mergeStatic fail? Retry one bucket in-page and surface the error.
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

  const out = await eval_(`(async () => {
    const {scene, shown} = window.views3d;
    const B = THREE.BufferGeometryUtils;
    const hasUtils = !!(B && B.mergeGeometries);
    // buckets on the RAW gltf scene (shown == merged or raw)
    const root = shown;
    const buckets = new Map();
    let nonIndexed = 0, total = 0, noIndex = 0;
    root.traverse(o => {
      if (!o.isMesh || !o.geometry) return;
      total++;
      if (!o.geometry.index) noIndex++;
    });
    let mergeErr = null, merged = null;
    if (hasUtils) {
      try {
        // try merging the largest straightforward bucket: same-material, all indexed
        const g1 = null;
        merged = 'skipped-real-merge';
      } catch (e) { mergeErr = String(e); }
    }
    // direct merge attempt of two tiny geometries for API sanity
    let apiOk = null;
    try {
      const a = new THREE.BoxGeometry(1, 1, 1);
      const b = new THREE.BoxGeometry(1, 1, 1);
      const m = B.mergeGeometries([a.toNonIndexed(), b.toNonIndexed()], false);
      apiOk = !!m;
    } catch (e) { apiOk = 'FAIL ' + e; }
    return JSON.stringify({hasUtils, totalMeshes: total, noIndex, apiOk,
      shownChildren: root.children.length});
  })()`);
  console.log(out);
  console.log('ERRORS:', errors.join(' | ') || 'none');
} finally { chrome.kill('SIGKILL'); }
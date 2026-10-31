// Pivot proof: rotating about the instance node origin (what the rebuild
// does) must leave the node's world origin fixed -- unlike a bbox-center
// pivot, which would keep the visual center fixed instead.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const url = process.argv[2] || 'http://127.0.0.1:8793/';
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const folder = path.resolve('.tools/release-review-browser');
const profile = fs.mkdtempSync(path.join(folder, 'probe-'));
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run',
  '--window-size=1600,1100',
  '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], {stdio: 'ignore'});
const sleep = ms => new Promise(r => setTimeout(r, ms));
try {
  const active = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 100 && !fs.existsSync(active); i++) await sleep(50);
  const port = fs.readFileSync(active, 'utf8').split('\n')[0];
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((res, rej) => { socket.onopen = res; socket.onerror = rej; });
  let seq = 0; const pending = new Map();
  const send = (m, p = {}) => new Promise(res => {
    const id = ++seq; pending.set(id, res);
    socket.send(JSON.stringify({id, method: m, params: p}));
  });
  socket.onmessage = e => { const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result); pending.delete(m.id); } };
  const eval_ = async exp => (await send('Runtime.evaluate', {expression: exp, returnByValue: true})).result.value;
  await send('Runtime.enable'); await send('Page.enable');
  await send('Page.navigate', {url});
  let shown = false;
  for (let i = 0; i < 300 && !shown; i++) {
    shown = await eval_("!!(window.views3d && window.views3d.shown)");
    if (!shown) await sleep(300);
  }
  // Find an instance whose model origin lies OFF the body's horizontal
  // center -- only those can discriminate an origin pivot from a bbox pivot.
  console.log(await eval_(`(() => {
    let best = null;
    window.views3d.kin.forEach((list, fam) => {
      list.forEach((g0) => {
        const p = new THREE.Vector3().setFromMatrixPosition(g0.userData.base);
        const c = new THREE.Box3().setFromObject(g0).getCenter(new THREE.Vector3());
        const d = Math.hypot(p.x - c.x, p.z - c.z);
        if (!best || d > best.d) best = {fam, ref: g0.name, d: +d.toFixed(4), g0};
      });
    });
    const g0 = best.g0;
    const pos = () => {
      const m = g0.matrixWorld.elements;
      return [+m[12].toFixed(4), +m[13].toFixed(4), +m[14].toFixed(4)];
    };
    const cen = () => {
      const c = new THREE.Box3().setFromObject(g0).getCenter(new THREE.Vector3());
      return [+c.x.toFixed(4), +c.y.toFixed(4), +c.z.toFixed(4)];
    };
    window.views3d.setSelection(g0);
    const before = {origin: pos(), center: cen()};
    window.views3d.rotateSelected();   // +90
    const after90 = {origin: pos(), center: cen()};
    window.views3d.rotateSelected();   // +180 total
    const after180 = {origin: pos(), center: cen()};
    const eq = (a, b) => a.every((v, i) => Math.abs(v - b[i]) < 1e-9);
    return JSON.stringify({fam: best.fam, ref: best.ref, originOffCenterBy: best.d,
      before, after90, after180,
      originFixedAt90: eq(before.origin, after90.origin),
      originFixedAt180: eq(before.origin, after180.origin),
      centerMovedAt180: !eq(before.center, after180.center)});
  })()`));
} finally { chrome.kill('SIGKILL'); }
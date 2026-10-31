// Full calibration verdict: every instance (top AND bottom) must have a
// pivot now, and the solved board->GLB map must hold for all of them.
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
  let seq = 0; const pending = new Map(); const errors = [];
  const send = (m, p = {}) => new Promise(res => {
    const id = ++seq; pending.set(id, res);
    socket.send(JSON.stringify({id, method: m, params: p}));
  });
  socket.onmessage = e => { const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result); pending.delete(m.id); }
    else if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails.text); };
  const eval_ = async exp => (await send('Runtime.evaluate', {expression: exp, returnByValue: true})).result.value;
  await send('Runtime.enable'); await send('Page.enable');
  await send('Page.navigate', {url});
  let shown = false;
  for (let i = 0; i < 300 && !shown; i++) {
    shown = await eval_("!!(window.views3d && window.views3d.shown)");
    if (!shown) await sleep(300);
  }
  console.log(await eval_(`(() => {
    try {
      const doc = JSON.parse(document.getElementById('views3d-families-data').textContent);
      const cal = window.views3d.pivotCal;
      const bodies = window.views3d.shown.getObjectByName('bodies');
      let noFam = [];
      bodies.children.forEach(g => { if (!g.userData.family) noFam.push(g.name); });
      let withPivot = 0, inKin = 0;
      window.views3d.kin.forEach(l => { inKin += l.length; l.forEach(g => { if (g.userData.pivotWorld) withPivot++; }); });
      const rows = [];
      window.views3d.kin.forEach(list => list.forEach(g0 => {
        const o = doc.board_origins[g0.name];
        if (!o) return;
        const q = new THREE.Vector3().setFromMatrixPosition(g0.userData.base);
        rows.push({ref: g0.name,
                   res: +(Math.hypot(q.x * 1000 - o[0], q.z * 1000 - o[1])).toFixed(3),
                   node: [+(q.x * 1000).toFixed(3), +(q.z * 1000).toFixed(3)], origin: o});
      }));
      rows.sort((a, b) => b.res - a.res);
      return JSON.stringify({cal: {n: cal.n, maxResidualMm: cal.maxResidualMm, ok: cal.ok},
        bodiesChildren: bodies.children.length, inKin, withPivot,
        noFam: noFam.slice(0, 10),
        bad: rows.filter(r => Math.abs(r.res - cal.maxResidualMm) < 0.01 ? true : r.res > 1).slice(0, 8).map(r => r),
        worst: rows.slice(0, 4)});
    } catch (e) { return 'threw: ' + e.message; }
  })()`));
} finally { chrome.kill('SIGKILL'); }
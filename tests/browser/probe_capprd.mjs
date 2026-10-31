// Measure the exporter's model-local axis mapping, from an instance whose
// model-space geometry is known: CAPPRD508W65D800H1100B, origin on lead 1,
// can centered 2.5 mm away in fp +x (KiCad model frame). The instance's
// local bbox center is (approximately) the can center -- which GLB-local
// axis carries the +2.5 mm, and where does the height go?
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
      const rows = [];
      const seen = new Set();
      window.views3d.kin.forEach(list => list.forEach(g0 => {
        const ref = g0.name, o = doc.board_origins[ref];
        if (!o || seen.has(ref)) return; seen.add(ref);
        const q = new THREE.Vector3().setFromMatrixPosition(g0.userData.base);
        rows.push({ref, res: Math.hypot(q.x * 1000 - o[0], q.z * 1000 - o[1]),
                   node: [+(q.x * 1000).toFixed(2), +(q.z * 1000).toFixed(2)], origin: o});
      }));
      rows.sort((a, b) => b.res - a.res);
      return JSON.stringify({n: rows.length, res_under: rows.filter(r => r.res < 0.5).length,
        worst: rows.slice(0, 6), cal: window.views3d.pivotCal});
    } catch (e) { return 'threw: ' + e.message; }
  })()`));
} finally { chrome.kill('SIGKILL'); }
// What does the viewer actually do to one placed part across R presses?
//   node probe_c84.mjs <url> <reference> <footprint family>
// A centered pivot on a symmetric part must reproduce the same bbox at 180;
// a shifted pivot walks the body across the board.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const url = process.argv[2] || 'http://127.0.0.1:8770/';
const REF = process.argv[3], FAMILY = process.argv[4];
if (!REF || !FAMILY) { process.stderr.write('usage: probe_c84.mjs <url> <reference> <footprint family>\n'); process.exit(2); }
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
  await send('Input.dispatchKeyEvent', {type: 'rawKeyDown', key: 'Escape', windowsVirtualKeyCode: 27});
  await send('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Escape', windowsVirtualKeyCode: 27});
  console.log(await eval_(`(() => {
    try {
      const fam = window.views3d.familyOf(${JSON.stringify(REF)});
      if (!fam) return 'no family for ' + ${JSON.stringify(REF)};
      const g0 = window.views3d.kin.get(fam)[0];
      if (!g0) return 'no group';
      const snap = () => {
        const box = new THREE.Box3().setFromObject(g0);
        const c = box.getCenter(new THREE.Vector3());
        return {ctr: [+c.x.toFixed(5), +c.y.toFixed(5), +c.z.toFixed(5)],
                ext: [+((box.max.x - box.min.x) * 1000).toFixed(1),
                      +((box.max.y - box.min.y) * 1000).toFixed(1),
                      +((box.max.z - box.min.z) * 1000).toFixed(1)],
                step: window.views3d.familySteps.get(fam) || 0};
      };
      const cal = () => JSON.parse(JSON.stringify(window.views3d.pivotCal || {}));
      const cal0 = cal();
      const b = snap();
      window.views3d.setSelection(g0);
      window.views3d.rotateSelected();          // 90
      const a90 = snap();
      window.views3d.rotateSelected();          // 180
      const a180 = snap();
      // The elco family the reviewer touched: 180 must keep the body put now.
      const g52 = window.views3d.kin.get(${JSON.stringify(FAMILY)})[0];
      const snap52 = () => {
        const box = new THREE.Box3().setFromObject(g52);
        const c = box.getCenter(new THREE.Vector3());
        return [+c.x.toFixed(5), +c.z.toFixed(5)];
      };
      window.views3d.setSelection(g52);
      const c52Before = snap52();
      window.views3d.rotateSelected();
      window.views3d.rotateSelected();
      const c52After = snap52();
      return JSON.stringify({fam, b, a90, a180, pivotCal: cal0,
        capprd180: {before: c52Before, after: c52After,
                    stayed: Math.hypot(c52Before[0] - c52After[0], c52Before[1] - c52After[1]) < 0.001}});
    } catch (e) { return 'threw: ' + e.message; }
  })()`));
} finally { chrome.kill('SIGKILL'); }
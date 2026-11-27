// Inspect the live viewer's selection path end to end: kin state, raycast
// math through the real camera, then a real CDP click and what the handler
// registered.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const url = process.argv[2] || 'http://127.0.0.1:8770/';
const REF = process.argv[3];
if (!REF) { process.stderr.write('usage: probe_kin.mjs <url> <reference>\n'); process.exit(2); }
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
  for (let i = 0; i < 200 && !shown; i++) {
    shown = await eval_("!!(window.views3d && window.views3d.shown)");
    if (!shown) await sleep(300);
  }
  console.log('shown:', shown, '| exceptions:', errors.length);
  console.log('kin size:', await eval_('window.views3d.kin.size'));
  console.log('pick:', await eval_(`(() => {
    const {camera, renderer, shown} = window.views3d;
    const g0 = shown.getObjectByName('bodies').children.find(c => c.name === ${JSON.stringify(REF)});
    const p = new THREE.Box3().setFromObject(g0).getCenter(new THREE.Vector3()).project(camera);
    const r = renderer.domElement.getBoundingClientRect();
    const ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2(p.x, p.y), camera);
    const inst = [];
    shown.traverse(o => { if (o.isMesh && o.parent.userData && o.parent.userData.family) inst.push(o); });
    const hits = ray.intersectObjects(inst, false);
    return JSON.stringify({ref: g0.name, proj: [p.x.toFixed(3), p.y.toFixed(3)],
      rayHitsInst: hits.slice(0, 2).map(h => [h.object.parent.name, +h.distance.toFixed(3)]),
      px: [Math.round((p.x + 1) / 2 * r.width + r.left),
           Math.round((1 - (p.y + 1) / 2) * r.height + r.top)]});
  })()`));
  const px = JSON.parse(await eval_(`(() => {
    const {camera, renderer, shown} = window.views3d;
    const g0 = shown.getObjectByName('bodies').children.find(c => c.name === ${JSON.stringify(REF)});
    const p = new THREE.Box3().setFromObject(g0).getCenter(new THREE.Vector3()).project(camera);
    const r = renderer.domElement.getBoundingClientRect();
    return JSON.stringify([Math.round((p.x + 1) / 2 * r.width + r.left),
                           Math.round((1 - (p.y + 1) / 2) * r.height + r.top)]);
  })()`));
  console.log('CDP click at', px);
  await send('Input.dispatchMouseEvent', {type: 'mousePressed', x: px[0], y: px[1], button: 'left', clickCount: 1});
  await send('Input.dispatchMouseEvent', {type: 'mouseReleased', x: px[0], y: px[1], button: 'left', clickCount: 1});
  await sleep(250);
  console.log('selectedRef after CDP click:', await eval_('window.views3d.selectedRef()'));
  console.log('last status:', await eval_(`(() => {
    const ps = document.querySelectorAll('#views3d-canvas p.muted');
    return ps.length ? ps[ps.length - 1].textContent.slice(0, 120) : 'none'; })()`));
  console.log('page errors:', errors.join(' | ') || 'none');
} finally { chrome.kill('SIGKILL'); }
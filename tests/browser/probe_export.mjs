// End-to-end read-back demo: make the user's elco adjustments through the
// viewer's own code path, then fetch the exact JSON blob the download link
// exposes (URL.createObjectURL on editLink) -- byte-identical to what a
// reviewer gets by clicking "Download board3d-rotations.json".
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const url = process.argv[2] || 'http://127.0.0.1:8770/';
const outFile = process.argv[3], family = process.argv[4];
if (!outFile || !family) { process.stderr.write('usage: probe_export.mjs <url> <output.json> <footprint family to turn 180>\n'); process.exit(2); }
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
  const eval_ = async exp => (await send('Runtime.evaluate',
    {expression: exp, returnByValue: true, awaitPromise: true})).result.value;
  await send('Runtime.enable'); await send('Page.enable');
  await send('Page.navigate', {url});
  let shown = false;
  for (let i = 0; i < 300 && !shown; i++) {
    shown = await eval_("!!(window.views3d && window.views3d.shown)");
    if (!shown) await sleep(300);
  }
  // An adjustment like a reviewer's: the named family turned 180 (+2 R presses).
  const payload = await eval_(`(async () => {
    try {
      const fam = ${JSON.stringify(family)};
      const g0 = window.views3d.kin.get(fam)[0];
      window.views3d.setSelection(g0);
      window.views3d.rotateSelected();
      window.views3d.rotateSelected();
      const link = document.querySelector('#views3d-canvas a[download="board3d-rotations.json"]');
      if (!link || !link.getAttribute('href')) return 'no download link after rotating';
      return await fetch(link.getAttribute('href')).then(r => r.text());
    } catch (e) { return 'threw: ' + e.message; }
  })()`);
  if (payload.startsWith('{') === false) { console.log('FAILED:', payload); process.exitCode = 1; }
  else {
    fs.writeFileSync(outFile, payload, 'utf8');
    console.log('read-back JSON written to', outFile);
    console.log(payload.slice(0, 400));
  }
  console.log('page errors:', errors.length);
} finally { chrome.kill('SIGKILL'); }
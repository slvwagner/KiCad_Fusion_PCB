// 2D upgrade verification: DATA's verification record + what the served page
// really paints (silk elements, mask apertures, drills), then a screenshot
// for a visual read of silkscreen text orientation.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const url = process.argv[2] || 'http://127.0.0.1:8793/';
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const folder = path.resolve('.tools/review-shot');
fs.mkdirSync(folder, {recursive: true});
const profile = fs.mkdtempSync(path.join(folder, 'profile-'));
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
  for (let i = 0; i < 300; i++) {
    const r = await eval_("!!(window.DATA && document.querySelector('#board svg'))");
    if (r) break;
    await sleep(300);
  }
  console.log(await eval_(`(() => {
    const v = DATA.verification || {};
    const count = (html, sel) => {
      const d = document.createElement('div'); d.innerHTML = html;
      return d.querySelectorAll(sel).length;
    };
    const dom = {
      maskRect: document.querySelectorAll('#projection [data-face=top] [data-layer=mask] rect').length,
      maskCircle: document.querySelectorAll('#projection [data-face=top] [data-layer=mask] circle').length,
      maskDisplay: (document.querySelector('#projection [data-face=top] [data-layer=mask]') || {}).style,
      bodyPoly: document.querySelectorAll('#projection [data-face=top] [data-layer=bodies] polygon').length,
      bodyRect: document.querySelectorAll('#projection [data-face=top] [data-layer=bodies] rect').length,
    };
    dom.maskDisplay = dom.maskDisplay ? dom.maskDisplay.display + '/' + dom.maskDisplay.opacity : 'no group';
    const withBody = DATA.components.filter(c => c.body && c.body.length && c.side === 'top').length;
    const tops = DATA.components.filter(c => c.side === 'top').length;
    return JSON.stringify({counts: v.counts, dom, tops, withBody,
      silk_text_top: count(DATA.faces.top, '.silk text'),
      substrate_is_path: DATA.substrate.startsWith('<path'),
      sample: DATA.faces.top.slice(DATA.faces.top.indexOf('data-layer="mask"'),
        DATA.faces.top.indexOf('data-layer="mask"') + 300)});
  })()`));
  await eval_("document.querySelector('#board').scrollIntoView({block:'center'})");
  await sleep(1000);
  const shot = await send('Page.captureScreenshot', {format: 'png'});
  fs.writeFileSync(path.join(folder, 'board2d-upgrade.png'), Buffer.from(shot.data, 'base64'));
  console.log('screenshot:', path.join(folder, 'board2d-upgrade.png'));
  console.log('page errors:', errors.length);
} finally { chrome.kill('SIGKILL'); }
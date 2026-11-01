// Instrumented probe of a served review page: top/release/3D screenshots plus
// the state the release platform must render, and Runtime.exceptionThrown must
// be empty. The acceptance instrument behind "adoption fails one crash deep"
// (design-review-page skill, docs/findings.md). Run with node <this> URL outDir.
import fs from 'node:fs';
import path from "node:path";
import os from "node:os";
import {spawn} from 'node:child_process';
const url = process.argv[2];
const outDir = process.argv[3] || os.tmpdir();
fs.mkdirSync(outDir, {recursive:true});
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'prof-'));
const chrome = spawn(CHROME, ['--headless=new','--disable-gpu','--no-first-run','--window-size=1600,1100','--force-device-scale-factor=2','--remote-debugging-port=0',`--user-data-dir=${profile}`,'about:blank'],{stdio:'ignore'});
const sleep = ms => new Promise(r => setTimeout(r, ms));
try {
  let port; const active = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 300 && !port; i++) { try { port = fs.readFileSync(active,'utf8').split('\n')[0]; } catch { await sleep(200); } }
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((res, rej) => { socket.onopen = res; socket.onerror = rej; });
  let seq = 0; const q = new Map(); const errors = [];
  const send = (m, p = {}) => new Promise(r => { const id = ++seq; q.set(id, r); socket.send(JSON.stringify({id, method: m, params: p})); });
  socket.onmessage = e => { const m = JSON.parse(e.data); if (m.id && q.has(m.id)) { q.get(m.id)(m.result); q.delete(m.id); }
    else if (m.method === 'Runtime.exceptionThrown') errors.push(m.params?.exceptionDetails?.exception?.description || JSON.stringify(m.params).slice(0,300)); };
  const ev = async x => (await send('Runtime.evaluate', {expression: x, returnByValue: true})).result.value;
  await send('Runtime.enable'); await send('Page.enable');
  await send('Page.navigate', {url});
  for (let i = 0; i < 300; i++) { if (await ev("!!(window.DATA && document.querySelector('#prep-component-review'))")) break; await sleep(300); }
  await sleep(2500);
  const report = await ev(`JSON.stringify({
    header: !!document.getElementById('review-header'),
    headerBodyClass: document.body.className,
    mainHidden: document.querySelector('main#board-view')?.hidden,
    sidebarRows: document.querySelectorAll('#preparation-data').length ? JSON.parse(document.getElementById('preparation-data').textContent).summary : null,
    releaseSection: !!document.getElementById('release-overview'),
    workflow: !!document.getElementById('workflow'),
    componentsTable: document.querySelectorAll('#prep-components tr').length,
    checks: document.querySelectorAll('#prep-gates li, #prep-gates .check-row').length,
    theme: document.documentElement.dataset.theme,
    fusionFiles: document.querySelectorAll('#fusion-files a').length,
    downloadRows: document.querySelectorAll('.review-download').length,
    status3d: document.getElementById('v3d-status')?.textContent
  })`);
  console.log('STATE:', report);
  const shot = async (sel, name) => {
    await ev(`const e=document.querySelector(${JSON.stringify(sel)||'null'}); if(e) e.scrollIntoView({block:'start'}); window.scrollTo(0,0)`);
    await sleep(600);
    const s = await send('Page.captureScreenshot', {format: 'png'});
    fs.writeFileSync(path.resolve(outDir, name), Buffer.from(s.data, 'base64'));
    console.log('shot:', name);
  };
  await shot(null, 'top.png');
  await ev("document.querySelector('#release-checklist')?.scrollIntoView()");
  await sleep(800);
  await shot(null, 'release.png');
  await ev("document.querySelector('#prep-component-review')?.scrollIntoView()");
  await sleep(800);
  const s2 = await send('Page.captureScreenshot', {format: 'png'});
  fs.writeFileSync(path.resolve(outDir, 'components.png'), Buffer.from(s2.data, 'base64'));
  // 3D mode: click the 3D button, capture pane
  const has3d = await ev(`(function(){const b=document.querySelector('#board-view-mode button[data-viewmode="3d"]'); if(b){b.click(); return true;} return false;})()`);
  console.log('clicked 3D:', has3d);
  await sleep(5000);
  const st3 = await ev(`document.getElementById('v3d-status')?.textContent`);
  await ev("document.querySelector('#display-3d')?.scrollIntoView({block:'center'})");
  await sleep(800);
  const s3 = await send('Page.captureScreenshot', {format: 'png'});
  fs.writeFileSync(path.resolve(outDir, 'mode3d.png'), Buffer.from(s3.data, 'base64'));
  console.log('status3d:', st3);
  console.log('EXCEPTIONS:', errors.length ? errors : 'none');
} finally { chrome.kill('SIGKILL'); process.exit(0); }

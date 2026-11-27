// Inspect state: does #components exist, does choose()+zoom change the view?
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
const url = process.argv[2] || 'http://127.0.0.1:8770/';
const REF = process.argv[3];
if (!REF) { process.stderr.write('usage: probe_2d_state.mjs <url> <reference>\n'); process.exit(2); }
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
fs.mkdirSync(path.resolve('.tools/review-shot'), {recursive: true});
const profile = fs.mkdtempSync(path.resolve('.tools/review-shot/prof-'));
const chrome = spawn(CHROME, ['--headless=new','--disable-gpu','--no-first-run','--window-size=1600,1100','--remote-debugging-port=0',`--user-data-dir=${profile}`,'about:blank'],{stdio:'ignore'});
const sleep = ms => new Promise(r => setTimeout(r, ms));
let socket;
try {
  let port; const active = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 300 && !port; i++) { try { port = fs.readFileSync(active,'utf8').split('\n')[0]; } catch { await sleep(200); } }
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((res, rej) => { socket.onopen = res; socket.onerror = rej; });
  let seq = 0; const q = new Map();
  const send = (m, p = {}) => new Promise(r => { const id = ++seq; q.set(id, r); socket.send(JSON.stringify({id, method: m, params: p})); });
  socket.onmessage = e => { const m = JSON.parse(e.data); if (m.id && q.has(m.id)) { q.get(m.id)(m.result); q.delete(m.id); } };
  const ev = async x => {
    const response = await send('Runtime.evaluate', {expression: x, returnByValue: true});
    if (response.exceptionDetails) throw new Error(response.exceptionDetails.exception?.description || response.exceptionDetails.text);
    return response.result.value;
  };
  await send('Page.enable'); await send('Page.navigate', {url});
  for (let i = 0; i < 300; i++) { if (await ev("!!(window.DATA && document.querySelector('#board svg'))")) break; await sleep(300); }
  await sleep(1500);
  console.log(JSON.stringify({
    rows: await ev("document.querySelectorAll('#components tr').length"),
    refRow: await ev(`[...document.querySelectorAll('#components tr')].some(r => r.dataset.ref === ${JSON.stringify(REF)})`),
    vb: await ev("document.querySelector('#board').getAttribute('viewBox')"),
    svgChildren: await ev("document.querySelector('#board svg') !== null"),
    boardIsSvg: await ev("document.querySelector('#board').tagName"),
    projTransform: await ev("(document.querySelector('#projection')||{}).getAttribute && (document.querySelector('#projection').getAttribute('transform')||'').slice(0,80)"),
  }));
} catch (error) {
  console.error(error);
  process.exitCode = 2;
} finally { socket?.close(); chrome.kill('SIGKILL'); }

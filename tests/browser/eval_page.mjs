// Evaluate expressions on a served page at a chosen window size and print the values.
//
//   node tests/browser/eval_page.mjs <loopback URL> <width>x<height> <ready expression> <expression> [expression ...]
//   node tests/browser/eval_page.mjs ... --shot=<out.png>
//
// A measuring instrument for layout questions ("how wide is this pane at
// 1600 px", "what lies under this point"): isolated headless profile, waits for
// the ready expression, evaluates each expression in order in the same page
// (so one may change state for the next), prints one JSON line per expression
// and the page exceptions. Asserts nothing and exits 0 unless the page never
// became ready (1) or the arguments are wrong (2). Reads only what the
// expressions read: do not pass one that writes to the task API.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawn} from 'node:child_process';

const args = process.argv.slice(2).filter(arg => !arg.startsWith('--'));
const shot = process.argv.find(arg => arg.startsWith('--shot='))?.slice(7);
const [url, size, ready, ...expressions] = args;
const match = /^(\d+)x(\d+)$/.exec(size || '');
if (!url || !url.startsWith('http://127.0.0.1:') || !match || !ready) {
  console.error('usage: eval_page.mjs <loopback URL> <width>x<height> <ready expression> [expression ...] [--shot=out.png]'); process.exit(2);
}
const width = Number(match[1]), height = Number(match[2]);
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'eval-page-'));
const chrome = spawn(process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  ['--headless=new', '--disable-gpu', '--no-first-run', '--hide-scrollbars', `--window-size=${width},${height}`,
   '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], {windowsHide: true, stdio: 'ignore'});
const sleep = ms => new Promise(r => setTimeout(r, ms));
let code = 0;
try {
  let port; const active = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 300 && !port; i++) { try { port = fs.readFileSync(active, 'utf8').split('\n')[0]; } catch { await sleep(100); } }
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
  let seq = 0; const waiting = new Map(), exceptions = [];
  const send = (method, params = {}) => new Promise(r => { const id = ++seq; waiting.set(id, r); socket.send(JSON.stringify({id, method, params})); });
  socket.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.id && waiting.has(m.id)) { waiting.get(m.id)(m.result ?? m); waiting.delete(m.id); }
    if (m.method === 'Runtime.exceptionThrown') exceptions.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
  };
  const ev = async expression => {
    const reply = await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
    if (reply.exceptionDetails) return {error: reply.exceptionDetails.exception?.description || reply.exceptionDetails.text};
    return reply.result.value;
  };
  await send('Runtime.enable'); await send('Page.enable');
  await send('Emulation.setDeviceMetricsOverride', {width, height, deviceScaleFactor: 1, mobile: false});
  await send('Page.navigate', {url});
  let isReady = false;
  for (let i = 0; i < 200 && !isReady; i++) { isReady = (await ev(ready)) === true; if (!isReady) await sleep(150); }
  if (!isReady) { console.error('page never became ready: ' + ready); code = 1; }
  else {
    await sleep(600);
    for (const expression of expressions) console.log(JSON.stringify(await ev(expression)));
    if (shot) { const image = await send('Page.captureScreenshot', {format: 'png'}); fs.writeFileSync(shot, Buffer.from(image.data, 'base64')); console.log(JSON.stringify({screenshot: path.resolve(shot)})); }
  }
  console.log(JSON.stringify({page_exceptions: exceptions}));
} finally { chrome.kill('SIGKILL'); }
process.exit(code);

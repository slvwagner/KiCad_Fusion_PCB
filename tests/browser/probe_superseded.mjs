// End-to-end: navigate /, follow redirects, click "Open current review" if the
// guard banners, and report the guard's own decision inputs at every landing.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';

const [url = 'http://127.0.0.1:8770/'] = process.argv.slice(2);
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const folder = path.resolve('.tools/review-shot');
fs.mkdirSync(folder, {recursive: true});
// persistent profile: pass PROFILE to reuse a poisoned cache across probes
const profile = process.env.PROFILE || fs.mkdtempSync(path.join(folder, 'profile-'));
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run',
  '--window-size=1600,1100', '--remote-debugging-port=0', `--user-data-dir=${profile}`]);
const sleep = ms => new Promise(r => setTimeout(r, ms));
try {
  const active = path.join(profile, 'DevToolsActivePort');
  try { fs.unlinkSync(active); } catch {}   // reused profiles hold a stale port
  for (let i = 0; i < 100 && !fs.existsSync(active); i++) await sleep(50);
  const port = fs.readFileSync(active, 'utf8').split('\n')[0];
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((res, rej) => { socket.onopen = res; socket.onerror = rej; });
  let seq = 0; const pending = new Map(); const errors = [];
  const send = (method, params = {}) => new Promise((res, rej) => {
    const id = ++seq; pending.set(id, {resolve: res, reject: rej});
    socket.send(JSON.stringify({id, method, params}));
  });
  socket.onmessage = e => { const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) { pending.get(m.id).resolve(m.result); pending.delete(m.id); }
    else if (m.method === 'Runtime.exceptionThrown') errors.push(JSON.stringify(m.params.exceptionDetails).slice(0, 600)); };
  const eval_ = async expression => (await send('Runtime.evaluate',
    {expression, returnByValue: true, awaitPromise: true})).result.value;
  await send('Runtime.enable'); await send('Page.enable');

  const guardState = async tag => {
    const s = await eval_(`(() => {
      const g = document.getElementById('review-download-status');
      return JSON.stringify({url: location.href,
        path: decodeURIComponent(location.pathname),
        guard: g ? {hidden: g.hidden, state: g.dataset.state, text: g.textContent} : null});
    })()`);
    console.log(tag, s);
    return JSON.parse(s);
  };

  await send('Page.navigate', {url});
  await sleep(6000);                       // land + redirect + two guard ticks
  const a = await guardState('landing:');
  if (a.guard && !a.guard.hidden && a.guard.state !== 'offline') {
    await eval_(`document.getElementById('open-current-review').click()`);
    await sleep(2500);
    const b = await guardState('after click:');
    // one more cycle if still superseded
    if (b.guard && !b.guard.hidden && b.guard.state !== 'offline') {
      await eval_(`document.getElementById('open-current-review').click()`);
      await sleep(2500);
      await guardState('after second click:');
    }
  }
  const inputs = await eval_(`(async () => {
    const h = await (await fetch('/health', {cache: 'no-store'})).json();
    return JSON.stringify({pathnameNow: decodeURIComponent(location.pathname),
      reviewPages: h.review_pages,
      includes: h.review_pages.includes(decodeURIComponent(location.pathname).replace(/^\//, ''))});
  })()`);
  console.log('decision inputs:', inputs);
  console.log('ERRORS:', errors.join(' | ') || 'none');
} finally { chrome.kill('SIGKILL'); }
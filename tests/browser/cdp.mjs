// Shared headless-Chrome session for the generic page tools (shot_page.mjs,
// screen_geometry.mjs): spawn with a throwaway profile, find the DevTools port,
// open one page socket.  The older probes in this directory each carry their own
// copy of these lines; they are left as they are, and new tools import this.
//
//   const session = await open({width, height});
//   await session.send('Page.navigate', {url});
//   const value = await session.evaluate('document.title');
//   await session.close();
//
// Chrome is CHROME_PATH or the default install path.  The profile directory is
// created under the OS temp directory and removed on close; nothing is written
// anywhere else by this module.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawn} from 'node:child_process';

export const CHROME = process.env.CHROME_PATH
  || 'C:/Program Files/Google/Chrome/Application/chrome.exe';

export const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

export async function open({width = 1280, height = 800, startupMs = 30000} = {}) {
  if (!fs.existsSync(CHROME)) throw new Error(`Chrome not found at ${CHROME}; set CHROME_PATH`);
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'kfr-cdp-'));
  const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run',
    '--hide-scrollbars', `--window-size=${width},${height}`, '--remote-debugging-port=0',
    `--user-data-dir=${profile}`, 'about:blank'], {stdio: 'ignore'});
  const close = async () => {
    chrome.kill('SIGKILL');
    for (let i = 0; i < 20; i++) {
      try { fs.rmSync(profile, {recursive: true, force: true}); return; } catch { await sleep(150); }
    }
  };
  try {
    let port;
    const active = path.join(profile, 'DevToolsActivePort');
    const deadline = Date.now() + startupMs;
    while (!port && Date.now() < deadline) {
      try { port = fs.readFileSync(active, 'utf8').split('\n')[0]; } catch { await sleep(100); }
    }
    if (!port) throw new Error('Chrome did not open a DevTools port');
    const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    const socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
    await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
    let sequence = 0;
    const waiting = new Map();
    socket.onmessage = event => {
      const message = JSON.parse(event.data);
      if (!message.id || !waiting.has(message.id)) return;
      const {resolve, reject} = waiting.get(message.id);
      waiting.delete(message.id);
      if (message.error) reject(new Error(message.error.message)); else resolve(message.result);
    };
    const send = (method, params = {}) => new Promise((resolve, reject) => {
      const id = ++sequence;
      waiting.set(id, {resolve, reject});
      socket.send(JSON.stringify({id, method, params}));
    });
    const evaluate = async expression => {
      const reply = await send('Runtime.evaluate', {expression, returnByValue: true});
      if (reply.exceptionDetails) throw new Error(reply.exceptionDetails.text || 'page exception');
      return reply.result.value;
    };
    await send('Runtime.enable');
    await send('Page.enable');
    return {send, evaluate, close};
  } catch (error) {
    await close();
    throw error;
  }
}

// The review page of an EPDP project carries the agent chat as a sidebar: a Chat tab on the
// right edge opens the same panel as on the EPDP page, and it connects to the page's server.
//
//   node tests/browser/probe_review_chat.mjs <served review URL> [screenshot.png]
//
// Read-only: it opens and closes the panel and sends nothing.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {open, sleep} from './cdp.mjs';

const url = process.argv[2];
assert.ok(url && url.startsWith('http://127.0.0.1:'), 'expected a loopback review URL');
const shot = process.argv[3];
const browser = await open({width: 1600, height: 900});
try {
  await browser.send('Page.navigate', {url});
  const until = async (expression, what, ms = 20000) => {
    const deadline = Date.now() + ms;
    while (Date.now() < deadline) { if (await browser.evaluate(expression)) return; await sleep(150); }
    throw new Error('timed out waiting for ' + what);
  };
  await until(`document.readyState==='complete'&&!!document.getElementById('wb-chat-toggle')`, 'the chat tab');
  const tab = await browser.evaluate(`(()=>{const r=document.getElementById('wb-chat-toggle').getBoundingClientRect();return {w:r.width,h:r.height,right:innerWidth-r.right}})()`);
  assert.ok(tab.w > 0 && tab.h > 0 && tab.right < 4, 'the Chat tab sits visible on the right edge: ' + JSON.stringify(tab));
  assert.equal(await browser.evaluate(`getComputedStyle(document.querySelector('#wb-chat .wb-chat-content')).display`), 'none',
    'the panel starts closed');
  await browser.evaluate(`document.getElementById('wb-chat-toggle').click()`);
  await until(`getComputedStyle(document.querySelector('#wb-chat .wb-chat-content')).display!=='none'`, 'the panel to open');
  const panel = await browser.evaluate(`(()=>{const r=document.getElementById('wb-chat').getBoundingClientRect();return {w:r.width,h:r.height,right:innerWidth-r.right}})()`);
  assert.ok(panel.w >= 300 && panel.h > 400 && panel.right < 4, 'the open panel is a right sidebar: ' + JSON.stringify(panel));
  await until(`[...document.getElementById('wb-chat-provider').options].some(o=>!o.disabled)`, 'a connected agent');
  const agents = await browser.evaluate(`[...document.getElementById('wb-chat-provider').options].map(o=>o.textContent+(o.disabled?' (off)':''))`);
  const status = await browser.evaluate(`document.getElementById('wb-chat-status').textContent`);
  assert.ok(!/not configured|unavailable/i.test(status), 'the chat connects: ' + status);
  if (shot) {
    const image = await browser.send('Page.captureScreenshot', {format: 'png'});
    fs.writeFileSync(shot, Buffer.from(image.data, 'base64'));
  }
  await browser.evaluate(`document.getElementById('wb-chat-toggle').click()`);
  await until(`getComputedStyle(document.querySelector('#wb-chat .wb-chat-content')).display==='none'`, 'the panel to close');
  console.log('ok  review page: Chat tab on the right edge, opens a ' + Math.round(panel.w) + ' px sidebar');
  console.log('ok  agents: ' + agents.join(', ') + ' | status: ' + status);
  console.log('review chat probe passed');
} finally {
  await browser.close();
}

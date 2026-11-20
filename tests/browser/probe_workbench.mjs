// Product workbench page: the shell at the widest and the smallest layout class,
// and the live link between a requirement and the hosted viewers.
//
//   node tests/browser/probe_workbench.mjs <served /workbench URL> [screenshot folder]
//
// Opens the served page at 3440x1440 and 1366x768. Fails on any page exception.
// Asserts the regions exist, which panes each class shows, that the document
// never scrolls, that no gate, chip or card is cut off mid-item, that the
// profiles button and the Scope note work, that clicking a requirement that names a part selects that
// part in the board viewer through the existing selection bus, and that
// selecting a part lists the requirements naming it. Writes one screenshot per
// size, then opens the review page beside it and checks that its link and its
// own selection are intact. Reads only: no assignment, ignore or save is sent
// to the task API.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawn} from 'node:child_process';

const url = process.argv[2];
const folder = path.resolve(process.argv[3] || '.tools/review-shot');
if (!url) { console.error('usage: probe_workbench.mjs <url> [screenshot folder]'); process.exit(2); }
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const SIZES = [{name: 'ultra', width: 3440, height: 1440}, {name: 'laptop', width: 1366, height: 768}];
const REGIONS = ['wb-top', 'wb-gates', 'wb-wait', 'wb-rail', 'wb-canvas', 'wb-inspector', 'wb-chat', 'wb-bottom', 'wb-status'];
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'workbench-probe-'));
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run', '--hide-scrollbars',
  '--window-size=3440,1440', '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], {stdio: 'ignore'});
const sleep = ms => new Promise(r => setTimeout(r, ms));
const checks = [];
let failed = null;
try {
  fs.mkdirSync(folder, {recursive: true});
  let port; const active = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 300 && !port; i++) { try { port = fs.readFileSync(active, 'utf8').split('\n')[0]; } catch { await sleep(200); } }
  const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const socket = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
  await new Promise((res, rej) => { socket.onopen = res; socket.onerror = rej; });
  let seq = 0; const waiting = new Map(); const exceptions = [];
  const send = (method, params = {}) => new Promise(r => { const id = ++seq; waiting.set(id, r); socket.send(JSON.stringify({id, method, params})); });
  socket.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.id && waiting.has(m.id)) { waiting.get(m.id)(m.result ?? m); waiting.delete(m.id); }
    if (m.method === 'Runtime.exceptionThrown') exceptions.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
  };
  const ev = async expression => {
    const reply = await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
    if (reply.exceptionDetails) throw Error('evaluate failed: ' + (reply.exceptionDetails.exception?.description || reply.exceptionDetails.text) + '\n' + expression);
    return reply.result.value;
  };
  const until = async (expression, what) => {
    for (let i = 0; i < 200; i++) { if (await ev(expression)) return; await sleep(150); }
    throw Error('timed out waiting for ' + (what || expression));
  };
  const click = async point => {
    for (const type of ['mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', {type, button: 'left', clickCount: 1, x: point.x, y: point.y});
  };
  const centre = selector => ev(`(()=>{const n=document.querySelector(${JSON.stringify(selector)});if(!n)return null;n.scrollIntoView({block:'nearest'});const r=n.getBoundingClientRect();return {x:r.left+Math.min(r.width/2,60),y:r.top+r.height/2,w:r.width,h:r.height};})()`);
  const shown = id => ev(`(()=>{const n=document.getElementById(${JSON.stringify(id)});if(!n)return false;const s=getComputedStyle(n),r=n.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&r.width>1&&r.height>1;})()`);
  await send('Runtime.enable'); await send('Page.enable');

  for (const size of SIZES) {
    exceptions.length = 0;
    await send('Emulation.setDeviceMetricsOverride', {width: size.width, height: size.height, deviceScaleFactor: 1, mobile: false});
    await send('Page.navigate', {url});
    await until('!!window.productWorkbench', 'the workbench shell at ' + size.name);
    await ev('localStorage.clear()');
    await send('Page.reload'); await sleep(300);
    await until('!!window.productWorkbench', 'the workbench shell after reload');
    await sleep(800);
    assert.equal(await ev('productWorkbench.state().layout'), size.name, 'layout class at ' + size.width + ' px');
    for (const id of REGIONS) assert.ok(await ev(`!!document.getElementById(${JSON.stringify(id)})`), 'region exists: ' + id);
    const blob = await ev(`JSON.parse(document.getElementById('workbench-data').textContent)`);
    assert.ok(blob.has_board, 'the probe needs a review with a bound board');
    assert.ok(blob.specification, 'the probe needs a review with a bound specification');
    const expectShown = size.name === 'ultra'
      ? {'wb-pane-schematic': true, 'wb-pane-board': true, 'wb-pane-spec': true, 'wb-inspector': true, 'wb-strip-plan': true, 'wb-strip-findings': true, 'wb-strip-cost': true, 'wb-chat': true}
      : {'wb-pane-schematic': false, 'wb-pane-board': true, 'wb-pane-spec': false, 'wb-inspector': false, 'wb-strip-plan': false, 'wb-strip-findings': false, 'wb-strip-cost': false, 'wb-chat': true};
    for (const [id, expected] of Object.entries(expectShown)) assert.equal(await shown(id), expected, size.name + ': ' + id + (expected ? ' is shown' : ' is not shown'));
    for (const id of ['wb-top', 'wb-gates', 'wb-wait', 'wb-rail', 'wb-status', 'board']) assert.ok(await shown(id), size.name + ': ' + id + ' is shown');
    const noScroll = `(()=>{const e=document.scrollingElement;return e.scrollHeight<=innerHeight&&e.scrollWidth<=innerWidth&&scrollX===0&&scrollY===0;})()`;
    assert.ok(await ev(noScroll), size.name + ': the document does not scroll');
    const boardBox = await ev(`(()=>{const r=document.getElementById('board').getBoundingClientRect();return {w:r.width,h:r.height,right:r.right,bottom:r.bottom};})()`);
    assert.ok(boardBox.w > 500 && boardBox.h > 250 && boardBox.right <= size.width && boardBox.bottom <= size.height, size.name + ': the board stage is inside the window: ' + JSON.stringify(boardBox));
    if (size.name === 'ultra' && blob.has_schematic) {
      const sch = await ev(`(()=>{const r=document.getElementById('sch-canvas').getBoundingClientRect(),b=document.getElementById('board').getBoundingClientRect();return {w:r.width,h:r.height,beside:r.right<=b.left+1,drawn:document.querySelectorAll('#sch-canvas [data-artwork] *').length};})()`);
      assert.ok(sch.w > 500 && sch.h > 300 && sch.beside && sch.drawn > 10, 'ultra: the schematic is drawn beside the board: ' + JSON.stringify(sch));
    }
    assert.equal(await ev(`document.getElementById('wb-headline-count').textContent`), String(blob.specification.headline.not_verified), 'the headline is the not-verified count of the build');
    assert.equal(await ev(`document.querySelectorAll('#wb-rows .wb-row').length`), blob.specification.rows.length, 'every requirement is listed');
    checks.push(size.name + ': regions, panes of the class, no document scroll, all ' + blob.specification.rows.length + ' requirements');

    // Nothing on the two rails is cut off mid-item: an item is whole, ends in an
    // ellipsis, or is not drawn, and a button states the total and opens the rest.
    const rails = await ev(`(()=>{
      const state=(node,host)=>{const r=node.getBoundingClientRect(),h=host.getBoundingClientRect();
        if(getComputedStyle(node).display==='none'||getComputedStyle(host).display==='none'||r.width<1||r.top>=h.bottom-1)return 'hidden';
        return r.left<h.left-1||r.right>h.right+1||r.bottom>h.bottom+1?'cut':'whole';};
      const gates=document.getElementById('wb-gates'),profiles=document.getElementById('wb-profiles'),cards=document.getElementById('wb-wait-cards');
      const all=document.getElementById('wb-profiles-all'),more=document.getElementById('wb-wait-all');
      return {rail:gates.scrollWidth<=gates.clientWidth,
        gateWords:[...gates.querySelectorAll('.wb-gate b,.wb-gate i')].every(n=>n.scrollWidth<=n.clientWidth+1),
        fixed:[...gates.querySelectorAll('.wb-gate,.wb-chip'),all].filter(n=>!n.hidden).map(n=>state(n,gates)),
        profiles:[...profiles.children].map(n=>state(n,profiles)),profilesButton:all.hidden?null:all.textContent,
        cards:[...cards.querySelectorAll('.wb-card')].map(n=>state(n,cards)),cardsButton:more?more.textContent:null};})()`);
    assert.ok(rails.rail && rails.gateWords, size.name + ': the gate rail fits and no gate ID or status word is cut');
    assert.ok(!rails.fixed.includes('cut') && !rails.fixed.includes('hidden'), size.name + ': gates, the not-verified count and the profiles button are whole: ' + rails.fixed.join(','));
    assert.ok(!rails.profiles.includes('cut'), size.name + ': no profile chip is cut: ' + rails.profiles.join(','));
    assert.ok(!rails.cards.includes('cut'), size.name + ': no waiting card is cut: ' + rails.cards.join(','));
    if (blob.specification.profiles.length) {
      assert.equal(rails.profilesButton, 'Profiles ' + blob.specification.profiles.length, 'the profiles button states the total');
      await click(await centre('#wb-profiles-all'));
      const listed = await ev(`[...document.querySelectorAll('#wb-inspector-selection dl dt')].map((n,i)=>[n.textContent,n.nextElementSibling.textContent])`);
      assert.deepEqual(listed, blob.specification.profiles.map(p => [p.name, p.text || '(no value)']), 'the inspector lists every profile with its full text');
      assert.ok(await shown('wb-inspector'), size.name + ': the inspector is shown for the profiles');
      if (size.name === 'laptop') await ev(`document.getElementById('wb-inspector-close').click()`);
      checks.push(size.name + ': profile chips ' + (rails.profiles.filter(s => s === 'whole').length) + ' drawn, none cut; "' + rails.profilesButton + '" lists all with full text');
    }
    if (blob.questions && blob.questions.rows.length) {
      assert.equal(rails.cardsButton, 'All ' + blob.questions.rows.length, 'the waiting strip states the total');
      checks.push(size.name + ': waiting cards ' + rails.cards.filter(s => s === 'whole').length + ' of ' + rails.cards.length + ' drawn whole, none cut');
    }
    // The board view's scope note is one click from the board pane header.
    await click(await centre('#wb-scope > summary'));
    const scope = await ev(`(()=>{const d=document.getElementById('wb-scope'),r=d.querySelector('.wb-menu-body').getBoundingClientRect(),p=document.getElementById('wb-pane-board').getBoundingClientRect();return {open:d.open,text:d.querySelector('.wb-scope-note').textContent.length,inside:r.width>200&&r.height>40&&r.left>=p.left&&r.right<=p.right&&r.bottom<=p.bottom,top:document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)?.closest('#wb-scope')!==null};})()`);
    assert.ok(scope.open && scope.text > 100 && scope.inside && scope.top, size.name + ': Scope opens the note inside the board pane, on top: ' + JSON.stringify(scope));
    await send('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
    await send('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
    assert.equal(await ev(`document.getElementById('wb-scope').open`), false, size.name + ': Escape closes the scope note');
    checks.push(size.name + ': Scope opens the board view note and Escape closes it');

    // Requirement -> viewers. Pick a row that names a part of the bound board.
    const boardRefs = await ev('DATA.components.map(c=>c.reference)');
    const row = blob.specification.rows.find(r => r.named.some(n => boardRefs.includes(n.reference)));
    assert.ok(row, 'a requirement names a part of the board');
    const expected = row.named.map(n => n.reference).filter(r => boardRefs.includes(r));
    await ev('window.reviewComponentSelection.clear()');
    if (size.name === 'laptop') { await click(await centre('[data-wb-go="spec"]')); assert.ok(await shown('wb-pane-spec'), 'laptop: the rail opens the specification'); assert.equal(await shown('wb-pane-board'), false, 'laptop: one view at a time'); }
    const rowSelector = `#wb-rows .wb-row[data-wb-id="${row.id}"]`;
    await click(await centre(rowSelector));
    assert.equal(await ev(`document.querySelector(${JSON.stringify(rowSelector)}).getAttribute('aria-selected')`), 'true', 'the clicked requirement is selected');
    assert.deepEqual((await ev('reviewComponentSelection.references()')).filter(r => boardRefs.includes(r)).sort(), [...expected].sort(), 'the selection bus carries the parts the requirement names');
    assert.ok(expected.includes(await ev('selected')), 'the board viewer selected a named part: ' + await ev('selected'));
    if (size.name === 'laptop') { await click(await centre('[data-wb-go="board"]')); assert.ok(await shown('wb-pane-board'), 'laptop: the rail returns to the board'); }
    assert.ok(await ev(`document.querySelectorAll('#selection [data-component-reference]').length>0`), 'the board draws the selection outline');
    if (blob.has_schematic) assert.deepEqual((await ev('schematicView.selectedComponents()')).sort(), (await ev('reviewComponentSelection.references()')).sort(), 'the schematic viewer holds the same selection');
    assert.ok((await ev(`document.getElementById('wb-inspector-selection').textContent`)).includes('named in the requirement text'), 'the inspector labels the link as text-derived');
    assert.ok(await ev(noScroll), size.name + ': selecting does not scroll the document');
    checks.push(size.name + ': clicking ' + row.id + ' selects ' + expected.join(', ') + ' in the board viewer');

    // Part -> requirements, through the board viewer's own choose().
    const part = expected[0];
    await ev(`choose(${JSON.stringify(part)})`);
    const listed = await ev(`[...document.querySelectorAll('#wb-inspector-selection [data-wb-requirement]')].map(n=>n.dataset.wbRequirement)`);
    assert.deepEqual(listed, blob.specification.reverse[part], 'the inspector lists the requirements that name ' + part);
    assert.equal(await ev(`document.querySelectorAll('#wb-rows .wb-row[data-wb-names="true"]').length`), blob.specification.reverse[part].length, 'those rows are marked');
    checks.push(size.name + ': selecting ' + part + ' lists ' + listed.length + ' requirements');

    // A row that names nothing says so and clears the viewers.
    const silent = blob.specification.rows.find(r => !r.named.length);
    if (silent) {
      await ev(`productWorkbench.selectRequirement(${JSON.stringify(silent.id)},true)`);
      assert.ok((await ev(`document.getElementById('wb-inspector-selection').textContent`)).includes('no design element named'));
      assert.deepEqual(await ev('reviewComponentSelection.references()'), []);
    }
    // First questions: a card opens the read-only question in the inspector.
    if (blob.questions && blob.questions.rows.length) {
      await click(await centre('.wb-card'));
      const text = await ev(`document.getElementById('wb-inspector-selection').textContent`);
      assert.ok(text.includes(blob.questions.rows[0].why) && text.includes('read-only: decisions are recorded in the next step'), 'the question card shows why it matters, read-only');
      assert.ok(await shown('wb-inspector'), size.name + ': the inspector is shown for the question');
      assert.equal(await ev(`document.querySelectorAll('.wb-wait button[data-wb-answer], .wb-wait input').length`), 0, 'no answer controls');
      checks.push(size.name + ': question card opens read-only in the inspector');
    }
    for (const sentence of ['No dates yet. You set them.', 'No cost workbook yet.', 'Chat: not connected in this version.'])
      assert.ok(await ev(`document.body.textContent.includes(${JSON.stringify(sentence)})`), 'empty state: ' + sentence);
    await until(`/^[0-9a-f]{12}$/.test(document.getElementById('wb-hash-page').textContent)`, 'the page hash from the server');
    for (const id of ['wb-hash-board', 'wb-hash-schematic', 'wb-hash-spec', 'wb-hash-review'])
      assert.match(await ev(`document.getElementById(${JSON.stringify(id)}).title`), /^[0-9a-f]{64}$/, 'status bar hash: ' + id);
    assert.deepEqual(exceptions, [], size.name + ': no page exception');
    // Leave the page as a reader would first see it, then take the picture.
    await ev(`window.reviewComponentSelection.clear();productWorkbench.selectRequirement(${JSON.stringify(row.id)},true)`);
    if (size.name === 'laptop') await ev(`document.getElementById('wb-inspector-close').click()`);
    await sleep(400);
    const shot = await send('Page.captureScreenshot', {format: 'png'});
    const file = path.join(folder, 'workbench-' + size.width + '.png');
    fs.writeFileSync(file, Buffer.from(shot.data, 'base64'));
    checks.push(size.name + ': screenshot ' + file);
  }
  // The review page beside it: linked both ways, and its own selection still works.
  exceptions.length = 0;
  const back = await ev(`document.querySelector('#review-navigation a[href="review.html"]').href`);
  await send('Page.navigate', {url: back});
  await until(`typeof DATA!=='undefined'&&!!window.reviewComponentSelection&&document.readyState==='complete'`, 'the review page');
  await sleep(800);
  assert.equal(await ev(`document.querySelectorAll('a[href="workbench.html"]').length`), 1, 'the review page links the workbench once');
  assert.equal(await ev(`!!document.getElementById('wb-app')`), false, 'the review page carries no workbench shell');
  const reviewPart = await ev('DATA.components[0].reference');
  await ev(`window.reviewComponentSelection.set([${JSON.stringify(reviewPart)}],{source:'probe',focus:true})`);
  assert.equal(await ev('selected'), reviewPart, 'review page: the board viewer takes the selection');
  assert.ok(await ev(`document.querySelectorAll('#selection [data-component-reference]').length>0`), 'review page: the selection outline is drawn');
  await ev('window.reviewComponentSelection.clear()');
  assert.deepEqual(exceptions, [], 'review page: no page exception');
  checks.push('review page: links the workbench, selection of ' + reviewPart + ' works, no page exception');
} catch (error) { failed = error; }
finally { chrome.kill('SIGKILL'); }
for (const line of checks) console.log('ok  ' + line);
if (failed) { console.error('FAILED: ' + (failed.stack || failed)); process.exit(1); }
console.log('workbench probe passed');
process.exit(0);

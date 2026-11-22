// EPDP page (the product workbench): the shell at four window sizes, the live
// links between requirements, decisions, statements and the hosted viewers,
// the 3D model status, and the board on both sides in 2D and in 3D.
//
//   node tests/browser/probe_workbench.mjs <served /epdp or /workbench URL> [screenshot folder]
//
// Opens the served page at 3440x1440, 2560x1440, 1920x1080 and 1366x768. Fails
// on any page exception. At every size it asserts: the regions exist, which
// panes the layout class shows, that the document never scrolls and nothing
// reaches past the right edge of the window, that no gate, chip or card is cut
// off mid-item, that a long board is drawn across the width of its pane and the
// schematic stage uses the height of its pane, that the page's own Top/Bottom
// buttons show every bottom-side part of the board data and a bottom part can
// be picked with a real click, that clicking a requirement selects the parts it
// names, that a decision chip on a requirement opens that decision and the
// decision filters the specification to the rows that cite it, that superseded
// rows are marked, linked to their successor and hidden by their filter, that
// "not decided" items are never decision cards, that statements list the rows
// naming them, that the answered questions are a collapsed list under "All",
// and that a part's 3D model section and the model findings repeat the bound
// check result. At the widest and the smallest size it also drives the page's
// own 2D/3D control and the viewer's Top/Bottom views and checks that the
// modelled bottom-side parts are in the scene and in front of the camera.
// Writes the screenshots named below, then opens the review page beside it and
// checks that its link and its own selection are intact. Reads only: no
// assignment, ignore or save is sent to the task API. Everything asserted is
// taken from the page's own data blobs, never from a name written here.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawn} from 'node:child_process';

const url = process.argv[2];
const folder = path.resolve(process.argv[3] || '.tools/review-shot');
if (!url) { console.error('usage: probe_workbench.mjs <url> [screenshot folder]'); process.exit(2); }
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const SIZES = [{name: 'ultra', width: 3440, height: 1440, full: true}, {name: 'wide', width: 2560, height: 1440},
  {name: 'desktop', width: 1920, height: 1080}, {name: 'laptop', width: 1366, height: 768, full: true}];
const REGIONS = ['wb-top', 'wb-gates', 'wb-wait', 'wb-rail', 'wb-canvas', 'wb-inspector', 'wb-chat', 'wb-bottom', 'wb-status'];
const SHOWN = {
  ultra: {'wb-pane-schematic': true, 'wb-pane-board': true, 'wb-pane-spec': true, 'wb-pane-decisions': false, 'wb-inspector': true, 'wb-strip-plan': true, 'wb-strip-findings': true, 'wb-strip-cost': true, 'wb-chat': true},
  wide: {'wb-pane-schematic': true, 'wb-pane-board': true, 'wb-pane-spec': false, 'wb-pane-decisions': false, 'wb-inspector': false, 'wb-strip-plan': true, 'wb-strip-findings': true, 'wb-strip-cost': false, 'wb-chat': true},
  desktop: {'wb-pane-schematic': true, 'wb-pane-board': true, 'wb-pane-spec': false, 'wb-pane-decisions': false, 'wb-inspector': false, 'wb-strip-plan': true, 'wb-strip-findings': false, 'wb-strip-cost': false, 'wb-chat': true},
  laptop: {'wb-pane-schematic': false, 'wb-pane-board': true, 'wb-pane-spec': false, 'wb-pane-decisions': false, 'wb-inspector': false, 'wb-strip-plan': false, 'wb-strip-findings': false, 'wb-strip-cost': false, 'wb-chat': true},
};
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'workbench-probe-'));
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run', '--hide-scrollbars',
  '--window-size=3440,1440', '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], {stdio: 'ignore'});
const sleep = ms => new Promise(r => setTimeout(r, ms));
const checks = [];
const shots = [];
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
    assert.ok(point, 'the node to click exists');
    for (const type of ['mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', {type, button: 'left', clickCount: 1, x: point.x, y: point.y});
  };
  const centre = selector => ev(`(()=>{const n=document.querySelector(${JSON.stringify(selector)});if(!n)return null;n.scrollIntoView({block:'nearest'});const r=n.getBoundingClientRect();return {x:r.left+Math.min(r.width/2,60),y:r.top+r.height/2,w:r.width,h:r.height};})()`);
  const shown = id => ev(`(()=>{const n=document.getElementById(${JSON.stringify(id)});if(!n)return false;const s=getComputedStyle(n),r=n.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&r.width>1&&r.height>1;})()`);
  const inspectorText = () => ev(`document.getElementById('wb-inspector-selection').textContent`);
  // One view, through the page's own rail, unless the pane is already shown.
  const view = async name => { if (!await shown('wb-pane-' + name)) await click(await centre(`[data-wb-go="${name}"]`)); assert.ok(await shown('wb-pane-' + name), 'the rail shows the ' + name + ' pane'); };
  const noScroll = `(()=>{const e=document.scrollingElement;return e.scrollHeight<=innerHeight&&e.scrollWidth<=innerWidth&&scrollX===0&&scrollY===0;})()`;
  // Shown nodes that reach past the right edge and are not cut by a clipping ancestor.
  const overflowing = `(()=>{const out=[];for(const n of document.querySelectorAll('#wb-app *')){const r=n.getBoundingClientRect();if(r.width<1||r.height<1||r.right<=innerWidth+1)continue;
    let clipped=false,hidden=false;for(let p=n;p&&p!==document.body;p=p.parentElement){const s=getComputedStyle(p);if(s.display==='none'||s.visibility==='hidden'){hidden=true;break;}
      if(p!==n&&s.overflowX!=='visible'&&p.getBoundingClientRect().right<=innerWidth+1){clipped=true;break;}}
    if(!hidden&&!clipped)out.push(n.id||n.className||n.tagName);}return out.slice(0,8);})()`;
  await send('Runtime.enable'); await send('Page.enable');

  for (const size of SIZES) {
    exceptions.length = 0;
    const shot = async name => {
      await sleep(350);
      const image = await send('Page.captureScreenshot', {format: 'png'});
      const file = path.join(folder, 'epdp-' + size.width + 'x' + size.height + '-' + name + '.png');
      fs.writeFileSync(file, Buffer.from(image.data, 'base64')); shots.push(file);
    };
    const closeInspector = async () => { if (size.name !== 'ultra' && await shown('wb-inspector')) await ev(`document.getElementById('wb-inspector-close').click()`); };
    await send('Emulation.setDeviceMetricsOverride', {width: size.width, height: size.height, deviceScaleFactor: 1, mobile: false});
    await send('Page.navigate', {url});
    await until('!!window.productWorkbench', 'the workbench shell at ' + size.name);
    await ev('localStorage.clear()');
    await send('Page.reload'); await sleep(300);
    await until('!!window.productWorkbench', 'the workbench shell after reload');
    await sleep(800);
    assert.equal(await ev('productWorkbench.state().layout'), size.name, 'layout class at ' + size.width + ' px');
    assert.match(await ev('document.title'), /^EPDP( · |$)/, 'the document title says EPDP');
    assert.equal(await ev(`document.querySelector('.wb-brand strong').textContent`), 'EPDP', 'the visible title says EPDP');
    for (const id of REGIONS) assert.ok(await ev(`!!document.getElementById(${JSON.stringify(id)})`), 'region exists: ' + id);
    const blob = await ev(`JSON.parse(document.getElementById('workbench-data').textContent)`);
    assert.ok(blob.has_board, 'the probe needs a review with a bound board');
    assert.ok(blob.specification, 'the probe needs a review with a bound specification');
    const spec = blob.specification;
    for (const [id, expected] of Object.entries(SHOWN[size.name])) assert.equal(await shown(id), expected, size.name + ': ' + id + (expected ? ' is shown' : ' is not shown'));
    for (const id of ['wb-top', 'wb-gates', 'wb-wait', 'wb-rail', 'wb-status', 'board']) assert.ok(await shown(id), size.name + ': ' + id + ' is shown');
    assert.ok(await ev(noScroll), size.name + ': the document does not scroll');
    assert.deepEqual(await ev(overflowing), [], size.name + ': nothing reaches past the right edge of the window');

    // The board is drawn across its pane; the layers panel is reachable.
    const board = await ev(`(()=>{const b=document.getElementById('board').getBoundingClientRect(),p=document.getElementById('wb-board-body').getBoundingClientRect(),
      o=document.querySelector('#board [data-layer]')?.closest('#projection')?.getBoundingClientRect(),s=document.getElementById('display-sidebar').getBoundingClientRect(),v=document.getElementById('overview').getBoundingClientRect();
      return {w:b.width,h:b.height,right:b.right,bottom:b.bottom,pane:p.width,drawn:o?o.width:0,long:document.getElementById('wb-app').dataset.wbBoard,fit:DATA.fit_view,view:document.getElementById('board').getAttribute('viewBox'),
        sidebar:{w:s.width,h:s.height,inside:s.left>=p.left-1&&s.right<=p.right+1&&s.bottom<=p.bottom+1},overview:{w:v.width,h:v.height,inside:v.left>=b.left-1&&v.right<=p.right+1}};})()`);
    assert.ok(board.right <= size.width && board.bottom <= size.height, size.name + ': the board stage is inside the window: ' + JSON.stringify(board));
    assert.equal(board.view, board.fit.join(' '), size.name + ': the board opens at the viewer\'s own fit view');
    assert.equal(board.long, board.fit[2] / board.fit[3] >= 2.5 ? 'long' : 'compact', 'the board shape is read from the fit view');
    if (board.long === 'long') {
      assert.ok(board.w >= board.pane - 16, size.name + ': a long board gets the width of its pane: ' + JSON.stringify(board));
      assert.ok(Math.abs(board.w / board.h - board.fit[2] / board.fit[3]) < 0.05 || board.h < board.w / (board.fit[2] / board.fit[3]) + 1, size.name + ': the stage has the shape of the fit view');
      assert.ok(board.drawn >= board.w * 0.85, size.name + ': the board drawing fills the width of its stage: ' + JSON.stringify(board));
    }
    assert.ok(board.sidebar.w > 180 && board.sidebar.h > 60 && board.sidebar.inside, size.name + ': the layers panel is inside the board pane: ' + JSON.stringify(board.sidebar));
    assert.ok(board.overview.w > 40 && board.overview.h > 20, size.name + ': the board overview is shown');
    for (const id of ['top', 'bottom', 'xray', 'opacity', 'reset', 'zoom-in', 'zoom-out', 'board-view-2d', 'board-view-3d', 'display-toggle', 'layer-list', 'layers-all', 'layers-none', 'pour-style', 'pour-layer', 'pour-opacity'])
      assert.ok(await ev(`(()=>{const n=document.getElementById(${JSON.stringify(id)});if(!n)return false;const r=n.getBoundingClientRect();return getComputedStyle(n).display!=='none'&&r.width>0;})()`), size.name + ': board control is reachable: ' + id);
    checks.push(size.name + ': board stage ' + Math.round(board.w) + ' px of a ' + Math.round(board.pane) + ' px pane, drawing ' + Math.round(board.drawn) + ' px; layers panel ' + Math.round(board.sidebar.w) + ' x ' + Math.round(board.sidebar.h));

    if (blob.has_schematic) {
      await view('schematic');
      const sch = await ev(`(()=>{const r=document.getElementById('sch-canvas').getBoundingClientRect(),p=document.getElementById('wb-schematic-body').getBoundingClientRect();
        return {w:r.width,h:r.height,paneW:p.width,paneH:p.height,drawn:document.querySelectorAll('#sch-canvas [data-artwork] *').length,scale:document.getElementById('sch-scale').textContent,
          controls:['sch-sheet','sch-read','sch-fit','sch-in','sch-out','sch-jump','sch-dark','sch-clear-text','sch-expand','sch-mark','wb-sch-side'].filter(id=>{const n=document.getElementById(id);return !n||n.getBoundingClientRect().width<1;}),
          evidence:!document.getElementById('wb-sch-evidence').hidden&&!!document.querySelector('#wb-sch-evidence-body #sch-details'),checks:!!document.querySelector('#wb-sch-checks-host #sch-checks')};})()`);
      assert.ok(sch.drawn > 10 && sch.w >= sch.paneW - 16, size.name + ': the schematic is drawn across its pane: ' + JSON.stringify(sch));
      assert.ok(sch.h >= sch.paneH - 190, size.name + ': the schematic stage uses the height of its pane: ' + JSON.stringify(sch));
      // A first visit opens at the viewer's own reading size (16 px labels),
      // centred on the sheet's parts; Whole sheet is one click away.
      const reading = /^Small labels . (\d+) px/.exec(sch.scale);
      assert.ok(reading && Math.abs(Number(reading[1]) - 16) <= 1, size.name + ': the schematic opens at reading size: ' + sch.scale);
      assert.equal(await ev(`document.getElementById('sch-read').getAttribute('aria-pressed')`), 'true', size.name + ': the viewer is in its Read labels mode');
      const opened = await ev(`(()=>{const b=document.getElementById('sch-canvas').viewBox.baseVal,parts=(window.COMPONENT_SELECTION_DATA?.components||[]).filter(c=>c.sheet===schematicView.sheet()).map(c=>c.bounds||[c.x,c.y,c.x,c.y]);
        if(!parts.length)return null;
        return {x:b.x+b.width/2,y:b.y+b.height/2,cx:(Math.min(...parts.map(p=>p[0]))+Math.max(...parts.map(p=>p[2])))/2,cy:(Math.min(...parts.map(p=>p[1]))+Math.max(...parts.map(p=>p[3])))/2};})()`);
      if (opened) assert.ok(Math.abs(opened.x - opened.cx) < 0.01 && Math.abs(opened.y - opened.cy) < 0.01, size.name + ': the first view is centred on the parts of the sheet: ' + JSON.stringify(opened));
      await ev(`document.getElementById('sch-fit').click()`);
      assert.match(await ev(`document.getElementById('sch-scale').textContent`), /^Overview/, size.name + ': Whole sheet is one click away');
      assert.deepEqual(sch.controls, [], size.name + ': every schematic control is reachable');
      assert.ok(sch.evidence && sch.checks, size.name + ': the schematic checks and evidence are in the pane header');
      checks.push(size.name + ': schematic stage ' + Math.round(sch.w) + ' x ' + Math.round(sch.h) + ' px of a ' + Math.round(sch.paneW) + ' x ' + Math.round(sch.paneH) + ' px pane; ' + sch.scale);
      if (size.name === 'laptop') await view('board');
    }
    if (size.name !== 'laptop') {
      // Max gives one pane the whole work area; the same button restores the layout.
      const widths = async () => ev(`['schematic','board','spec','decisions'].map(n=>{const p=document.getElementById('wb-pane-'+n),s=getComputedStyle(p);return s.visibility==='hidden'?0:Math.round(p.getBoundingClientRect().width);})`);
      const before = await widths(), canvasWidth = await ev(`Math.round(document.getElementById('wb-canvas').getBoundingClientRect().width)`);
      await click(await centre('[data-wb-max="board"]'));
      assert.deepEqual(await widths(), [0, canvasWidth, 0, 0], size.name + ': Max gives the board pane the whole work area');
      assert.deepEqual(await ev(overflowing), [], size.name + ': a maximised pane does not reach past the window');
      await click(await centre('[data-wb-max="board"]'));
      assert.deepEqual(await widths(), before, size.name + ': the same button restores the panes');
      checks.push(size.name + ': Max widens the board pane from ' + before[1] + ' to ' + canvasWidth + ' px and restores');
    } else assert.equal(await shown('wb-pane-board') && await ev(`getComputedStyle(document.querySelector('[data-wb-max="board"]')).display`), 'none', 'laptop: one view at a time needs no Max button');
    assert.equal(await ev(`document.getElementById('wb-headline-count').textContent`), String(spec.headline.not_verified), 'the headline is the not-verified count of the build');
    assert.equal(await ev(`document.querySelectorAll('#wb-rows .wb-row').length`), spec.rows.length, 'every requirement is listed');
    const superseded = spec.rows.filter(r => r.superseded);
    assert.equal(spec.headline.total, spec.rows.length - superseded.length, 'superseded rows are not counted as open requirements');
    checks.push(size.name + ': regions, panes of the class, no document scroll, no horizontal overflow, all ' + spec.rows.length + ' requirements');
    await shot('1-default');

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
    if (spec.profiles.length) {
      assert.equal(rails.profilesButton, 'Profiles ' + spec.profiles.length, 'the profiles button states the total');
      await click(await centre('#wb-profiles-all'));
      const listed = await ev(`[...document.querySelectorAll('#wb-inspector-selection dl dt')].map((n,i)=>[n.textContent,n.nextElementSibling.textContent])`);
      assert.deepEqual(listed, spec.profiles.map(p => [p.name, p.text || '(no value)']), 'the inspector lists every profile with its full text');
      assert.ok(await shown('wb-inspector'), size.name + ': the inspector is shown for the profiles');
      await closeInspector();
      checks.push(size.name + ': profile chips ' + (rails.profiles.filter(s => s === 'whole').length) + ' drawn, none cut; "' + rails.profilesButton + '" lists all with full text');
    }
    if (blob.questions && blob.questions.rows.length) {
      assert.equal(rails.cardsButton, 'All ' + blob.questions.rows.length, 'the waiting strip states the total');
      checks.push(size.name + ': waiting cards ' + rails.cards.filter(s => s === 'whole').length + ' of ' + rails.cards.length + ' drawn whole, none cut');
      // "All": every question, then the answered ones as a collapsed list.
      await click(await centre('#wb-wait-all'));
      const all = await ev(`(()=>{const d=document.getElementById('wb-answered');return {questions:document.querySelectorAll('#wb-inspector-selection > .wb-reqlink').length,answered:d?{open:d.open,rows:d.querySelectorAll('.wb-answered-row').length,title:d.querySelector('summary').textContent}:null};})()`);
      assert.equal(all.questions, blob.questions.rows.length, 'All lists every first question');
      const answered = blob.questions.answered.rows;
      if (answered.length) {
        assert.deepEqual(all.answered, {open: false, rows: answered.length, title: (blob.questions.answered.title || 'Answered') + ' · ' + answered.length}, 'the answered questions are a collapsed list under All');
        checks.push(size.name + ': All lists ' + all.questions + ' questions and ' + answered.length + ' answered ones, collapsed');
      } else assert.equal(all.answered, null, 'no answered list without answered rows');
      await closeInspector();
    }
    // The board view's scope note is one click from the board pane header.
    await click(await centre('#wb-scope > summary'));
    const scope = await ev(`(()=>{const d=document.getElementById('wb-scope'),r=d.querySelector('.wb-menu-body').getBoundingClientRect(),p=document.getElementById('wb-pane-board').getBoundingClientRect();return {open:d.open,text:d.querySelector('.wb-scope-note').textContent.length,inside:r.width>200&&r.height>40&&r.left>=p.left&&r.right<=p.right&&r.bottom<=p.bottom,top:document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)?.closest('#wb-scope')!==null};})()`);
    assert.ok(scope.open && scope.text > 100 && scope.inside && scope.top, size.name + ': Scope opens the note inside the board pane, on top: ' + JSON.stringify(scope));
    await send('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
    await send('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
    assert.equal(await ev(`document.getElementById('wb-scope').open`), false, size.name + ': Escape closes the scope note');
    checks.push(size.name + ': Scope opens the board view note and Escape closes it');

    // Both sides in 2D, through the page's own Top / Bottom buttons.
    const sides = await ev(`({top:DATA.components.filter(c=>c.side==='top').map(c=>c.reference),bottom:DATA.components.filter(c=>c.side==='bottom').map(c=>c.reference)})`);
    const face = name => ev(`(()=>{const g=[...document.querySelectorAll('#projection [data-face]')].map(n=>({face:n.dataset.face,display:getComputedStyle(n).display,opacity:Number(getComputedStyle(n).opacity),refs:[...new Set([...n.querySelectorAll('[data-ref]')].map(h=>h.dataset.ref))]}));
      const own=g.find(f=>f.face===${JSON.stringify(name)}),other=g.find(f=>f.face!==${JSON.stringify(name)});
      return {side:side,pressed:[document.getElementById('top').getAttribute('aria-pressed'),document.getElementById('bottom').getAttribute('aria-pressed')],own:own&&{display:own.display,opacity:own.opacity,refs:own.refs.sort()},other:other&&{display:other.display,opacity:other.opacity},xray:document.getElementById('xray').checked};})()`);
    await ev('window.reviewComponentSelection.clear()');
    await click(await centre('#reset'));
    for (const name of ['bottom', 'top']) {
      await click(await centre('#' + name));
      const state = await face(name);
      assert.equal(state.side, name, size.name + ': the ' + name + ' button shows the ' + name + ' side');
      assert.deepEqual(state.pressed, name === 'top' ? ['true', 'false'] : ['false', 'true'], size.name + ': the pressed button is ' + name);
      assert.ok(state.own && state.own.display !== 'none' && state.own.opacity === 1, size.name + ': the ' + name + ' face is drawn at full strength: ' + JSON.stringify(state.own));
      assert.deepEqual(state.own.refs, [...sides[name]].sort(), size.name + ': every ' + name + '-side part of the board data is on the ' + name + ' face');
      assert.ok(state.other && (state.other.display === 'none' || state.other.opacity < 1), size.name + ': the opposite face is dimmed or hidden: ' + JSON.stringify(state.other));
      if (name === 'bottom' && sides.bottom.length) {
        await shot('5-board-bottom-2d');
        // a real click on a bottom-side part picks it
        const target = sides.bottom[0];
        const at = await ev(`(()=>{const n=[...document.querySelectorAll('#projection [data-face="bottom"] [data-ref]')].find(h=>h.dataset.ref===${JSON.stringify(target)});const r=n.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2,hit:document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)?.closest('[data-ref]')?.dataset.ref};})()`);
        if (at.hit === target) {
          await click(at);
          assert.deepEqual(await ev('reviewComponentSelection.references()'), [target], size.name + ': a click on the bottom side picks ' + target);
          assert.ok((await inspectorText()).startsWith('Part ' + target), 'the inspector follows the bottom-side pick');
          await closeInspector();
        } else checks.push(size.name + ': NOT CHECKED: ' + target + ' is covered at its centre by ' + at.hit + ', no click was made');
        await ev('window.reviewComponentSelection.clear()');
        if (await ev('side') !== 'bottom') await click(await centre('#bottom'));
      }
    }
    checks.push(size.name + ': 2D top shows ' + sides.top.length + ' parts, 2D bottom shows ' + sides.bottom.length + ' (' + sides.bottom.join(', ') + ')');

    // Requirement -> viewers. Pick a row that names a part of the bound board.
    const boardRefs = await ev('DATA.components.map(c=>c.reference)');
    const row = spec.rows.find(r => r.named.some(n => boardRefs.includes(n.reference)));
    assert.ok(row, 'a requirement names a part of the board');
    const expected = row.named.map(n => n.reference).filter(r => boardRefs.includes(r));
    await ev('window.reviewComponentSelection.clear()');
    if (size.name !== 'ultra') { await view('spec'); if (size.name === 'laptop') assert.equal(await shown('wb-pane-board'), false, 'laptop: one view at a time'); }
    const rowSelector = `#wb-rows .wb-row[data-wb-id="${row.id}"]`;
    await click(await centre(rowSelector + ' .wb-row-id'));
    assert.equal(await ev(`document.querySelector(${JSON.stringify(rowSelector)}).getAttribute('aria-selected')`), 'true', 'the clicked requirement is selected');
    assert.deepEqual((await ev('reviewComponentSelection.references()')).filter(r => boardRefs.includes(r)).sort(), [...expected].sort(), 'the selection bus carries the parts the requirement names');
    assert.ok(expected.includes(await ev('selected')), 'the board viewer selected a named part: ' + await ev('selected'));
    if (size.name !== 'ultra') await view('board');
    assert.ok(await ev(`document.querySelectorAll('#selection [data-component-reference]').length>0`), 'the board draws the selection outline');
    if (blob.has_schematic) assert.deepEqual((await ev('schematicView.selectedComponents()')).sort(), (await ev('reviewComponentSelection.references()')).sort(), 'the schematic viewer holds the same selection');
    assert.ok((await inspectorText()).includes('named in the requirement text'), 'the inspector labels the link as text-derived');
    assert.ok(await ev(noScroll), size.name + ': selecting does not scroll the document');
    checks.push(size.name + ': clicking ' + row.id + ' selects ' + expected.join(', ') + ' in the board viewer');
    await shot('2-requirement-selected');

    // Part -> requirements, through the board viewer's own choose().
    const part = expected[0];
    await ev(`choose(${JSON.stringify(part)})`);
    const listed = await ev(`[...document.querySelectorAll('#wb-inspector-selection > [data-wb-requirement]')].map(n=>n.dataset.wbRequirement)`);
    assert.deepEqual(listed, spec.reverse[part], 'the inspector lists the requirements that name ' + part);
    assert.equal(await ev(`document.querySelectorAll('#wb-rows .wb-row[data-wb-names="true"]').length`), spec.reverse[part].length, 'those rows are marked');
    checks.push(size.name + ': selecting ' + part + ' lists ' + listed.length + ' requirements');

    // 3D model status: the bound report, repeated per part; nothing computed here.
    const models = blob.models;
    const modelSection = reference => ev(`(()=>{const n=[...document.querySelectorAll('#wb-inspector-selection [data-wb-model]')].find(m=>m.dataset.wbModel===${JSON.stringify(reference)});if(!n)return null;
      return {text:n.textContent,checks:[...n.querySelectorAll('.wb-check')].map(c=>[c.dataset.wbCheck,c.dataset.wbState,c.querySelector('.wb-mark').textContent]),head:n.querySelector('.wb-model-head .wb-mark')?.textContent||null};})()`);
    if (!models.map && !models.check) {
      const section = await modelSection(part);
      assert.ok(section.text.includes('not checked: no model map and no model check result are bound'), 'without model inputs a part says not checked');
      checks.push(size.name + ': no model inputs bound: ' + part + ' says "not checked"');
    } else {
      const references = Object.keys(models.parts).filter(r => boardRefs.includes(r));
      const checkedRef = (models.check ? models.check.mismatches.find(m => m.reference && boardRefs.includes(m.reference))?.reference : null) || references.find(r => models.parts[r].check);
      if (checkedRef) {
        await ev(`choose(${JSON.stringify(checkedRef)})`);
        const record = models.parts[checkedRef].check, section = await modelSection(checkedRef);
        assert.equal(section.head, record.status, 'the model section states the part status of the report');
        assert.deepEqual(section.checks, record.checks.map(c => [c.name, c.state, c.status]), 'every check of the report is listed with its status');
        assert.ok(section.text.includes(record.summary) && section.text.includes(record.source), 'the model section gives the plain summary and the model source');
        for (const item of record.checks) {
          if (item.detail) assert.ok(section.text.includes(item.detail), 'a mismatch is shown with its measured finding: ' + item.detail);
          if (item.state === 'not_checked') assert.ok(section.text.includes(item.reason), 'a check that was not run gives its reason: ' + item.reason);
        }
        checks.push(size.name + ': ' + checkedRef + ' shows its 3D model status "' + record.status + '" with ' + record.checks.length + ' checks');
        if (size.name !== 'ultra') { await ev(`productWorkbench.state().inspector||document.getElementById('wb-inspect').click()`); }
        // for the picture: bring the model section, and its first mismatch, into the inspector's view
        await ev(`(()=>{const n=document.querySelector('#wb-inspector-selection [data-wb-model]');n.scrollIntoView({block:'start'});n.querySelector('.wb-check[data-wb-state="mismatch"]')?.scrollIntoView({block:'nearest'});})()`);
        await shot('4-part-model-status');
        await closeInspector();
      }
      const bare = references.find(r => !models.parts[r].check && (models.parts[r].unmodelled || (models.parts[r].source && models.parts[r].source.state === 'no_model')));
      if (bare) {
        await ev(`choose(${JSON.stringify(bare)})`);
        const section = await modelSection(bare);
        const reason = models.parts[bare].source && models.parts[bare].source.state === 'no_model' ? models.parts[bare].source.text : models.parts[bare].unmodelled.status;
        assert.ok(section.text.includes('no model: ' + reason), 'a part without a model says so with the reason: ' + section.text);
        assert.equal(section.checks.length, 0, 'a part without a model lists no check');
        checks.push(size.name + ': ' + bare + ' says "no model: ' + reason + '"');
      }
      // The mismatches are findings of their own kind, with the part selectable.
      const findings = await ev(`[...document.querySelectorAll('#wb-model-findings .wb-model-finding')].map(n=>[n.dataset.wbModelFinding,n.dataset.wbCheck])`);
      if (models.check) {
        assert.deepEqual(findings, models.check.mismatches.map(m => [m.reference || '(board)', m.check]), 'the findings area lists the mismatches of the model check');
        const first = models.check.mismatches.find(m => m.reference && boardRefs.includes(m.reference));
        if (first) {
          await ev('window.reviewComponentSelection.clear()');
          if (size.name === 'laptop') { await view('board'); await click(await centre('#wb-findings-toggle')); }
          else if (!await shown('wb-strip-findings')) await click(await centre('[data-wb-tab="findings"]'));
          assert.ok(await shown('wb-model-findings'), size.name + ': the model findings are shown in the findings area');
          await click(await centre(`#wb-model-findings .wb-model-finding[data-wb-model-finding="${first.reference}"]`));
          assert.deepEqual(await ev('reviewComponentSelection.references()'), [first.reference], 'a model finding selects its part');
          assert.ok((await modelSection(first.reference)).text.includes(first.detail), 'and the inspector shows that part\'s model status');
          if (size.name === 'laptop') await ev(`document.getElementById('wb-findings-close').click()`);
          else if (size.name === 'desktop') await click(await centre('[data-wb-tab="plan"]'));
          await closeInspector();
        }
        checks.push(size.name + ': findings area lists ' + findings.length + ' model check mismatches' + (first ? '; ' + first.reference + ' is selectable from it' : ''));
      } else assert.ok((await ev(`document.getElementById('wb-model-findings').textContent`)).includes('not checked'), 'without a check result the findings area says not checked');
      // Board checks (fiducials for assembly, holes): the bound report of each
      // tool, repeated; expected values are the page's own data blob.
      for (const check of blob.board_checks || []) {
        const shownCheck = await ev(`(()=>{const n=document.querySelector('#wb-model-findings [data-wb-board-check=${JSON.stringify(check.kind)}]');if(!n)return null;
          return {text:n.textContent,verdict:n.dataset.wbVerdict||null,findings:[...n.querySelectorAll('.wb-check-finding')].map(f=>[f.dataset.wbCheckFinding,f.dataset.wbCheckReference||null]),
            sides:[...n.querySelectorAll('[data-wb-check-side]')].map(s=>[s.dataset.wbCheckSide,s.dataset.wbCheckState,s.textContent]),open:n.querySelectorAll('[data-wb-check-open]').length,
            exception:n.querySelector('[data-wb-check-exception]')?.textContent||null,holes:[...n.querySelectorAll('[data-wb-hole-kind]')].map(h=>h.dataset.wbHoleKind)};})()`);
        assert.ok(shownCheck, size.name + ': the findings area has an entry for ' + check.kind);
        if (!check.bound) { assert.ok(shownCheck.text.includes('not checked'), size.name + ': an unbound board check says not checked'); checks.push(size.name + ': ' + check.title + ' is not checked'); continue; }
        assert.equal(shownCheck.verdict, check.verdict, size.name + ': ' + check.title + ' shows the verdict of its report');
        assert.ok(shownCheck.text.includes(check.summary), size.name + ': ' + check.title + ' shows the summary of its report');
        assert.deepEqual(shownCheck.findings, check.findings.map(f => [f.id, f.reference]), size.name + ': ' + check.title + ' lists the findings of its report');
        assert.equal(shownCheck.open, check.not_verified.length, size.name + ': ' + check.title + ' lists what its report could not verify');
        assert.deepEqual(shownCheck.sides.map(s => s.slice(0, 2)), check.status.map(s => [s.label, s.state]), size.name + ': ' + check.title + ' shows the state of each side');
        for (const side of check.status.filter(s => s.state === 'waived')) {
          assert.ok(check.exception && check.exception.counts, 'a waived side has a counting exception');
          const line = shownCheck.sides.find(s => s[0] === side.label)[2];
          assert.ok(line.includes('waived by owner') && shownCheck.exception.includes(check.exception.authorized_by) && shownCheck.exception.includes(check.exception.date), size.name + ': a waived side says who waived it and when');
        }
        if (check.features) assert.deepEqual(shownCheck.holes, check.features.map(f => f.kind), size.name + ': the holes check lists every hole-like feature with its kind');
        const selectable = check.findings.find(f => f.reference && boardRefs.includes(f.reference));
        if (selectable) {
          await ev('window.reviewComponentSelection.clear()');
          if (size.name === 'laptop') { await view('board'); await click(await centre('#wb-findings-toggle')); }
          else if (!await shown('wb-strip-findings')) await click(await centre('[data-wb-tab="findings"]'));
          // a board check is one line until it is opened, through its own summary
          if (!await ev(`document.querySelector('#wb-model-findings [data-wb-board-check=${JSON.stringify(check.kind)}]').open`))
            await click(await centre(`#wb-model-findings [data-wb-board-check="${check.kind}"] > summary`));
          assert.ok(await ev(`document.querySelector('#wb-model-findings [data-wb-board-check=${JSON.stringify(check.kind)}]').open`), size.name + ': a click opens ' + check.title);
          await click(await centre(`#wb-model-findings [data-wb-check-finding="${selectable.id}"]`));
          assert.deepEqual(await ev('reviewComponentSelection.references()'), [selectable.reference], size.name + ': a board check finding selects the part it names');
          await ev('window.reviewComponentSelection.clear()');
          if (size.name === 'laptop') await ev(`document.getElementById('wb-findings-close').click()`);
          else if (size.name === 'desktop') await click(await centre('[data-wb-tab="plan"]'));
          await closeInspector();
        }
        checks.push(size.name + ': ' + check.title + ' — ' + check.verdict + ', ' + check.findings.length + ' findings, ' + check.not_verified.length + ' not verified' + (selectable ? '; ' + selectable.reference + ' is selectable from it' : ''));
      }
    }

    // A row that names nothing says so and clears the viewers.
    const silent = spec.rows.find(r => !r.named.length);
    if (silent) {
      await ev(`productWorkbench.selectRequirement(${JSON.stringify(silent.id)},true)`);
      assert.ok((await inspectorText()).includes('no design element named'));
      assert.deepEqual(await ev('reviewComponentSelection.references()'), []);
    }

    // Superseded rows: marked, linked to their successor, hidden by their filter.
    if (superseded.length) {
      await view('spec');
      const marks = await ev(`[...document.querySelectorAll('#wb-rows .wb-row-superseded')].map(n=>[n.dataset.wbId,n.querySelector('.wb-successor')?.textContent||'',!!n.querySelector('.wb-chip-nv')])`);
      assert.deepEqual(marks, superseded.map(r => [r.id, r.superseded.by ? '→ ' + r.superseded.by : '', false]), 'every superseded row is marked with its successor and carries no verdict');
      const one = superseded.find(r => r.superseded.known);
      if (one) {
        await click(await centre(`#wb-rows .wb-row[data-wb-id="${one.id}"] .wb-successor`));
        assert.equal(await ev('productWorkbench.state().requirement'), one.superseded.by, 'the successor button selects the successor row');
      }
      await click(await centre('#wb-filter-superseded'));
      assert.equal(await ev(`[...document.querySelectorAll('#wb-rows .wb-row')].filter(n=>!n.hidden).length`), spec.rows.length - superseded.length, 'the filter hides the superseded rows');
      await click(await centre('#wb-filter-superseded'));
      assert.equal(await ev(`[...document.querySelectorAll('#wb-rows .wb-row')].filter(n=>!n.hidden).length`), spec.rows.length, 'and shows them again');
      assert.ok((await ev(`document.getElementById('wb-headline-superseded').textContent`)).startsWith(String(superseded.length) + ' superseded'), 'the headline says how many rows are not counted');
      checks.push(size.name + ': ' + superseded.length + ' superseded rows marked with their successor, not counted, hidden by the filter');
    }
    const decidedRows = spec.rows.filter(r => r.decided);
    if (decidedRows.length) {
      const drawn = await ev(`[...document.querySelectorAll('#wb-rows .wb-row')].filter(n=>n.querySelector('.wb-row-links .wb-mark')).map(n=>[n.dataset.wbId,n.querySelector('.wb-row-links .wb-mark').textContent])`);
      assert.deepEqual(drawn, decidedRows.map(r => [r.id, r.decided_text]), 'the decided mark of every row is drawn as the build read it');
      checks.push(size.name + ': ' + decidedRows.length + ' rows carry a decided mark');
    }

    // Decisions view: requirement -> decision, decision -> requirements.
    const decisions = blob.decisions, statements = blob.statements;
    if (decisions && decisions.decisions.length) {
      const cards = await ev(`[...document.querySelectorAll('#wb-decisions-content [data-wb-decision]')].map(n=>[n.dataset.wbDecision,n.querySelector('summary .wb-mark').textContent,n.querySelector('.wb-dcount').textContent])`);
      assert.deepEqual(cards, decisions.decisions.map(d => [d.id, d.mark_text, d.rows.length + (d.rows.length === 1 ? ' row' : ' rows')]), 'one card per decision with its status mark and its row count');
      const open = decisions.not_decided ? decisions.not_decided.rows : [];
      assert.deepEqual(await ev(`[...document.querySelectorAll('#wb-decisions-content [data-wb-not-decided]')].map(n=>[n.dataset.wbNotDecided,n.querySelector('.wb-mark').textContent,!!n.closest('[data-wb-decision]')])`),
        open.map(r => [r.item, 'not decided', false]), 'the not-decided items are shown as not decided, never as decision cards');
      const citing = spec.rows.find(r => r.decisions.length);
      if (citing) {
        const target = citing.decisions[0], decision = decisions.decisions.find(d => d.id === target);
        await view('spec');
        await ev(`document.querySelectorAll('[data-wb-decision]').forEach(n=>n.open=false)`); await sleep(100);
        await ev('productWorkbench.selectRequirement(' + JSON.stringify(citing.id) + ',true)');
        const chip = `#wb-rows .wb-row[data-wb-id="${citing.id}"] .wb-dlink`;
        assert.equal(await ev(`document.querySelector(${JSON.stringify(chip)}).textContent`), target, 'the requirement row shows the decision its source.ref names');
        await click(await centre(chip));
        assert.ok(await shown('wb-pane-decisions'), size.name + ': the decision chip opens the Decisions view');
        const card = `#wb-decisions-content [data-wb-decision="${target}"]`;
        assert.equal(await ev(`document.querySelector(${JSON.stringify(card)}).open`), true, 'the decision the requirement cites is open');
        const body = await ev(`(()=>{const n=document.querySelector(${JSON.stringify(card)}),r=n.getBoundingClientRect(),p=document.getElementById('wb-decisions-body').getBoundingClientRect();return {text:n.textContent,rows:[...n.querySelectorAll('.wb-cited [data-wb-requirement]')].map(b=>b.dataset.wbRequirement),inView:r.top>=p.top-1&&r.top<p.bottom,tables:n.querySelectorAll('table').length,scripts:n.querySelectorAll('script,iframe,img,a').length};})()`);
        assert.deepEqual(body.rows, decision.rows, 'the decision lists the requirement rows that cite it');
        assert.ok(body.rows.includes(citing.id) && body.inView, 'the citing row is in that list and the card is in view');
        assert.ok(body.text.includes('Decided: ' + (decision.decided || 'not stated in the record')), 'the card says who decided, as the record does');
        assert.equal(body.tables, decision.blocks.filter(b => b.type === 'table').length, 'the tables of the record are rendered from the file');
        assert.equal(body.scripts, 0, 'the record text is drawn as text, never as markup');
        assert.equal(await ev('productWorkbench.state().link'), null, 'following a link to a decision does not filter the specification');
        if (size.full && target === decisions.decisions[0].id) await shot('3-decisions-first-open');
        // selecting the decision filters the specification to the rows that cite it
        await click(await centre(card + ' .wb-show-rows'));
        assert.ok(await shown('wb-pane-spec'), size.name + ': the specification is shown for the filter');
        const visible = await ev(`[...document.querySelectorAll('#wb-rows .wb-row')].filter(n=>!n.hidden).map(n=>n.dataset.wbId)`);
        assert.deepEqual(visible, decision.rows, 'the specification is filtered to the rows that cite ' + target);
        assert.equal(await ev(`document.getElementById('wb-filter-link-text').textContent`), 'cites ' + target, 'the filter says what it is');
        await click(await centre('#wb-filter-link-clear'));
        assert.equal(await ev(`[...document.querySelectorAll('#wb-rows .wb-row')].filter(n=>!n.hidden).length`), spec.rows.length, 'removing the filter shows every row again');
        // opening a card by hand selects it, which filters; closing it removes the filter
        await view('decisions');
        const other = decisions.decisions.find(d => d.id !== target && d.rows.length) || decision;
        const otherCard = `#wb-decisions-content [data-wb-decision="${other.id}"]`;
        await ev(`document.querySelector(${JSON.stringify(otherCard)}).open=false`); await sleep(100);
        await ev('productWorkbench.selectRequirement(' + JSON.stringify(citing.id) + ',false)');
        await click(await centre(otherCard + ' > summary code')); await sleep(150);
        assert.deepEqual(await ev('productWorkbench.state().link'), {kind: 'decision', id: other.id}, 'selecting a decision card filters the specification to its rows');
        assert.equal(await ev(`[...document.querySelectorAll('#wb-rows .wb-row')].filter(n=>!n.hidden).length`), other.rows.length);
        await click(await centre(otherCard + ' > summary code')); await sleep(150);
        assert.equal(await ev('productWorkbench.state().link'), null, 'closing the card removes its filter');
        checks.push(size.name + ': ' + citing.id + ' -> ' + target + ' opens that decision; the decision lists ' + decision.rows.length + ' rows and filters the specification to them');
        if (size.full && target !== decisions.decisions[0].id) {
          await ev(`document.querySelectorAll('[data-wb-decision]').forEach(n=>n.open=false)`); await sleep(100);
          await ev(`productWorkbench.openDecision(${JSON.stringify(decisions.decisions[0].id)})`); await shot('3-decisions-first-open');
        }
      }
      checks.push(size.name + ': ' + cards.length + ' decision cards, ' + open.length + ' not-decided items shown as not decided');
    } else assert.ok((await ev(`document.getElementById('wb-decisions-content').textContent`)).includes('No decision record is bound.'), 'without a record the Decisions view says so');
    if (statements) {
      const drawn = await ev(`[...document.querySelectorAll('#wb-decisions-content [data-wb-statement]')].map(n=>[n.dataset.wbStatement,[...n.querySelectorAll('.wb-stmt-rows [data-wb-requirement]')].map(b=>b.dataset.wbRequirement)])`);
      assert.deepEqual(drawn, statements.rows.map(s => [s.number, s.rows]), 'every statement is listed with the rows that name it');
      const linked = statements.rows.find(s => s.rows.length);
      if (linked) {
        await view('decisions');
        await click(await centre(`#wb-decisions-content [data-wb-statement="${linked.number}"] .wb-stmt-rows [data-wb-requirement]`));
        assert.equal(await ev('productWorkbench.state().requirement'), linked.rows[0], 'a row chip on a statement selects that requirement');
        assert.ok((await inspectorText()).includes('statement ' + linked.number), 'and the requirement names the statement back');
      }
      checks.push(size.name + ': ' + drawn.length + ' statements listed, ' + statements.rows.filter(s => s.rows.length).length + ' with rows that name them');
    } else assert.ok((await ev(`document.getElementById('wb-decisions-content').textContent`)).includes('No owner statements are bound.'), 'without statements the Decisions view says so');
    await closeInspector();
    assert.ok(await ev(noScroll), size.name + ': the document still does not scroll');
    assert.deepEqual(await ev(overflowing), [], size.name + ': still nothing reaches past the right edge');

    // First questions: a card opens the read-only question in the inspector.
    if (blob.questions && blob.questions.rows.length) {
      await click(await centre('.wb-card'));
      const text = await inspectorText();
      assert.ok(text.includes(blob.questions.rows[0].why) && text.includes('read-only: decisions are recorded in the next step'), 'the question card shows why it matters, read-only');
      assert.ok(await shown('wb-inspector'), size.name + ': the inspector is shown for the question');
      assert.equal(await ev(`document.querySelectorAll('.wb-wait button[data-wb-answer], .wb-wait input').length`), 0, 'no answer controls');
      await closeInspector();
      checks.push(size.name + ': question card opens read-only in the inspector');
    }
    for (const sentence of ['No dates yet. You set them.', 'No cost workbook yet.', 'Chat: not connected in this version.', 'read-only: decisions are recorded in the next step'])
      assert.ok(await ev(`document.body.textContent.includes(${JSON.stringify(sentence)})`), 'empty state: ' + sentence);
    // The chat's empty state says what it will be, and is whole at every size:
    // in the narrow rail the sentence wraps instead of running off the window.
    const chat = await ev(`(()=>{const n=document.querySelector('#wb-chat .wb-empty'),r=n.getBoundingClientRect(),c=document.getElementById('wb-chat').getBoundingClientRect();
      return {text:n.textContent,box:[r.left,r.top,r.right,r.bottom].map(Math.round),region:[c.left,c.top,c.right,c.bottom].map(Math.round),
        inside:r.left>=c.left-1&&r.top>=c.top-1&&r.right<=c.right+1&&r.bottom<=c.bottom+1&&r.bottom<=innerHeight+1&&n.scrollHeight<=n.clientHeight+1&&n.scrollWidth<=n.clientWidth+1};})()`);
    assert.equal(chat.text, "Chat: not connected in this version. The project-lead agent's chat will appear here; assignments can then be dropped into it.", size.name + ': the chat pane says it is not connected and what it will be');
    assert.ok(chat.inside, size.name + ': the chat sentence is not cut: ' + JSON.stringify(chat));
    // A board with a cut-out in its outline: the viewer's own legend sentence is
    // repeated in the board pane's head, where it is read without scrolling.
    const holeKey = await ev(`(()=>{const n=document.getElementById('wb-hole-key'),l=document.getElementById('hole-legend');
      const cutouts=(typeof DATA!=='undefined'&&DATA&&DATA.hole_counts&&DATA.hole_counts.outline_cutouts)||0;
      if(!n)return {cutouts,missing:true};
      const phrase='cut-out in the outline, not a drill',t=n.firstChild,i=n.textContent.indexOf(phrase);let seen=false,box=null;
      if(t&&i>=0){const g=document.createRange();g.setStart(t,i);g.setEnd(t,i+phrase.length);const q=g.getBoundingClientRect(),r=n.getBoundingClientRect();
        box=[q.left,q.right,r.left,r.right,r.top,r.bottom].map(Math.round);
        seen=q.width>0&&q.left>=r.left-1&&q.right<=r.right+1&&r.top>=0&&r.bottom<=innerHeight&&r.right<=innerWidth;}
      return {cutouts,hidden:n.hidden,text:n.textContent,legend:l?l.textContent:null,seen,box};})()`);
    if (holeKey.cutouts) {
      assert.ok(!holeKey.missing && !holeKey.hidden, size.name + ': the hole legend is repeated in the board pane head');
      assert.equal(holeKey.text, holeKey.legend, size.name + ': it is the legend sentence of the viewer itself');
      assert.ok(holeKey.seen, size.name + ': "cut-out in the outline, not a drill" is read without scrolling: ' + JSON.stringify(holeKey));
      checks.push(size.name + ': the board pane head says a cut-out in the outline is not a drill (' + holeKey.cutouts + ')');
    } else {
      assert.ok(holeKey.missing || holeKey.hidden, size.name + ': no hole legend in the pane head for a board without a cut-out');
    }
    await until(`/^[0-9a-f]{12}$/.test(document.getElementById('wb-hash-page').textContent)`, 'the page hash from the server');
    for (const id of ['wb-hash-board', 'wb-hash-schematic', 'wb-hash-spec', 'wb-hash-review'])
      assert.match(await ev(`document.getElementById(${JSON.stringify(id)}).title`), /^[0-9a-f]{64}$/, 'status bar hash: ' + id);

    // Both sides in 3D, through the page's own 2D/3D control and the viewer's views.
    if (size.full && await ev('!!document.getElementById("views3d-live")')) {
      await ev('window.reviewComponentSelection.clear()');
      await click(await centre('[data-wb-go="3d"]'));
      assert.ok(await shown('wb-pane-board'), size.name + ': the 3D control shows the board pane');
      assert.equal(await ev('boardView.mode()'), '3d', 'the page\'s 3D control switches the board viewer to 3D');
      await until('!!(window.board3D&&window.board3D.ready)', 'the 3D model');
      await sleep(1200);
      // which side a part is on is the board data's statement; the 3D record says whether it carries a model
      const rows3d = (await ev(`BOARD3D_DATA.rows.filter(r=>!r.feature_kind).map(r=>({reference:r.reference,status:r.status}))`))
        .map(r => ({...r, side: sides.bottom.includes(r.reference) ? 'bottom' : sides.top.includes(r.reference) ? 'top' : null}));
      const expectedBottom = rows3d.filter(r => r.side === 'bottom' && r.status === 'modelled').length;
      const scene = name => ev(`(()=>{const c=board3D.camera,t=board3D.controls.target,host=document.getElementById('views3d-canvas').getBoundingClientRect(),pane=document.getElementById('wb-board-body').getBoundingClientRect();
        c.updateMatrixWorld(true);const groups=board3D.groups().map(g=>{const box=new THREE.Box3().setFromObject(g),p=box.getCenter(new THREE.Vector3()).project(c);return {name:g.name,visible:g.visible,inFrame:Math.abs(p.x)<=1&&Math.abs(p.y)<=1&&p.z<1,centreY:box.getCenter(new THREE.Vector3()).y};});
        const all=new THREE.Box3();for(const g of board3D.boardGroups())all.expandByObject(g);const xs=[],ys=[];
        for(const x of [all.min.x,all.max.x])for(const y of [all.min.y,all.max.y])for(const z of [all.min.z,all.max.z]){const p=new THREE.Vector3(x,y,z).project(c);xs.push(p.x);ys.push(p.y);}
        return {face:document.getElementById('board3d-face').textContent,below:c.position.y<t.y,groups,boardY:(all.min.y+all.max.y)/2,span:[Math.max(...xs)-Math.min(...xs),Math.max(...ys)-Math.min(...ys)].map(v=>v/2),
          canvas:{w:host.width,h:host.height,inside:host.left>=pane.left-1&&host.right<=pane.right+1&&host.bottom<=pane.bottom+1},active:document.querySelector('#views3d-live-buttons [data-v3dlive].active')?.dataset.v3dlive||null};})()`);
      for (const name of ['top', 'bottom']) {
        await click(await centre(`#views3d-live-buttons [data-v3dlive="${name}"]`)); await sleep(700);
        const state = await scene(name);
        assert.equal(state.face, 'Viewing ' + name, size.name + ': the 3D ' + name + ' view looks at the ' + name + ' side');
        assert.equal(state.below, name === 'bottom', size.name + ': the camera is on the ' + name + ' side of the board');
        assert.ok(state.canvas.w > 400 && state.canvas.h > 150 && state.canvas.inside, size.name + ': the 3D view is inside the board pane: ' + JSON.stringify(state.canvas));
        assert.ok(Math.max(...state.span) > 0.8 && Math.max(...state.span) <= 1.001, size.name + ': the 3D ' + name + ' view frames the board to the pane (share of the frame ' + state.span.map(v => v.toFixed(2)).join(' x ') + ')');
        const modelled = rows3d.filter(r => r.side === name && r.status === 'modelled').map(r => r.reference);
        if (name === 'bottom' && sides.bottom.length && models.check)
          assert.equal(expectedBottom, sides.bottom.filter(r => models.parts[r] && models.parts[r].check).length, 'the 3D record and the model check agree on which bottom-side parts carry a model');
        for (const reference of modelled) {
          const group = state.groups.find(g => g.name === reference);
          assert.ok(group && group.visible && group.inFrame, size.name + ': the ' + name + '-side model of ' + reference + ' is in the 3D scene and in the frame');
          assert.equal(group.centreY < state.boardY, name === 'bottom', size.name + ': the model of ' + reference + ' sits on the ' + name + ' side of the board body');
        }
        await shot(name === 'top' ? '6-board-3d-top' : '7-board-3d-bottom');
        checks.push(size.name + ': 3D ' + name + ' view frames the board (' + state.span.map(v => Math.round(v * 100) + '%').join(' x ') + ' of the frame) with ' + modelled.length + ' modelled ' + name + '-side parts (' + modelled.join(', ') + ')');
      }
      const bottomModelled = rows3d.find(r => r.side === 'bottom' && r.status === 'modelled');
      if (bottomModelled) {
        await ev(`window.reviewComponentSelection.set([${JSON.stringify(bottomModelled.reference)}],{source:'probe',focus:false})`); await sleep(300);
        assert.deepEqual(await ev('[...board3D.selectedRefs]'), [bottomModelled.reference], 'the 3D view takes the selection of a bottom-side part');
        await ev('window.reviewComponentSelection.clear()');
      }
      await click(await centre('#board-view-2d'));
      assert.equal(await ev('boardView.mode()'), '2d', 'the viewer\'s own 2D button returns to 2D');
      await closeInspector();
    }
    assert.deepEqual(exceptions, [], size.name + ': no page exception');
  }
  // The short name answers like /workbench.
  const origin = new URL(url).origin;
  const answers = await ev(`Promise.all(['/epdp','/workbench'].map(p=>fetch(${JSON.stringify(origin)}+p).then(r=>[r.status,new URL(r.url).pathname])))`);
  assert.equal(answers[0][0], 200); assert.deepEqual(answers[0], answers[1], '/epdp answers like /workbench');
  checks.push('/epdp and /workbench both lead to ' + answers[0][1].split('/').pop());
  // The review page beside it: linked both ways, and its own selection still works.
  exceptions.length = 0;
  const back = await ev(`document.querySelector('#review-navigation a[href="review.html"]').href`);
  await send('Page.navigate', {url: back});
  await until(`typeof DATA!=='undefined'&&!!window.reviewComponentSelection&&document.readyState==='complete'`, 'the review page');
  await sleep(800);
  assert.equal(await ev(`document.querySelectorAll('a[href="workbench.html"]').length`), 1, 'the review page links the workbench once');
  assert.equal(await ev(`document.querySelector('a[href="workbench.html"]').textContent`), 'EPDP', 'and calls it EPDP');
  assert.equal(await ev(`!!document.getElementById('wb-app')`), false, 'the review page carries no workbench shell');
  assert.equal(await ev('typeof window.BOARD3D_OPTIONS'), 'undefined', 'the review page does not ask for the pane fit of the 3D view');
  const reviewPart = await ev('DATA.components[0].reference');
  await ev(`window.reviewComponentSelection.set([${JSON.stringify(reviewPart)}],{source:'probe',focus:true})`);
  assert.equal(await ev('selected'), reviewPart, 'review page: the board viewer takes the selection');
  assert.ok(await ev(`document.querySelectorAll('#selection [data-component-reference]').length>0`), 'review page: the selection outline is drawn');
  await ev('window.reviewComponentSelection.clear()');
  assert.deepEqual(exceptions, [], 'review page: no page exception');
  checks.push('review page: links the page as EPDP, selection of ' + reviewPart + ' works, no page exception');
} catch (error) { failed = error; }
finally { chrome.kill('SIGKILL'); }
for (const line of checks) console.log('ok  ' + line);
for (const file of shots) console.log('shot ' + file);
if (failed) { console.error('FAILED: ' + (failed.stack || failed)); process.exit(1); }
console.log('workbench probe passed');
process.exit(0);

// Drive the served schematic panel in an isolated browser; never touches user notes.
// node tests/browser/probe_schematic_review.mjs <loopback-url> <output-directory> [detail-reference]
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';

const [url,folderArg,referenceArg]=process.argv.slice(2).filter(arg=>!arg.startsWith('--'));
assert.ok(url?.startsWith('http://127.0.0.1:'));
const folder=path.resolve(folderArg||'.tools/schematic-browser');fs.mkdirSync(folder,{recursive:true});
const profile=fs.mkdtempSync(path.join(folder,'profile-'));
const chrome=spawn(process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',
 ['--headless=new','--disable-gpu','--no-first-run','--disable-background-networking',
  '--window-size=1600,1100','--remote-debugging-port=0',`--user-data-dir=${profile}`,'about:blank'],
 {windowsHide:true,stdio:'ignore'});
const sleep=ms=>new Promise(r=>setTimeout(r,ms));let socket;
try{
 const active=path.join(profile,'DevToolsActivePort');
 for(let i=0;i<200&&!fs.existsSync(active);i++)await sleep(50);
 assert.ok(fs.existsSync(active),'Chrome started');
 const port=fs.readFileSync(active,'utf8').split('\n')[0];
 const pages=await(await fetch(`http://127.0.0.1:${port}/json/list`)).json();
 socket=new WebSocket(pages.find(p=>p.type==='page').webSocketDebuggerUrl);
 await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});
 let seq=0;const pending=new Map(),errors=[];
 const send=(method,params={})=>new Promise((resolve,reject)=>{
  const id=++seq,t=setTimeout(()=>reject(Error('CDP timeout '+method)),15000);
  pending.set(id,{resolve,reject,t});socket.send(JSON.stringify({id,method,params}));
 });
 socket.onmessage=event=>{const m=JSON.parse(event.data);if(m.id){const p=pending.get(m.id);if(p){clearTimeout(p.t);pending.delete(m.id);m.error?p.reject(m.error):p.resolve(m.result);}}
  else if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails);};
 const ev=async expression=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;};
 const until=async(expression)=>{for(let i=0;i<200;i++){
  try{if(await ev(expression))return;}catch(error){if(!/Inspected target navigated|Cannot find context|Execution context was destroyed/.test(error.message||''))throw error;}
  await sleep(50);
 }throw Error('Not ready: '+expression);};
 const reload=async()=>{
  await ev(`document.documentElement.dataset.probeReload='pending'`);
  await send('Page.reload');
  await until(`document.documentElement?.dataset.probeReload!=='pending'&&document.readyState==='complete'&&!!document.querySelector('#sch-canvas path')`);
 };
 await send('Runtime.enable');await send('Page.enable');
 await send('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:folder});
 await send('Page.navigate',{url});
 await until(`document.readyState==='complete'&&!!document.querySelector('#sch-canvas path')`);
 const binding=await ev(`JSON.parse(document.getElementById('schematic-review-data').textContent)`);
 const workspace=await ev(`!!window.SCHEMATIC_WORKSPACE`);
 assert.equal(await ev(`document.querySelectorAll('#sch-sheet option').length`),binding.sheets.length);
 const readTheme=()=>ev(`(()=>{const root=document.getElementById('sch-canvas'),style=e=>getComputedStyle(e);return {
  page:document.documentElement.dataset.theme,checked:document.getElementById('sch-dark').checked,background:style(root).backgroundColor,
  paper:style(root.querySelector('[data-paper]')).fill,text:style(root.querySelector('[data-artwork] text')).fill,
  wire:style(root.querySelector('[data-sch-stroke="#009600"]')).stroke,
  symbol:style(root.querySelector('[data-sch-stroke="#840000"]')).stroke,
  symbolFill:root.querySelector('[data-sch-fill="#ffffc2"]')?style(root.querySelector('[data-sch-fill="#ffffc2"]')).fill:null,
  miniature:style(document.querySelector('#sch-overview [data-paper]')).fill,
  filter:style(root.querySelector('[data-artwork]')).filter};})()`);
 const theme=await readTheme();
 assert.equal(theme.page,'dark');assert.equal(theme.checked,true);assert.equal(theme.background,'rgb(13, 17, 23)');
 assert.equal(theme.paper,theme.background);assert.equal(theme.miniature,theme.background);
 assert.equal(theme.text,'rgb(230, 237, 243)');assert.equal(theme.wire,'rgb(63, 185, 80)');
 assert.equal(theme.symbol,'rgb(255, 123, 114)');assert.equal(theme.filter,'none');
 if(theme.symbolFill!==null)assert.equal(theme.symbolFill,'rgb(32, 42, 54)','filled symbols retain dark-theme text contrast');
 const themeView=await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`);
 await ev(`localStorage.setItem('kfr-schematic-theme-v1','dark');document.getElementById('theme-toggle').click()`);
 await until(`document.getElementById('sch-stage').dataset.dark==='false'`);
 const light=await readTheme();assert.equal(light.page,'light');assert.equal(light.checked,false);assert.equal(light.background,'rgb(255, 255, 255)');
 assert.equal(light.wire,'rgb(0, 150, 0)');assert.equal(light.symbol,'rgb(132, 0, 0)');
 assert.equal(light.text,'rgb(32, 37, 44)');assert.equal(light.miniature,light.paper);
 if(light.symbolFill!==null)assert.equal(light.symbolFill,'rgb(255, 255, 194)','light mode restores original symbol fill');
 assert.equal(await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),themeView,'theme change preserves the view');
 const lightShot=await send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(folder,'schematic-light.png'),Buffer.from(lightShot.data,'base64'));
 await reload();assert.deepEqual(await readTheme(),light,'saved page light mode overrides stale drawing-only dark mode');
 await ev(`document.getElementById('theme-toggle').click()`);
 await until(`document.getElementById('sch-stage').dataset.dark==='true'`);
 assert.deepEqual(await readTheme(),theme,'page dark switch updates the drawing and overview');
 await ev(`document.getElementById('sch-dark').click()`);
 assert.deepEqual(await readTheme(),light,'schematic checkbox updates the page too');
 await ev(`document.getElementById('sch-dark').click()`);
 await reload();
 assert.deepEqual(await readTheme(),theme,'dark choice persists with matching drawing and overview colors');
 const startupView=await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`);
 assert.equal(await ev(`document.getElementById('sch-read').getAttribute('aria-pressed')`),'false','reload starts with the whole sheet fitted');
 await ev(`document.getElementById('sch-fit').click()`);
 assert.equal(await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),startupView,'startup matches Whole sheet');
 await ev(`document.getElementById('sch-in').click();document.getElementById('sch-canvas').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight'}))`);
 assert.notEqual(await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),startupView);
 await reload();
 assert.equal(await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),startupView,'reload resets zoom and pan to the fitted sheet');
 await ev(`document.getElementById('sch-read').click()`);
 const readability=await ev(`(()=>{const c=document.getElementById('sch-canvas'),r=c.getBoundingClientRect(),m=c.getScreenCTM();const sizes=[...c.querySelectorAll('[data-artwork] text')].map(t=>parseFloat(t.getAttribute('font-size'))*Math.abs(m.a));return {smallestTextPx:Math.min(...sizes),canvasWidth:r.width,canvasHeight:r.height,readMode:document.getElementById('sch-read').getAttribute('aria-pressed')};})()`);
 assert.ok(readability.smallestTextPx>=15.5,'Read labels must provide readable label sizing');
 assert.equal(readability.readMode,'true');
 await ev(`document.getElementById('sch-fit').click()`);
 const box=await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`);
 const artwork=await ev(`(()=>{const svg=document.getElementById('sch-canvas'),a=svg.querySelector('[data-artwork]').getBBox(),b=svg.viewBox.baseVal;return {fits:a.x>=b.x&&a.y>=b.y&&a.x+a.width<=b.x+b.width&&a.y+a.height<=b.y+b.height,visibleWires:[...svg.querySelectorAll('[data-sch-stroke="#009600"] path')].filter(p=>parseFloat(getComputedStyle(p).strokeWidth)>.01).length};})()`);
 assert.ok(artwork.fits,'all artwork fits initial view');
 if(binding.display_changes?.length)assert.ok(artwork.visibleWires>0,'wire strokes visible with plot defaults');
 await ev(`document.getElementById('sch-in').click()`);
 assert.notEqual(await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),box);
 await ev(`document.getElementById('sch-fit').click()`);
 assert.equal(await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),box);
 const target=await ev(`(()=>{const options=[...document.getElementById('sch-jump').options].filter(o=>o.value!=='');const requested=${JSON.stringify(referenceArg||null)};return (requested?options.find(o=>o.textContent===requested):(options.find(o=>/^U[0-9]/.test(o.textContent))||options[0]))?.textContent;})()`);
 assert.ok(target,'component navigation has real schematic references');
 await ev(`document.getElementById('sch-search').value=${JSON.stringify(target)};document.getElementById('sch-search').dispatchEvent(new Event('input'));document.querySelector('#sch-results button').click()`);
 assert.ok((await ev(`document.getElementById('sch-selected-text').textContent`)).includes(target));
 assert.notEqual(await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),box,'search navigates');
 assert.equal(await ev(`document.querySelectorAll('#sch-canvas [data-highlight]').length`),1);
 await ev(`document.getElementById('sch-expand').click()`);
 assert.equal(await ev(`document.getElementById('sch-expand').getAttribute('aria-pressed')`),'true');
 await ev(`document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))`);
 assert.equal(await ev(`document.getElementById('sch-expand').getAttribute('aria-pressed')`),'false');
 await ev(`document.getElementById('sch-dark').click();document.getElementById('sch-clear-text').click()`);
 assert.equal(await ev(`getComputedStyle(document.querySelector('#sch-canvas [data-artwork] .stroked-text')).display`),'inline');
 await ev(`document.getElementById('sch-dark').click();document.getElementById('sch-clear-text').click()`);
 assert.equal(await ev(`getComputedStyle(document.querySelector('#sch-canvas [data-artwork] .stroked-text')).display`),'none');
 if(binding.sheets.length>1){
  await ev(`document.getElementById('sch-in').click();document.getElementById('sch-canvas').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight'}))`);
  const firstView=await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`);
  await ev(`document.getElementById('sch-sheet').value='1';document.getElementById('sch-sheet').dispatchEvent(new Event('change'))`);
  assert.equal(await ev(`document.getElementById('sch-sheet').value`),'1');
  await ev(`document.getElementById('sch-out').click();document.getElementById('sch-canvas').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown'}))`);
  const secondView=await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`);
  await ev(`document.getElementById('sch-sheet').value='0';document.getElementById('sch-sheet').dispatchEvent(new Event('change'))`);
  assert.equal(await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),firstView,'returning to the first sheet restores its zoom and pan');
  await ev(`document.getElementById('sch-sheet').value='1';document.getElementById('sch-sheet').dispatchEvent(new Event('change'))`);
  assert.equal(await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),secondView,'the second sheet retains an independent viewport');
  await ev(`document.getElementById('sch-fit').click()`);
  const fittedView=await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`);
  await ev(`document.getElementById('sch-sheet').value='0';document.getElementById('sch-sheet').dispatchEvent(new Event('change'));document.getElementById('sch-sheet').value='1';document.getElementById('sch-sheet').dispatchEvent(new Event('change'))`);
  assert.equal(await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),fittedView,'latest fit action replaces the saved viewport');
  assert.equal(await ev(`document.getElementById('sch-read').getAttribute('aria-pressed')`),'false','overview mode is restored with its viewport');
  await ev(`document.getElementById('sch-sheet').value='0';document.getElementById('sch-sheet').dispatchEvent(new Event('change'))`);
 }
 // The component jump and search are separate controls: both must navigate.
 await ev(`(()=>{const s=document.getElementById('sch-jump');s.value=[...s.options].find(o=>o.textContent===${JSON.stringify(target)}).value;s.dispatchEvent(new Event('change'));})()`);
 assert.equal(await ev(`document.getElementById('sch-selected-text').textContent`),target);
 await ev(`document.getElementById('sch-canvas').scrollIntoView({block:'center'})`);
 await ev(`document.getElementById('sch-fit').click()`);
 const bounds=await ev(`(()=>{const b=document.getElementById('sch-canvas').getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()`);
 await send('Input.dispatchMouseEvent',{type:'mousePressed',...bounds,button:'left',clickCount:1});
 await send('Input.dispatchMouseEvent',{type:'mouseMoved',x:bounds.x+60,y:bounds.y+20,button:'left'});
 await send('Input.dispatchMouseEvent',{type:'mouseReleased',x:bounds.x+60,y:bounds.y+20,button:'left',clickCount:1});
 assert.notEqual(await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),box,'pan changes view');
 await ev(`document.getElementById('sch-fit').click();document.getElementById('sch-mark').click()`);
 await send('Input.dispatchMouseEvent',{type:'mousePressed',...bounds,button:'left',clickCount:1});
 await send('Input.dispatchMouseEvent',{type:'mouseReleased',...bounds,button:'left',clickCount:1});
 await ev(`document.getElementById('sch-note').value='Browser verification note';document.getElementById('sch-save').click()`);
 assert.equal(await ev(`document.querySelectorAll('#sch-notes li').length`),1);
 assert.equal(await ev(`document.querySelectorAll('#sch-canvas [data-notes] circle').length`),1);
 await reload();await until(`document.querySelectorAll('#sch-notes li').length===1`);
 await ev(`document.getElementById('sch-export').click()`);
 const exported=path.join(folder,'schematic-notes-'+binding.revision.slice(0,12)+'.json');
 for(let i=0;i<200&&!fs.existsSync(exported);i++)await sleep(50);
 const notes=JSON.parse(fs.readFileSync(exported,'utf8'));
 assert.equal(notes.revision,binding.revision);assert.equal(notes.schematic_sha256,binding.schematic_sha256);
 assert.equal(notes.notes[0].text,'Browser verification note');
 // Clear only this isolated profile's test note before capturing the handoff view.
 await ev(`localStorage.removeItem('schematic-notes-v1:'+${JSON.stringify(binding.revision)})`);
 await reload();
 await ev(`window.scrollTo(0,0)`);
 assert.equal(await ev(`document.querySelectorAll('#sch-notes li').length`),0);
 if(workspace){
  const {probeWorkspace}=await import('./probe_schematic_workspace.mjs');
  await probeWorkspace({ev,until,reload,send,folder,taskActions:process.argv.includes('--task-actions')});
 }else assert.ok(await ev(`!!document.getElementById('finding-panel')&&!!document.getElementById('prep-component-review')&&!!document.getElementById('release-checklist')`));
 if(process.argv.includes('--component-selection')){
  const {probeComponentSelection}=await import('./probe_component_selection.mjs');
  await probeComponentSelection({ev,until,send,folder,port});
 }
 if(process.argv.includes('--component-hit-check')){
  const {probeComponentHits}=await import('./probe_component_hits.mjs');
  await probeComponentHits({ev,send,folder});
 }
 if(process.argv.includes('--wide-layout')){
  const {probeReviewLayout}=await import('./probe_review_layout.mjs');
  await probeReviewLayout({ev,until,send,folder});
 }
 assert.deepEqual(errors,[]);
 const shot=await send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(folder,'schematic-review.png'),Buffer.from(shot.data,'base64'));
 await ev(`document.getElementById('sch-search').value=${JSON.stringify(target)};document.getElementById('sch-search').dispatchEvent(new Event('input'));document.querySelector('#sch-results button').click();document.getElementById('schematic-review').scrollIntoView()`);
 const detail=await send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(folder,'schematic-detail.png'),Buffer.from(detail.data,'base64'));
 if(process.argv.includes('--connection-check')){
  await ev(`document.getElementById('sch-search').value='EP';document.getElementById('sch-search').dispatchEvent(new Event('input'))`);
  assert.ok(await ev(`document.querySelectorAll('#sch-results button').length>=2`),'both exposed-pad labels are visible in the engine artwork');
  await ev(`document.querySelector('#sch-results button').click()`);
  const connection=await send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(folder,'schematic-pad-connection.png'),Buffer.from(connection.data,'base64'));
 }
 // Miniature navigation must move the main viewport, not merely draw a rectangle.
 const previous=await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`);
 await ev(`(()=>{const o=document.getElementById('sch-overview'),r=o.getBoundingClientRect();o.dispatchEvent(new PointerEvent('pointerdown',{clientX:r.left+r.width*.7,clientY:r.top+r.height*.7,button:0,bubbles:true}));})()`);
 assert.notEqual(await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),previous);
 const html=await(await fetch(url)).text();
 const report={status:'passed',workspace,page_sha256:createHash('sha256').update(html).digest('hex'),revision:binding.revision,sheets:binding.sheets.length,
  theme,readability,artwork,detailReference:target,checks:['page and schematic theme controls stay synchronized','saved light mode overrides stale drawing preference','theme switch preserves viewport','explicit dark palette in drawing and overview','light and dark preferences persist across reloads','whole-sheet fit on reload','readable label zoom on demand','independent per-sheet zoom and pan','search navigates and displays full text','component jump','expand and Escape','drawing contrast and text toggle','overview navigation','engine artwork rendered','complete artwork bounds','visible wires','sheet selection','zoom and fit','drag pan','located note','note persistence after reload','exported note binding','existing panels retained','no browser exceptions'],errors};
 fs.writeFileSync(path.join(folder,'browser-check.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2));
}finally{socket?.close();chrome.kill('SIGKILL');}

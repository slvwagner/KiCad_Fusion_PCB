// Exercise shared review styling and paired layout at actual CSS viewport widths.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

export async function probeReviewLayout({ev,until,send,folder}){
 const geometry=()=>ev(`(()=>{const rect=id=>{const r=document.getElementById(id).getBoundingClientRect();return {x:r.x,y:r.y,right:r.right,bottom:r.bottom,width:r.width,height:r.height};};return {schematic:rect('schematic-review'),board:rect('board-view'),drawing:rect('sch-canvas'),pcb:rect('board'),pageWidth:document.documentElement.clientWidth,scrollWidth:document.documentElement.scrollWidth};})()`);
 const resize=async width=>{
  await send('Emulation.setDeviceMetricsOverride',{width,height:1200,deviceScaleFactor:1,mobile:false});
  await ev('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))');
 };
 const records=[];
 await ev(`boardView.set('2d');if(document.documentElement.dataset.theme!=='dark')document.getElementById('theme-toggle').click()`);
 for(const width of [1920,2560]){
  await resize(width);
  await until(`(()=>{const a=document.getElementById('schematic-review').getBoundingClientRect(),b=document.getElementById('board-view').getBoundingClientRect();return Math.abs(a.y-b.y)<2&&a.right<=b.x;})()`);
  const g=await geometry();assert.ok(g.drawing.width>=300&&g.pcb.width>=320,'both renderers retain usable width');
  assert.ok(g.scrollWidth<=g.pageWidth+1,'wide layout does not overflow horizontally');records.push({width,...g});
 }
 assert.equal(await ev('getComputedStyle(document.body).backgroundColor'),'rgb(17, 24, 32)','shared dark reference skin');
 const sidebar=await ev(`document.getElementById('display-sidebar').getBoundingClientRect().width`);
 await ev(`document.getElementById('review-resize-left').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}))`);
 assert.ok(await ev(`document.getElementById('display-sidebar').getBoundingClientRect().width>${sidebar}`),'board sidebar remains resizable beside schematic');
 await ev(`document.getElementById('review-resize-left').dispatchEvent(new MouseEvent('dblclick'))`);
 await ev(`(()=>{const e=document.getElementById('design-review'),h=document.getElementById('review-header').getBoundingClientRect().height;window.scrollTo(0,Math.max(0,scrollY+e.getBoundingClientRect().top-h-12));})()`);
 const hit=await ev(`(()=>{const e=document.getElementById('xray'),r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;return {x,y,checked:e.checked,visible:document.elementFromPoint(x,y)===e};})()`);
 assert.ok(hit.visible,'X-ray remains unobscured');
 await send('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,x:hit.x,y:hit.y});
 await send('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,x:hit.x,y:hit.y});
 assert.equal(await ev(`document.getElementById('xray').checked`),!hit.checked,'X-ray responds to a real pointer click');
 await ev(`document.getElementById('xray').click()`);
 await ev(`document.getElementById('sch-fit').click()`);
 const shot=async name=>{const r=await send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(folder,name),Buffer.from(r.data,'base64'));};
 await shot('paired-review-dark.png');
 await ev(`document.getElementById('theme-toggle').click()`);
 await until(`document.getElementById('sch-stage').dataset.dark==='false'`);
 assert.equal(await ev('getComputedStyle(document.body).backgroundColor'),'rgb(255, 255, 255)','shared light reference skin');
 assert.equal(await ev(`getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()`),'#175c96','reference light tokens override the previous skin');
 assert.equal(await ev(`getComputedStyle(document.getElementById('finding-search')).backgroundColor`),'rgb(255, 255, 255)','board inputs follow the light skin');
 await shot('paired-review-light.png');
 await ev(`document.getElementById('theme-toggle').click();document.getElementById('sch-expand').click()`);
 const expanded=await ev(`(()=>{const e=document.getElementById('schematic-review');return {width:e.getBoundingClientRect().width,available:document.documentElement.clientWidth,position:getComputedStyle(e).position};})()`);
 assert.equal(expanded.position,'fixed');
 assert.ok(expanded.width>=expanded.available-2,'Expand covers the available viewport: '+JSON.stringify(expanded));
 await ev(`document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))`);
 for(const width of [1600,900]){
  await resize(width);
  const g=await geometry();assert.ok(g.board.y>=g.schematic.bottom-1,'narrow windows stack schematic above board');records.push({width,...g});
 }
 await resize(1600);
 fs.writeFileSync(path.join(folder,'paired-layout-check.json'),JSON.stringify({status:'passed',records,checks:['shared dark/light skin','paired panes at wide widths','stacked panes at normal widths','sidebar resizing','unobscured clickable X-ray','full-window schematic expansion']},null,2));
}

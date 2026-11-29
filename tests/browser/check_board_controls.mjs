// Use real pointer input: calling .click() bypasses overlapping toolbar defects.
import assert from 'node:assert/strict';

export async function checkBoardControls({send,ev}){
 // Section anchors must clear the measured sticky header, without changing board framing.
 const anchor=await ev(`!!document.querySelector('#review-navigation a[href="#board-view"]')`);
 if(anchor){
  const before=await ev('view.slice()');
  await ev(`document.querySelector('#review-navigation a[href="#board-view"]').click()`);
  await ev(`new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))).then(()=>true)`);
  const geometry=await ev(`(()=>{const h=document.getElementById('review-header').getBoundingClientRect(),b=document.getElementById('board-view').getBoundingClientRect();return {headerBottom:h.bottom,boardTop:b.top};})()`);
  assert.ok(geometry.boardTop>=geometry.headerBottom,'Board review section must clear the header: '+JSON.stringify(geometry));
  assert.deepEqual(await ev('view.slice()'),before,'section navigation preserves board zoom and pan');
 }
 await ev(`document.getElementById('board-face-controls').scrollIntoView({block:'center'})`);
 await ev(`new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))).then(()=>true)`);
 const click=async(id,fraction=.5)=>{
  const point=await ev(`(()=>{const r=document.getElementById(${JSON.stringify(id)}).getBoundingClientRect();return {x:r.left+r.width*${fraction},y:r.top+r.height/2};})()`);
  await send('Input.dispatchMouseEvent',{type:'mouseMoved',...point});
  await send('Input.dispatchMouseEvent',{type:'mousePressed',...point,button:'left',clickCount:1});
  await send('Input.dispatchMouseEvent',{type:'mouseReleased',...point,button:'left',clickCount:1});
 };
 const checked=()=>ev(`document.getElementById('xray').checked`),initial=await checked();
 await click('xray');assert.equal(await checked(),!initial,'mouse click must reach the X-ray checkbox');
 await click('xray');assert.equal(await checked(),initial,'second mouse click restores X-ray');
 assert.equal(await ev(`document.querySelectorAll('#board-face-controls').length`),1,'exactly one live toolbar');
 const before=await ev(`document.getElementById('opacity').value`);await click('opacity',.85);
 const after=await ev(`document.getElementById('opacity').value`);assert.notEqual(after,before,'opacity slider responds to pointer');
 if(initial)assert.equal(await ev(`Number(projection.querySelector('[data-face="'+(side==='top'?'bottom':'top')+'"]').style.opacity)`),Number(after)/100);
 const sideBefore=await ev(`side`);await click(sideBefore==='top'?'bottom':'top');
 assert.notEqual(await ev(`side`),sideBefore,'face switch responds to pointer');await click(sideBefore);
 await click('reset');const fit=await ev(`view.slice()`);await click('zoom-in');
 assert.ok((await ev(`view[2]`))<fit[2],'zoom button responds to pointer');
 await click('reset');assert.deepEqual(await ev(`view.slice()`),fit,'fit restores view');
 const open=await ev(`document.getElementById('display-toggle').getAttribute('aria-expanded')`);
 await click('display-toggle');assert.notEqual(await ev(`document.getElementById('display-toggle').getAttribute('aria-expanded')`),open);
 await click('display-toggle');
 // Keepouts have their own overlay; selecting all pours must not select it.
 if(await ev(`(DATA.keepouts||[]).length>0`)){
  await ev(`selectAllPours(true);visible.set('keepouts',false);updateLayers()`);
  assert.equal(await ev(`projection.querySelector('[data-layer="keepouts"]').style.display`),'none');
  await ev(`document.querySelector('input[data-layer="keepouts"]').click()`);
  assert.equal(await ev(`projection.querySelector('[data-layer="keepouts"]').style.display`),'');
  assert.equal(await ev(`projection.querySelectorAll('[data-keepout-id]').length`),await ev(`DATA.keepouts.length`));
  await ev(`selectAllPours(false);document.querySelector('input[data-layer="keepouts"]').click()`);
 }
 // Restore this isolated browser's display preference for subsequent probes.
 await ev(`document.getElementById('opacity').value=${JSON.stringify(before)};document.getElementById('opacity').dispatchEvent(new Event('input'))`);
 return {toolbarCount:1,xrayMouseClicks:true,opacityMouseClick:true,faceMouseClicks:true,zoomAndFitMouseClicks:true,displayPanelMouseClicks:true};
}

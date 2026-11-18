// Compare actual pointer hover and click geometry across faces and display layers.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

export async function probeComponentHits({ev,send,folder}){
 const parts=await ev('DATA.components');
 const extendsPads=c=>c.selection_bounds.some((v,i)=>i<2?v<c.bounds[i]-.1:v>c.bounds[i]+.1);
 const targets=[parts.find(c=>c.selection_source==='step_body_projection'&&extendsPads(c)),parts.find(c=>c.side==='bottom'&&c.selection_source==='footprint_body'&&extendsPads(c))];
 assert.ok(targets.every(Boolean),'STEP-backed and native bottom outlines extend beyond the pad-only extent');
 const checks=[],samples=[];
 const move=async p=>{await send('Input.dispatchMouseEvent',{type:'mouseMoved',x:p.x+.1,y:p.y});await send('Input.dispatchMouseEvent',{type:'mouseMoved',...p});};
 const point=async xy=>ev(`(()=>{const p=new DOMPoint(...${JSON.stringify(xy)}).matrixTransform(projection.getScreenCTM());return {x:p.x,y:p.y};})()`);
 const hit=async xy=>ev(`(()=>{const p=new DOMPoint(...${JSON.stringify(xy)}).matrixTransform(projection.getScreenCTM());return document.elementFromPoint(p.x,p.y)?.closest('.hit[data-ref]')?.dataset.ref||null;})()`);
 await ev(`boardView.set('2d');document.getElementById('xray').checked=true;updateLayers()`);
 for(const component of targets){
  const ref=JSON.stringify(component.reference);
  await ev(`choose(${ref});reviewComponentSelection.clear();document.getElementById('board').scrollIntoView({block:'center'})`);
  // Find a genuine hit outside the old pad rectangle that is not covered by
  // another component on the opposite face. This is measured in both views.
  const b=component.selection_bounds,pad=component.bounds;let xy=null;
  for(const fx of [.05,.95,.15,.85,.25,.75,.5]){
   for(const fy of [.05,.95,.15,.85,.25,.75,.5]){
    const candidate=[b[0]+(b[2]-b[0])*fx,b[1]+(b[3]-b[1])*fy];
    if(candidate[0]>=pad[0]&&candidate[0]<=pad[2]&&candidate[1]>=pad[1]&&candidate[1]<=pad[3])continue;
    await ev(`show('top',true)`);if(await hit(candidate)!==component.reference)continue;
    await ev(`show('bottom',true)`);if(await hit(candidate)!==component.reference)continue;
    xy=candidate;break;
   }if(xy)break;
  }
  assert.ok(xy,'full body is hit-testable beyond pad bounds on both views: '+component.reference);
  for(const face of ['top','bottom']){
   await ev(`show(${JSON.stringify(face)},true);reviewComponentSelection.clear()`);
   const p=await point(xy);await move(p);
   assert.equal(await ev(`document.querySelector('#component-hover [data-component-reference]')?.dataset.componentReference`),component.reference);
   const hover=await ev(`document.querySelector('#component-hover [data-component-reference]').innerHTML`);
   assert.equal(await ev('selected'),null,'hover does not commit a selection');
   const exact=await ev(`[...projection.querySelectorAll('.hit[data-ref]')].find(g=>g.dataset.ref===${ref}).innerHTML`);
   assert.equal(hover,exact,'hover follows the actual hit outline');
   // Artwork cannot intercept the hit, regardless of the displayed layer.
   for(const layer of ['mask','bodies','silk',...await ev('DATA.routes.map(r=>r.id)')]){
    const original=await ev(`visible.get(${JSON.stringify(layer)})`);
    for(const enabled of [true,false]){
     await ev(`visible.set(${JSON.stringify(layer)},${enabled});updateLayers()`);await move(p);
     assert.equal(await hit(xy),component.reference,`${component.reference} on ${face}, ${layer}=${enabled}`);
     assert.equal(await ev(`document.querySelector('#component-hover [data-component-reference]')?.innerHTML`),exact);
    }
    await ev(`visible.set(${JSON.stringify(layer)},${original});updateLayers()`);
   }
   await send('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,...p});
   await send('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,...p});
   assert.equal(await ev('selected'),component.reference);
   assert.equal(await ev(`document.querySelector('#selection [data-component-reference]').innerHTML`),exact,'click preserves the full hover outline');
   const shot=await send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(folder,`component-hit-${targets.indexOf(component)+1}-${face}.png`),Buffer.from(shot.data,'base64'));
   samples.push({reference:component.reference,face,source:component.selection_source,padBounds:component.bounds,selectionBounds:b,pick:xy});
  }
  await ev(`show(${JSON.stringify(component.side==='top'?'bottom':'top')},true);document.getElementById('xray').checked=false;updateLayers()`);
  assert.notEqual(await hit(xy),component.reference,'hidden opposite component cannot intercept clicks');
  await ev(`document.getElementById('xray').checked=true;updateLayers()`);
 }
 checks.push('body-only points outside pad rectangle are selectable','hover and click use identical geometry','both assembly views use the same component size','artwork layer toggles never intercept component hits','X-ray off hides opposite-face targets');
 await ev(`reviewComponentSelection.clear();show('top');fit()`);
 fs.writeFileSync(path.join(folder,'component-hit-check.json'),JSON.stringify({status:'passed',board_sha256:await ev('DATA.board_sha256'),samples,checks},null,2));
}

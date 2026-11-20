// Real pointer selection and separate-tab synchronization, driven by the schematic probe.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

export async function probeComponentSelection({ev,until,send,folder,port}){
 const checks=[],data=await ev('COMPONENT_SELECTION_DATA');
 const parts=data.components.filter(c=>c.bounds&&data.board_references.includes(c.reference));
 const modelled=await ev(`BOARD3D_DATA.rows.filter(r=>r.status==='modelled'&&r.side==='top').map(r=>r.reference)`);
 const first=parts.find(c=>/^R\d+$/.test(c.reference)&&modelled.includes(c.reference))||parts.find(c=>modelled.includes(c.reference));
 const second=parts.find(c=>c.sheet!==first.sheet&&modelled.includes(c.reference))||parts.find(c=>c.reference!==first.reference&&modelled.includes(c.reference));
 assert.ok(first&&second,'two bound symbols with rendered STEP geometry');
 const click=async(p,modifiers=0)=>{await send('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,modifiers,...p});await send('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,modifiers,...p});};
 const position=async c=>{
  await ev(`schematicView.navigate(${JSON.stringify(c)});document.getElementById('sch-canvas').scrollIntoView({block:'center'})`);
  return ev(`(()=>{const b=${JSON.stringify(c.bounds)},p=new DOMPoint((b[0]+b[2])/2,(b[1]+b[3])/2).matrixTransform(document.getElementById('sch-canvas').getScreenCTM());return {x:p.x,y:p.y};})()`);
 };
 const centered=async(c,evaluate=ev)=>{
  const actual=await evaluate(`(()=>{const b=document.getElementById('sch-canvas').viewBox.baseVal;return {sheet:schematicView.sheet(),x:b.x+b.width/2,y:b.y+b.height/2};})()`);
  assert.equal(actual.sheet,c.sheet,'selection opens the matching schematic sheet');
  assert.ok(Math.abs(actual.x-(c.bounds[0]+c.bounds[2])/2)<.001&&Math.abs(actual.y-(c.bounds[1]+c.bounds[3])/2)<.001,'schematic centers the selected symbol bounds: '+JSON.stringify(actual));
 };
 const boardPosition=async c=>{
  await ev(`(()=>{boardView.set('2d');const c=DATA.components.find(c=>c.reference===${JSON.stringify(c.reference)});show(c.side,true);const b=c.bounds,x=(b[0]+b[2])/2,y=(b[1]+b[3])/2;view=[(side==='bottom'?DATA.width-x:x)-8,y-8,16,16];updateView();document.getElementById('board').scrollIntoView({block:'center'});})()`);
  return ev(`(()=>{const c=DATA.components.find(c=>c.reference===${JSON.stringify(c.reference)}),b=c.bounds,m=projection.getScreenCTM();for(const x of [.5,.25,.75,.1,.9])for(const y of [.5,.25,.75,.1,.9]){const p=new DOMPoint(b[0]+(b[2]-b[0])*x,b[1]+(b[3]-b[1])*y).matrixTransform(m);if(document.elementFromPoint(p.x,p.y)?.closest('[data-ref]')?.dataset.ref===c.reference)return {x:p.x,y:p.y};}throw Error('No visible PCB hit for '+c.reference);})()`);
 };
 await ev(`reviewComponentSelection.clear();const otherSheet=[...document.getElementById('sch-sheet').options].find(o=>Number(o.value)!==${first.sheet});if(otherSheet){document.getElementById('sch-sheet').value=otherSheet.value;document.getElementById('sch-sheet').dispatchEvent(new Event('change'));}else schematicView.navigate({sheet:${first.sheet},x:0,y:0})`);
 const boardPick=await boardPosition(first),boardViewBefore=await ev('view.slice()');
 await click(boardPick);assert.deepEqual(await ev('reviewComponentSelection.references()'),[first.reference]);await centered(first);
 assert.deepEqual(await ev('view'),boardViewBefore,'PCB click does not move its viewport');
 await click(await boardPosition(second),2);await centered(second);
 assert.deepEqual((await ev('reviewComponentSelection.references()')).sort(),[first.reference,second.reference].sort());
 const beforePan=await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),panPoint=await boardPosition(first);
 await send('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,...panPoint});
 await send('Input.dispatchMouseEvent',{type:'mouseMoved',buttons:1,x:panPoint.x+24,y:panPoint.y+10});
 await send('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,x:panPoint.x+24,y:panPoint.y+10});
 assert.equal(await ev(`document.getElementById('sch-canvas').getAttribute('viewBox')`),beforePan,'PCB pan does not recenter schematic');
 checks.push('real PCB click opens and centers schematic without moving PCB viewport','Ctrl-click centers most recent component','PCB pan does not navigate schematic');
 await ev('reviewComponentSelection.clear()');
 await click(await position(first));
 assert.deepEqual(await ev('reviewComponentSelection.references()'),[first.reference]);
 assert.equal(await ev('selected'),first.reference);
 assert.deepEqual(await ev('schematicView.selectedComponents()'),[first.reference]);
 assert.ok(await ev(`document.querySelectorAll('#sch-canvas [data-component-selection] rect').length>0&&document.querySelectorAll('#selection [data-component-reference]').length>0`));
 checks.push('native schematic body clicked with real pointer selects PCB and schematic');
 const p=await position(second);
 await send('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,...p});
 await send('Input.dispatchMouseEvent',{type:'mouseMoved',buttons:1,x:p.x+24,y:p.y+10});
 await send('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,x:p.x+24,y:p.y+10});
 assert.deepEqual(await ev('reviewComponentSelection.references()'),[first.reference]);
 await click(await position(second),2);
 assert.deepEqual((await ev('reviewComponentSelection.references()')).sort(),[first.reference,second.reference].sort());
 assert.equal(await ev(`document.querySelectorAll('#sch-canvas [data-component-selection] rect').length`),first.sheet===second.sheet?2:1,'only symbols on the active sheet have visible selection outlines');
 if(first.sheet!==second.sheet)checks.push('cross-sheet board selection opens and centers the matching circuit sheet');
 checks.push('pan preserves selection','Ctrl-click selects multiple components');
 await ev(`document.getElementById('sch-show-3d').click()`);
 await until(`window.board3D?.ready===true`);
 assert.deepEqual((await ev('board3D.selectedRefs')).sort(),[first.reference,second.reference].sort());
 assert.ok(await ev(`board3D.scene.children.some(c=>c.type==='Box3Helper')`));
 const rendered=await ev(`board3D.groups().map(g=>g.name).sort()`);
 assert.deepEqual(rendered,[...modelled,...await ev(`BOARD3D_DATA.rows.filter(r=>r.status==='modelled'&&r.side!=='top').map(r=>r.reference)`)].sort());
 assert.ok(await ev(`BOARD3D_DATA.model_sha256&&document.getElementById('views3d-canvas').querySelector('canvas')`),'bound assembly has a live rendered canvas');
 checks.push('lazy 3D load preserves multi-selection','rendered reference set equals bound model evidence','3D has actual selection outline');
 await ev(`reviewComponentSelection.set([${JSON.stringify(first.reference)}],{focus:false});document.querySelector('[data-v3dlive="top"]').click();document.getElementById('views3d-canvas').scrollIntoView({block:'center'})`);
 await ev(`new Promise(resolve=>setTimeout(resolve,350))`);
 const modelShot=await send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(folder,'model-before-pick.png'),Buffer.from(modelShot.data,'base64'));
 fs.writeFileSync(path.join(folder,'model-bounds.json'),JSON.stringify(await ev(`board3D.groups().map(g=>({reference:g.name,visible:g.visible,bounds:new THREE.Box3().setFromObject(g)}))`),null,2));
 const pick=await ev(`(()=>{const g=board3D.groups().find(g=>g.name===${JSON.stringify(second.reference)}),b=new THREE.Box3().setFromObject(g),r=board3D.renderer.domElement.getBoundingClientRect(),ray=new THREE.Raycaster();const meshes=board3D.groups().filter(g=>g.visible).flatMap(g=>g.children.filter(m=>m.isMesh)),substrate=board3D.boardGroups().filter(g=>g.visible&&g.userData.role==='substrate');for(const x of [.5,.25,.75,.1,.9])for(const z of [.5,.25,.75,.1,.9]){const p=new THREE.Vector3(b.min.x+x*(b.max.x-b.min.x),b.max.y,b.min.z+z*(b.max.z-b.min.z)).project(board3D.camera);ray.setFromCamera(new THREE.Vector2(p.x,p.y),board3D.camera);const hit=ray.intersectObjects(meshes,false)[0],block=ray.intersectObjects(substrate,true)[0];if(hit?.object.parent===g&&(!block||block.distance>=hit.distance-1e-7))return {x:r.x+(p.x+1)*r.width/2,y:r.y+(1-p.y)*r.height/2};}throw Error('No exposed model surface for '+g.name);})()`);
 await click(pick);
 assert.deepEqual(await ev('reviewComponentSelection.references()'),[second.reference]);
 assert.deepEqual(await ev('schematicView.selectedComponents()'),[second.reference]);
 await centered(second);
 assert.equal(await ev('selected'),second.reference);
 checks.push('real 3D model click selects matching PCB and centers schematic');
 const shot=await send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(folder,'component-selection-3d.png'),Buffer.from(shot.data,'base64'));
 const absent=await ev(`BOARD3D_DATA.rows.find(r=>r.status!=='modelled'&&r.footprint_pivot_glb)?.reference`);
 if(absent){
  await ev(`reviewComponentSelection.select(${JSON.stringify(absent)},{focus:false})`);
  assert.ok(await ev(`board3D.scene.children.some(c=>c.userData.reviewSelectionAnchor===${JSON.stringify(absent)})`));
  assert.ok((await ev(`document.getElementById('board3d-selection').textContent`)).includes('Origin marked'));
  assert.ok(!(await ev('board3D.groups().map(g=>g.name)')).includes(absent));
  checks.push('missing STEP solid has a labelled origin marker without substitute geometry');
  await ev(`reviewComponentSelection.select(${JSON.stringify(second.reference)},{focus:false})`);
 }
 const siblingUrl=await ev(`new URL('schematic-review.html',location.href).href`);
 const page=await(await fetch(`http://127.0.0.1:${port}/json/new?${encodeURIComponent(siblingUrl)}`,{method:'PUT'})).json();
 const socket=new WebSocket(page.webSocketDebuggerUrl);await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});
 let seq=0;const pending=new Map();
 const otherSend=(method,params={})=>new Promise((resolve,reject)=>{const id=++seq,t=setTimeout(()=>reject(Error('Sibling CDP timeout')),15000);pending.set(id,{resolve,reject,t});socket.send(JSON.stringify({id,method,params}));});
 socket.onmessage=e=>{const m=JSON.parse(e.data),p=pending.get(m.id);if(p){clearTimeout(p.t);pending.delete(m.id);m.error?p.reject(m.error):p.resolve(m.result);}};
 const other=async expression=>{const r=await otherSend('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;};
 try{
  for(let n=0;n<150&&!(await other('!!window.reviewComponentSelection'));n++)await new Promise(r=>setTimeout(r,100));
  assert.deepEqual(await other('reviewComponentSelection.references()'),[second.reference]);
  await other(`document.querySelectorAll('#sw-component-rows button')[${data.components.findIndex(c=>c.reference===first.reference)}].click()`);
  await until(`reviewComponentSelection.references()[0]===${JSON.stringify(first.reference)}`);
  assert.deepEqual(await ev('board3D.selectedRefs'),[first.reference]);
  assert.equal(await ev('selected'),first.reference);
  await centered(first);
  // Same channel cannot inject selection from another board/schematic pair.
  await other(`new BroadcastChannel('review-component-selection-v1:'+reviewComponentSelection.revision).postMessage({schema_version:1,revision:'different',origin:'test',id:'foreign',references:[${JSON.stringify(second.reference)}]})`);
  await ev('new Promise(resolve=>setTimeout(resolve,150))');
  assert.deepEqual(await ev('reviewComponentSelection.references()'),[first.reference]);
  await other(`document.getElementById('sch-clear-selection').click()`);
  await until('reviewComponentSelection.references().length===0');
  assert.deepEqual(await ev('board3D.selectedRefs'),[]);
  checks.push('separate schematic tab restores and broadcasts selection','foreign revisions rejected','clear selection shared across tabs and 3D');
 }finally{socket.close();await send('Target.closeTarget',{targetId:page.id});}
 if(process.argv.includes('--native-frame-check')){
  assert.equal(await ev('BOARD3D_DATA.source_kind'),'derived_board');
  const anchors=await ev(`BOARD3D_DATA.rows.filter(r=>r.status!=='modelled'&&r.footprint_pivot_glb?.length===3)`);
  for(const row of anchors){
   assert.ok(Math.abs(row.footprint_pivot_glb[0]-row.position[0]/1000)<1e-6);
   assert.ok(Math.abs(row.footprint_pivot_glb[2]-row.position[1]/1000)<1e-6,'native Z keeps board Y sign');
  }
  await ev(`boardView.set('3d');board3D.setXray(false);board3D.groups().forEach(g=>g.visible=false);board3D.refreshVisibility();document.getElementById('views3d-canvas').scrollIntoView({block:'center'})`);
  for(const side of ['top','bottom']){
   await ev(`document.querySelector('[data-v3dlive="${side}"]').click();board3D.camera.zoom=1.6;board3D.camera.updateProjectionMatrix()`);
   await ev(`new Promise(resolve=>setTimeout(resolve,250))`);
   const axes=await ev(`(()=>{const c=board3D.controls.target.clone(),p=c.clone().project(board3D.camera),x=c.clone().add(new THREE.Vector3(.001,0,0)).project(board3D.camera),y=c.clone().add(new THREE.Vector3(0,0,.001)).project(board3D.camera);return {dx:x.x-p.x,dy:y.y-p.y};})()`);
   assert.ok(side==='top'?axes.dx>0:axes.dx<0,'board X matches 2D face convention');
   assert.ok(axes.dy<0,'board Y projects down on either face');
   const shot=await send('Page.captureScreenshot',{format:'png'});
   fs.writeFileSync(path.join(folder,'native-silkscreen-'+side+'.png'),Buffer.from(shot.data,'base64'));
  }
  checks.push(anchors.length?'native missing-model origins preserve board Y':'missing-model origin check not applicable: all placements modelled','top and bottom camera axes match 2D','silkscreen screenshots captured on both faces without component occlusion');
 }
 const requestedModel=process.argv.find(a=>a.startsWith('--model-reference='))?.split('=')[1];
 if(requestedModel){
  assert.ok(rendered.includes(requestedModel),'requested reference has rendered model geometry');
  await ev(`boardView.set('3d');board3D.groups().forEach(g=>g.visible=true);board3D.refreshVisibility();reviewComponentSelection.select(${JSON.stringify(requestedModel)},{focus:false});board3D.select([${JSON.stringify(requestedModel)}],true);board3D.camera.zoom=1;board3D.camera.updateProjectionMatrix();document.getElementById('views3d-canvas').scrollIntoView({block:'center'})`);
  await until(`board3D.selectedRefs.includes(${JSON.stringify(requestedModel)})`);
  assert.deepEqual(await ev('schematicView.selectedComponents()'),[requestedModel]);
  const shape=await ev(`(()=>{const g=board3D.groups().find(g=>g.name===${JSON.stringify(requestedModel)}),b=new THREE.Box3().setFromObject(g);return {reference:g.name,size:b.getSize(new THREE.Vector3()).toArray()};})()`);
  assert.ok(shape.size.every(v=>v>0),'requested model is a three-dimensional body');
  await ev('new Promise(resolve=>setTimeout(resolve,250))');
  const shot=await send('Page.captureScreenshot',{format:'png'});
  fs.writeFileSync(path.join(folder,'requested-model.png'),Buffer.from(shot.data,'base64'));
  fs.writeFileSync(path.join(folder,'requested-model.json'),JSON.stringify(shape,null,2));
  checks.push('requested reference '+requestedModel+' has rendered solid geometry and shared selection');
 }
 fs.writeFileSync(path.join(folder,'component-selection-check.json'),JSON.stringify({status:'passed',board_sha256:data.board_sha256,schematic_sha256:data.schematic_sha256,first:first.reference,second:second.reference,rendered,checks},null,2));
}

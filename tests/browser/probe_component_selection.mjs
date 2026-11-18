// Real pointer selection and separate-tab synchronization, driven by the schematic probe.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

export async function probeComponentSelection({ev,until,send,folder,port}){
 const checks=[],data=await ev('COMPONENT_SELECTION_DATA');
 const parts=data.components.filter(c=>c.bounds&&data.board_references.includes(c.reference));
 const modelled=await ev(`BOARD3D_DATA.rows.filter(r=>r.status==='modelled'&&r.side==='top').map(r=>r.reference)`);
 const first=parts.find(c=>/^R\d+$/.test(c.reference)&&modelled.includes(c.reference))||parts.find(c=>modelled.includes(c.reference));
 const second=parts.find(c=>c.reference!==first.reference&&modelled.includes(c.reference));
 assert.ok(first&&second,'two bound symbols with rendered STEP geometry');
 const click=async(p,modifiers=0)=>{await send('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,modifiers,...p});await send('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,modifiers,...p});};
 const position=async c=>{
  await ev(`schematicView.navigate(${JSON.stringify(c)});document.getElementById('sch-canvas').scrollIntoView({block:'center'})`);
  return ev(`(()=>{const b=${JSON.stringify(c.bounds)},p=new DOMPoint((b[0]+b[2])/2,(b[1]+b[3])/2).matrixTransform(document.getElementById('sch-canvas').getScreenCTM());return {x:p.x,y:p.y};})()`);
 };
 await ev('reviewComponentSelection.clear()');
 await click(await position(first));
 assert.deepEqual(await ev('reviewComponentSelection.references()'),[first.reference]);
 assert.equal(await ev('selected'),first.reference);
 assert.deepEqual(await ev('schematicView.selectedComponents()'),[first.reference]);
 assert.ok(await ev(`document.querySelectorAll('#sch-canvas [data-component-selection] rect').length>0&&document.querySelectorAll('#selection rect').length>0`));
 checks.push('native schematic body clicked with real pointer selects PCB and schematic');
 const p=await position(second);
 await send('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,...p});
 await send('Input.dispatchMouseEvent',{type:'mouseMoved',buttons:1,x:p.x+24,y:p.y+10});
 await send('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,x:p.x+24,y:p.y+10});
 assert.deepEqual(await ev('reviewComponentSelection.references()'),[first.reference]);
 await click(await position(second),2);
 assert.deepEqual((await ev('reviewComponentSelection.references()')).sort(),[first.reference,second.reference].sort());
 assert.equal(await ev(`document.querySelectorAll('#sch-canvas [data-component-selection] rect').length`),2);
 checks.push('pan preserves selection','Ctrl-click selects multiple components');
 await ev(`document.getElementById('sch-show-3d').click()`);
 await until(`window.board3D?.ready===true`);
 assert.deepEqual((await ev('board3D.selectedRefs')).sort(),[first.reference,second.reference].sort());
 assert.ok(await ev(`board3D.scene.children.some(c=>c.type==='Box3Helper')`));
 const rendered=await ev(`board3D.groups().map(g=>g.name).sort()`);
 assert.deepEqual(rendered,[...modelled,...await ev(`BOARD3D_DATA.rows.filter(r=>r.status==='modelled'&&r.side!=='top').map(r=>r.reference)`)].sort());
 assert.ok(await ev(`document.getElementById('views3d-live').textContent.includes('supplied STEP')`));
 checks.push('lazy 3D load preserves multi-selection','rendered reference set equals STEP evidence','3D has actual selection outline');
 await ev(`reviewComponentSelection.set([${JSON.stringify(first.reference)}],{focus:false});document.querySelector('[data-v3dlive="top"]').click();document.getElementById('views3d-canvas').scrollIntoView({block:'center'})`);
 await ev(`new Promise(resolve=>setTimeout(resolve,350))`);
 const pick=await ev(`(()=>{const g=board3D.groups().find(g=>g.name===${JSON.stringify(second.reference)}),b=new THREE.Box3().setFromObject(g),p=b.getCenter(new THREE.Vector3());p.y=b.max.y;p.project(board3D.camera);const r=board3D.renderer.domElement.getBoundingClientRect();return {x:r.x+(p.x+1)*r.width/2,y:r.y+(1-p.y)*r.height/2};})()`);
 await click(pick);
 assert.deepEqual(await ev('reviewComponentSelection.references()'),[second.reference]);
 assert.deepEqual(await ev('schematicView.selectedComponents()'),[second.reference]);
 assert.equal(await ev('selected'),second.reference);
 checks.push('real 3D model click selects matching schematic and PCB');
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
  // Same channel cannot inject selection from another board/schematic pair.
  await other(`new BroadcastChannel('review-component-selection-v1:'+reviewComponentSelection.revision).postMessage({schema_version:1,revision:'different',origin:'test',id:'foreign',references:[${JSON.stringify(second.reference)}]})`);
  await ev('new Promise(resolve=>setTimeout(resolve,150))');
  assert.deepEqual(await ev('reviewComponentSelection.references()'),[first.reference]);
  await other(`document.getElementById('sch-clear-selection').click()`);
  await until('reviewComponentSelection.references().length===0');
  assert.deepEqual(await ev('board3D.selectedRefs'),[]);
  checks.push('separate schematic tab restores and broadcasts selection','foreign revisions rejected','clear selection shared across tabs and 3D');
 }finally{socket.close();await send('Target.closeTarget',{targetId:page.id});}
 fs.writeFileSync(path.join(folder,'component-selection-check.json'),JSON.stringify({status:'passed',board_sha256:data.board_sha256,schematic_sha256:data.schematic_sha256,first:first.reference,second:second.reference,rendered,checks},null,2));
}

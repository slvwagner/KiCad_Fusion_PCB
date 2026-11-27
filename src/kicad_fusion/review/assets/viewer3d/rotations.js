/* Adopted from the sibling review implementation (board3d_rotations.js),
   driving this build's own viewer through the same window.board3D contract.
   Deltas against the source: the draft-storage key prefix is the generic
   review one; /api/model-rotations is this platform's review-server endpoint
   with the same shape (GET ?model= -> {board_sha256, model_sha256,
   rotations, csrf_token}; POST {scope,item,angle,pivot,expected_revision}
   with 409 on revision conflict). Source and deltas are recorded in
   vendor/PROVENANCE.md. */
/* Source-bound model review notes; this never writes native CAD or GLB files. */
(()=>{
 const $=id=>document.getElementById(id);
 const data=window.BOARD3D_DATA,rows=new Map(data.rows.map(r=>[r.reference,r]));
 const scope=$('board3d-rotation-scope'),pivot=$('board3d-rotation-pivot'),angle=$('board3d-rotation-angle'),status=$('board3d-rotation-status'),target=$('board3d-rotation-target');
 const storageKey='review-model-rotation-drafts:'+data.board_sha256+':'+data.model_sha256;
 let saved=new Map(),drafts=new Map(),token=null,busy=false,ready=false,serverLoaded=false,sequence=0,formTarget=null;
 const pending=new Map(),idleWaiters=[];
 const key=r=>r.scope+':'+r.item;
 try{for(const r of JSON.parse(localStorage.getItem(storageKey)||'[]'))if(['instance','family'].includes(r.scope)&&typeof r.item==='string'&&Number.isFinite(r.angle)&&Math.abs(r.angle)<=360&&['pads','footprint'].includes(r.pivot))drafts.set(key(r),r)}catch(_e){}
 for(const draft of drafts.values())draft.sequence=++sequence;
 function persist(){try{localStorage.setItem(storageKey,JSON.stringify([...drafts.values()]))}catch(_e){}}
 function effective(){const all=new Map(saved);for(const [k,r] of drafts)all.set(k,r);return [...all.values()]}
 function selection(){const refs=window.board3D?.selectedRefs||[];if(refs.length!==1)return null;const row=rows.get(refs[0]);return row?.status==='modelled'&&Array.isArray(row.pads_pivot_glb)&&Array.isArray(row.footprint_pivot_glb)?row:null}
 function current(){const row=selection();if(!row)return null;const id={scope:scope.value,item:scope.value==='family'?row.family:row.reference};return {...id,...(drafts.get(key(id))||saved.get(key(id))||{angle:0,pivot:'pads',revision:0})}}
 function form(){
  const row=selection(),value=current();
  for(const id of ['board3d-rotate-minus','board3d-rotate-plus','board3d-rotation-apply','board3d-rotation-reset','board3d-rotation-angle','board3d-rotation-pivot','board3d-rotation-scope'])$(id).disabled=!row||!ready;
  $('board3d-rotation-reload').disabled=busy||pending.size>0;
  if(!row){formTarget=null;const refs=window.board3D?.selectedRefs||[],feature=refs.length===1?rows.get(refs[0]):null;target.textContent=data.source_kind==='step_assembly'?'Supplied STEP assembly: pad-centre rotation calibration is not verified. Model adjustments are unavailable.':feature?.feature_kind?feature.reference+' is fixed PCB copper; model rotation does not apply.':'Select one rendered component to adjust its model.';return}
  const familyRows=data.rows.filter(r=>r.status==='modelled'&&r.family===row.family);
  scope.options[0].textContent='This component ('+row.reference+')';scope.options[1].textContent='Same package ('+familyRows.length+')';
  target.textContent=row.reference+' · '+row.family+' · '+row.side+' · Fusion PCB rotation '+(row.fusion_rotation||'unavailable')+' (already imported).';
  const changedTarget=formTarget!==key(value);if(changedTarget||document.activeElement!==angle)angle.value=value.angle;if(changedTarget||document.activeElement!==pivot)pivot.value=value.pivot;formTarget=key(value);const all=new Map(effective().map(r=>[key(r),r]));target.textContent+=' Package correction '+(all.get('family:'+row.family)?.angle||0)+'°; component correction '+(all.get('instance:'+row.reference)?.angle||0)+'°.';
 }
 function apply(){window.board3D.applyRotations(effective());form()}
 async function load(){
  const response=await fetch('/api/model-rotations?model='+data.model_sha256,{cache:'no-store'});if(!response.ok)throw Error('Review server cannot load this model ('+response.status+')');
  const payload=await response.json();if(payload.board_sha256!==data.board_sha256||payload.model_sha256!==data.model_sha256)throw Error('3D source differs; reload the current review');
  saved=new Map(payload.rotations.map(r=>[key(r),r]));token=payload.csrf_token;serverLoaded=true;return payload;
 }
 function settleIdle(){if(!busy&&!pending.size)while(idleWaiters.length)idleWaiters.shift()()}
 function whenIdle(){return !busy&&!pending.size?Promise.resolve():new Promise(resolve=>idleWaiters.push(resolve))}
 async function drain(){
  if(busy)return;busy=true;let failure=null;
  while(pending.size){
   const [id,job]=pending.entries().next().value;pending.delete(id);const item=job.intent;
   status.textContent='Saving model corrections…';form();
   try{
    if(!token)await load();
    const currentRevision=(saved.get(id)||{revision:0}).revision;
    if(job.expectedRevision===null&&currentRevision!==0){const error=Error('Saved corrections were unavailable when this draft was made. Review the saved value before applying it again.');error.conflict=true;throw error}
    const request={board_sha256:data.board_sha256,model_sha256:data.model_sha256,scope:item.scope,item:item.item,angle:item.angle,pivot:item.pivot,expected_revision:job.expectedRevision??0};
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),10000);let response;
    try{response=await fetch('/api/model-rotations',{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':token},body:JSON.stringify(request),signal:controller.signal})}finally{clearTimeout(timer)}
    if(!response.ok){
     if(response.status===409){await load();const error=Error('Another reviewer changed this correction. Your draft is retained; review it before applying again.');error.conflict=true;throw error}
     if(response.status===403)token=null;throw Error(await response.text());
    }
    const payload=await response.json();saved=new Map(payload.rotations.map(row=>[key(row),row]));
    const later=pending.get(id);
    // Only our own acknowledged write may advance a queued intent's revision.
    // Refreshes of other targets must not silently rebase a stale user edit.
    if(later&&(later.expectedRevision??0)===request.expected_revision)later.expectedRevision=request.expected_revision+1;
    if(drafts.get(id)?.sequence===item.sequence)drafts.delete(id);
    persist();apply();job.waiters.forEach(resolve=>resolve(true));
   }catch(error){
    failure=error.message;job.waiters.forEach(resolve=>resolve(false));
    if(error.conflict){const later=pending.get(id);if(later){later.waiters.forEach(resolve=>resolve(false));pending.delete(id)}}
    else{for(const later of pending.values())later.waiters.forEach(resolve=>resolve(false));pending.clear()}
    persist();apply();
   }
  }
  busy=false;form();
  status.textContent=failure?'Preview retained — not saved: '+failure+' Export adjustments or review and apply again.':drafts.size?'Unsaved local drafts remain; apply or export them.':'Saved to the review database. Fusion, pads and PCB routing are unchanged.';
  settleIdle();
 }
 function change(degrees,newPivot=pivot.value){
  const c=current();if(!c||!ready)return Promise.resolve(false);
  if(!Number.isFinite(degrees)||Math.abs(degrees)>360){status.textContent='Enter an angle from -360° to 360°.';return Promise.resolve(false)}
  const item={scope:c.scope,item:c.item,angle:((degrees+180)%360+360)%360-180,pivot:newPivot,sequence:++sequence};const id=key(item);
  drafts.set(id,item);persist();apply();
  const result=new Promise(resolve=>{
   const queued=pending.get(id);
   if(queued){queued.intent=item;queued.waiters.push(resolve)}
   else pending.set(id,{intent:item,expectedRevision:serverLoaded?(saved.get(id)?.revision||0):null,waiters:[resolve]});
  });
  drain();return result;
 }
 const rotate=(delta=90)=>{const c=current();return c?change(((c.angle+delta+180)%360+360)%360-180):Promise.resolve(false)};
 $('board3d-rotate-minus').onclick=()=>rotate(-90);$('board3d-rotate-plus').onclick=()=>rotate(90);
 $('board3d-rotation-apply').onclick=()=>change(Number(angle.value));$('board3d-rotation-reset').onclick=()=>change(0);
 scope.onchange=form;
 function payload(){return {schema_version:1,board_sha256:data.board_sha256,model_sha256:data.model_sha256,rotations:effective().map(({sequence,...row})=>row),unsaved_targets:[...drafts.keys()],cad_modified:false,angle_convention:'degrees CCW about outward PCB normal, seen from component side; family first, then instance correction'}}
 $('board3d-rotation-export').onclick=()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(payload(),null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='board-model-rotations-'+data.model_sha256.slice(0,12)+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};
 $('board3d-rotation-reload').onclick=()=>window.board3D?.rotationReview.reload().catch(error=>{status.textContent='Could not reload saved corrections: '+error.message});
 window.addEventListener('board3d-selection-changed',form);
 window.addEventListener('keydown',event=>{if(window.boardView?.mode()!=='3d'||event.ctrlKey||event.altKey||event.metaKey||!['r','escape'].includes(event.key.toLowerCase()))return;const el=document.activeElement;if(el?.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(el?.tagName||''))return;event.preventDefault();if(event.key==='Escape'){window.dispatchEvent(new Event('board3d-clear-selection'));return}rotate(event.shiftKey?-90:90)});
 window.addEventListener('board3d-ready',()=>{
  window.board3D.rotateSelected=rotate;window.board3D.rotationReview={payload,change,whenIdle,reload:async()=>{if(busy||pending.size)throw Error('Wait for pending saves before reloading.');await load();drafts.clear();persist();apply();status.textContent='Loaded saved model corrections.'}};
  window.board3D.rotationReady=(async()=>{try{await load();status.textContent=drafts.size?'Unsaved local drafts restored. Apply to save them, or export a copy.':'Model corrections are saved with this board and model. Fusion CAD is unchanged.'}catch(error){status.textContent='Server unavailable; corrections remain local previews until saved. '+error.message}finally{ready=true;apply()}return true})();
 });
 form();
})();

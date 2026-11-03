/* Merged component review; provenance and adaptations in vendor/PROVENANCE.md. */
(() => {
'use strict';
function start(){
 const root=document.getElementById('component-review');
 if(!root || typeof COMPONENT_REVIEW==='undefined')return;
 const $=s=>s==='#component-review'?root:root.querySelector(s);
 const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const preparation=JSON.parse(document.getElementById('preparation-data').textContent);
 const DATA={rows:(preparation.rows||[]).map(({id,...row})=>row)};
 $('#component-coverage').textContent=DATA.rows.length+' components. Undeclared specifications remain unverified.';
// Selection and actions here never modify geometric board findings.
const componentRoot=$('#component-review'),componentTable=$('#component-table');
const componentSelection=new Set(),componentTasks=new Map();
let componentRows=[],componentAnchor=null,componentFocus=null,componentReady=false,componentInstructionsReady=false,componentBusy=false,componentToken=null,componentPending=null;
let sort='reference',ascending=true;
let componentScope=null;
const componentId=r=>r.id||'component-'+r.reference;
const componentMemberIds=r=>r.ids||[componentId(r)];
const componentRowTask=r=>componentTask(componentMemberIds(r)[0]);
const componentTask=id=>componentTasks.get(id)||{owner:'unassigned',revision:0,disposition:'active',disposition_revision:0,ignore_message:''};
const componentOwner=o=>({user:'Assigned to me',ai:'Assigned to AI',unassigned:'Unassigned'}[o]||o);
function componentActivate(event){
 if(event.target.closest?.('dialog'))return;
 document.documentElement.dataset.reviewTaskContext=componentRoot.contains(event.target)?'components':'board';
}
for(const name of ['pointerdown','focusin','click'])document.addEventListener(name,componentActivate,true);
function componentControls(){
 const count=componentSelection.size,available=componentReady&&!componentBusy&&count>0;
 $('#component-selected').textContent=count+' component'+(count===1?'':'s')+' selected';
 for(const id of ['component-me','component-ai','component-unassign','component-ignore'])$('#'+id).disabled=!available;
 $('#component-ai').disabled=!available||!componentInstructionsReady;$('#component-edit-instructions').disabled=!available||!componentInstructionsReady||[...componentSelection].some(id=>componentTask(id).owner!=='ai');
 const ignored=[...componentSelection].some(id=>componentTask(id).disposition==='ignored');
 $('#component-edit-ignore').disabled=!available||!ignored;$('#component-restore').disabled=!available||!ignored;
 for(const tr of componentTable.tBodies[0].rows){
  const ids=JSON.parse(tr.dataset.componentRefs),count=ids.filter(id=>componentSelection.has(id)).length;
  tr.setAttribute('aria-selected',String(count>0));tr.classList.toggle('component-partial',count>0&&count<ids.length);tr.classList.toggle('component-focused',tr.dataset.componentId===componentFocus);
  const label=tr.querySelector('.component-selection-detail');label.textContent=count&&count<ids.length?count+' of '+ids.length+' selected':'';
 }
}
function render(){
 const q=$('#component-search').value.toLowerCase(),f=$('#component-filter').value,owner=$('#component-owner').value,state=$('#component-show').value;
 const focusGroup=componentRows.find(r=>r.id===componentFocus);
 const focusedMember=focusGroup?.ids.find(id=>componentSelection.has(id))||focusGroup?.ids[0];
 const exact=DATA.rows.find(r=>r.reference.toLowerCase()===q);
 const filtered=DATA.rows.filter(r=>{const task=componentTask(componentId(r));return (!componentScope||componentScope.has(r.reference))&&(exact?r.reference===exact.reference:(JSON.stringify(r)+' '+(task.instruction_message||'')).toLowerCase().includes(q))&&(owner==='all'||task.owner===owner)&&(state==='all'||task.disposition===state)&&(f==='all'||f==='issues'&&r.open_items.length||f==='screened'&&r.sizing_screen||f==='pending'&&!r.sizing_screen||f==='oriented'&&!['nonpolar','Bare PCB feature'].includes(r.orientation)||f==='model_mismatch'&&r.model_qualification?.status==='incorrect'||f==='model_unqualified'&&['identity_missing','unverified'].includes(r.model_qualification?.status));});
 componentRows=ComponentReviewGroups.group(filtered,componentTask);
 const field=r=>['owner','disposition'].includes(sort)?componentRowTask(r)[sort]:r[sort];
 componentRows.sort((a,b)=>String(field(a)).localeCompare(String(field(b)),undefined,{numeric:true})*(ascending?1:-1));
 const visible=new Set(componentRows.flatMap(r=>r.ids));for(const id of componentSelection)if(!visible.has(id))componentSelection.delete(id);
 const groupIds=new Set(componentRows.map(componentId));
 if(!groupIds.has(componentFocus)||!componentRows.find(r=>r.id===componentFocus)?.ids.includes(focusedMember))componentFocus=componentRows.find(r=>r.ids.includes(focusedMember))?.id||componentRows[0]?.id||null;
 if(!groupIds.has(componentAnchor))componentAnchor=null;
 const scroll=componentTable.parentElement.scrollTop,hadFocus=componentTable.contains(document.activeElement),expanded=new Set([...componentTable.tBodies[0].querySelectorAll('details[open]')].map(e=>e.closest('tr').dataset.componentId));
 componentTable.tBodies[0].innerHTML=componentRows.map(r=>{
  const id=r.id,task=componentRowTask(r),refs=r.references,short=refs.slice(0,6).join(', ')+(refs.length>6?' …':'');
  const qual=r.model_qualification;const modelDetail=qual?`<div class="component-model-qualification"><strong>3D model: ${esc(qual.label)}</strong><p>${esc(qual.conclusion)}</p>${qual.scope?'<p>Checked scope: '+esc(qual.scope)+'</p>':''}<p>Fusion: ${esc(qual.native_fusion)}</p>${qual.checks.length?'<ul>'+qual.checks.map(c=>'<li>'+esc(c.name)+': '+esc(Number(c.value.toFixed(5)))+' '+esc(c.unit)+' · allowed '+esc(c.minimum??'no minimum')+' … '+esc(c.maximum??'no maximum')+' · '+(c.passed?'PASS':'MISMATCH')+' · '+esc(c.source)+'</li>').join('')+'</ul>':''}</div>`:'';
 const members=r.members.map(m=>`<div class="component-member"><strong>${esc(m.reference)}</strong> · ${esc(m.side)} · ${esc(m.circuit_role)||'Role not declared'}<br>${esc(m.nets)}<br>Placement ${esc(m.x)}, ${esc(m.y)} · ${esc(m.rotation)}</div>`).join('');
  return `<tr data-component-id="${esc(id)}" data-component-refs="${esc(JSON.stringify(r.ids))}" tabindex="-1" aria-selected="false"><td class="${r.sizing_screen?'limited':''}"><span data-reference-sort="${esc(r.reference)}">${esc(short)}</span><small class="component-group-count">${refs.length} component${refs.length===1?'':'s'}</small><small class="component-selection-detail"></small></td><td>${esc(r.value)}</td><td>${esc(r.package)}</td><td>${esc(r.mpn)||'Unspecified'}</td><td>${esc(r.side)}</td><td>${esc(r.population)}</td><td>${esc(r.review_notes)||esc(r.specification_review)}<details ${expanded.has(id)?'open':''}><summary>Requirements and all ${refs.length} reference${refs.length===1?'':'s'}</summary>${esc(r.specification_review)}<br>Tolerance ${esc(r.tolerance)||'undeclared'} · power ${esc(r.power)||'undeclared'} · voltage ${esc(r.voltage)||'undeclared'}<br>${esc(r.orientation)} ${esc(r.target_pad)} · ${esc(r.marking_faces)}${modelDetail}${task.instruction_message?'<div class="ai-instruction-text"><strong>AI instructions'+(task.instruction_needs_review?' — review after changed evidence':'')+'</strong><p>'+esc(task.instruction_message)+'</p></div>':''}${members}</details></td><td>${esc(componentOwner(task.owner))}${task.instruction_message?'<small class="component-group-count">'+(task.instruction_needs_review?'Instructions need review':'AI instructions saved')+'</small>':''}</td><td>${task.disposition==='ignored'?'Ignored':'Active'}${task.ignore_message?'<p>'+esc(task.ignore_message)+'</p>':''}</td></tr>`;
 }).join('');
 $('#component-row-count').textContent=componentRows.length+' review groups · '+filtered.length+' / '+DATA.rows.length+' components';componentControls();componentTable.parentElement.scrollTop=scroll;
 if(hadFocus)componentTable.querySelector(`[data-component-id="${CSS.escape(componentFocus||'')}"]`)?.focus({preventScroll:true});
}
function selectComponent(id,event={}){
 const group=componentRows.find(r=>r.id===id);if(!group)return;
 const ids=componentRows.map(componentId),add=event.ctrlKey||event.metaKey;
 if(event.shiftKey&&componentAnchor&&ids.includes(componentAnchor)){
  if(!add)componentSelection.clear();const a=ids.indexOf(componentAnchor),b=ids.indexOf(id);
  componentRows.slice(Math.min(a,b),Math.max(a,b)+1).forEach(r=>r.ids.forEach(x=>componentSelection.add(x)));
 }else{
  const allSelected=group.ids.every(x=>componentSelection.has(x));if(!add)componentSelection.clear();
  group.ids.forEach(x=>{if(add&&allSelected)componentSelection.delete(x);else componentSelection.add(x);});componentAnchor=id;
 }
 componentFocus=id;document.documentElement.dataset.reviewTaskContext='components';componentControls();componentTable.querySelector(`[data-component-id="${CSS.escape(id)}"]`)?.focus({preventScroll:true});
}
componentTable.addEventListener('click',event=>{if(event.target.closest('a,button,input,select,textarea,details'))return;const row=event.target.closest('tr[data-component-id]');if(row)selectComponent(row.dataset.componentId,event);});
componentTable.addEventListener('keydown',event=>{
 if(event.target.closest('input,textarea,select,details')||event.altKey||event.isComposing)return;
 const ids=componentRows.map(componentId);if(!ids.length)return;
 if(['ArrowUp','ArrowDown','Home','End'].includes(event.key)){
  event.preventDefault();let index=ids.indexOf(componentFocus);index=event.key==='Home'?0:event.key==='End'?ids.length-1:Math.max(0,Math.min(ids.length-1,index+(event.key==='ArrowDown'?1:-1)));
  if((event.ctrlKey||event.metaKey)&&!event.shiftKey){componentFocus=ids[index];componentControls();componentTable.querySelector(`[data-component-id="${CSS.escape(componentFocus)}"]`).focus({preventScroll:true});}else selectComponent(ids[index],event);
  componentTable.querySelector(`[data-component-id="${CSS.escape(componentFocus)}"]`).scrollIntoView({block:'nearest'});
 }else if(event.key===' '){event.preventDefault();selectComponent(componentFocus||ids[0],{ctrlKey:true,shiftKey:event.shiftKey});}
});
for(const id of ['component-search','component-filter','component-owner','component-show'])$('#'+id).addEventListener(id==='component-search'?'input':'change',render);
componentTable.querySelectorAll('th[data-key]').forEach(th=>th.onclick=()=>{ascending=sort===th.dataset.key?!ascending:true;sort=th.dataset.key;render();});
$('#component-all').onclick=()=>{componentRows.forEach(r=>r.ids.forEach(id=>componentSelection.add(id)));componentControls();};
$('#component-none').onclick=()=>{componentSelection.clear();componentControls();};
async function loadComponentTasks(){
 if(componentBusy)return;
 try{const response=await fetch('/api/tasks?review='+COMPONENT_REVIEW.review_id,{cache:'no-store'});if(!response.ok)throw Error('Open the current hosted review to save assignments.');
  const data=await response.json();if(data.review_id!==COMPONENT_REVIEW.review_id||data.board_sha256!==COMPONENT_REVIEW.board_sha256||data.disposition_api_version!==2)throw Error('Component review identity/API mismatch.');
  componentInstructionsReady=data.instructions_api_version===1;componentToken=data.csrf_token;componentTasks.clear();data.tasks.forEach(t=>componentTasks.set(t.id,t));componentReady=true;
  $('#component-task-status').textContent='Assignments, AI instructions and ignore reasons saved locally. Ignore assigns the selection to Me; it does not approve a component or release.';
  if(data.previous_review_choices?.tasks.length){const history=$('#component-history');history.hidden=false;history.querySelector('div').textContent=data.previous_review_choices.tasks.map(t=>t.title+': '+t.current_status+(t.ignore_message?' — '+t.ignore_message:'')+(t.instruction_message?' — AI instructions: '+t.instruction_message:'')).join('\n');}render();
 }catch(error){componentReady=false;componentInstructionsReady=false;$('#component-task-status').textContent=error.message;componentControls();}
}
async function saveComponentTasks(operation,data){
 if(!componentReady||componentBusy)return false;
 componentBusy=true;componentControls();$('#component-task-status').textContent='Saving component review…';let ok=false,errorMessage='';
 try{const response=await fetch('/api/tasks/'+operation,{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':componentToken},body:JSON.stringify({review_id:COMPONENT_REVIEW.review_id,...data})});const result=await response.json();if(!response.ok)throw Error(response.status===409?'Another view changed this review. Latest state loaded; select and retry.':result.error||'Save failed.');ok=true;}
 catch(error){errorMessage=error.message;}
 finally{componentBusy=false;await loadComponentTasks();if(errorMessage)$('#component-task-status').textContent=errorMessage;}return ok;
}
function assignComponents(owner){if(!componentSelection.size)return;return saveComponentTasks('assign',{owner,assignments:[...componentSelection].map(id=>({finding_id:id,expected_revision:componentTask(id).revision}))});}
function openComponentIgnore(){
 if(!componentReady||componentBusy||!componentSelection.size)return;
 componentPending=[...componentSelection].map(id=>({finding_id:id,expected_revision:componentTask(id).disposition_revision}));
 const ids=componentPending.map(i=>i.finding_id),messages=new Set(ids.map(id=>componentTask(id).ignore_message));
 $('#component-ignore-items').innerHTML=ids.map(id=>'<li>'+esc(id.slice(10))+'</li>').join('');$('#component-ignore-warning').hidden=ids.length<2;$('#component-ignore-warning').textContent='Warning: '+ids.length+' components will be ignored with the same message. Check every item below.';
 $('#component-ignore-message').value=messages.size===1?[...messages][0]:'';$('#component-ignore-message').setCustomValidity('');$('#component-ignore-error').textContent='';$('#component-ignore-dialog').showModal();$('#component-ignore-message').focus();
}
$('#component-ignore-form').onsubmit=async event=>{
 event.preventDefault();const input=$('#component-ignore-message'),message=input.value.trim();if(!message){input.setCustomValidity('Enter a reason before ignoring components.');input.reportValidity();return;}if(!componentPending||componentBusy)return;
 $('#component-ignore-save').disabled=true;$('#component-ignore-cancel').disabled=true;
 const ok=await saveComponentTasks('disposition',{items:componentPending,disposition:'ignored',message});
 $('#component-ignore-save').disabled=false;$('#component-ignore-cancel').disabled=false;
 if(ok)$('#component-ignore-dialog').close();else{$('#component-ignore-error').textContent=$('#component-task-status').textContent;componentPending=null;}
};
$('#component-ignore-message').oninput=()=>$('#component-ignore-message').setCustomValidity('');$('#component-ignore-cancel').onclick=()=>$('#component-ignore-dialog').close();
$('#component-ignore-dialog').addEventListener('cancel',event=>{if(componentBusy)event.preventDefault();});$('#component-ignore-dialog').addEventListener('close',()=>componentPending=null);
const componentInstructionDialog=createReviewInstructionDialog(componentRoot.id.replace('component-review','component-instructions'),'components',componentRoot);
function openComponentInstructions(editOnly=false){
 if(!componentReady||!componentInstructionsReady||componentBusy||!componentSelection.size)return;
 const ids=[...componentSelection];if(editOnly&&ids.some(id=>componentTask(id).owner!=='ai'))return;
 componentInstructionDialog.open({editOnly,items:ids.map(id=>{const t=componentTask(id),r=DATA.rows.find(r=>'component-'+r.reference===id);return {finding_id:id,label:r.reference+' · '+r.value+' · '+r.package+' · '+r.side,expected_revision:t.revision,expected_instruction_revision:t.instruction_revision||0,message:t.instruction_message||'',needs_review:t.instruction_needs_review,ignored:t.disposition==='ignored'}}),onSave:async request=>{const ok=await saveComponentTasks('instructions',request);if(!ok)throw Error($('#component-task-status').textContent);return true;}});
}
$('#component-edit-instructions').onclick=()=>openComponentInstructions(true);
$('#component-me').onclick=()=>assignComponents('user');$('#component-ai').onclick=()=>openComponentInstructions(false);$('#component-unassign').onclick=()=>assignComponents('unassigned');$('#component-ignore').onclick=openComponentIgnore;$('#component-edit-ignore').onclick=openComponentIgnore;
$('#component-restore').onclick=()=>saveComponentTasks('disposition',{items:[...componentSelection].map(id=>({finding_id:id,expected_revision:componentTask(id).disposition_revision})),disposition:'active'});
document.addEventListener('keydown',event=>{
 if(document.documentElement.dataset.reviewTaskContext!=='components'||event.defaultPrevented||event.repeat||event.isComposing||event.ctrlKey||event.metaKey||event.altKey)return;
 if(event.target.closest?.('input,textarea,select,[role="textbox"]')||event.target.isContentEditable||document.activeElement?.isContentEditable||document.querySelector('dialog[open]'))return;
 const id={m:'component-me',a:'component-ai',u:'component-unassign',i:'component-ignore'}[event.key.toLowerCase()];if(!id||$('#'+id).disabled)return;event.preventDefault();$('#'+id).click();
});
$('#component-clear-scope').onclick=()=>{componentScope=null;$('#component-clear-scope').hidden=true;render();};
document.addEventListener('review-components-focus',event=>{
 if(!Array.isArray(event.detail))return;
 const requested=new Set(event.detail),refs=DATA.rows.filter(r=>requested.has(r.reference)).map(r=>r.reference);
 if(!refs.length)return;componentScope=new Set(refs);$('#component-clear-scope').hidden=false;
 $('#component-search').value='';$('#component-filter').value='all';$('#component-owner').value='all';$('#component-show').value='all';
 componentSelection.clear();refs.forEach(ref=>componentSelection.add('component-'+ref));render();
 document.documentElement.dataset.reviewTaskContext='components';componentRoot.scrollIntoView({block:'start'});
 componentTable.focus({preventScroll:true});
});
render();loadComponentTasks();setInterval(()=>{if(!document.hidden&&!componentBusy)loadComponentTasks();},10000);

}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});else start();
})();

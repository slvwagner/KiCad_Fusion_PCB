/* Adopted from the sibling review implementation; the working review page
   is the same platform (same DOM id contract, same DATA/FINDING_REVIEW blobs).
   Source and deltas are recorded in vendor/PROVENANCE.md. */
(()=>{
'use strict';
const DATA=JSON.parse(document.getElementById("preparation-data").textContent);
const root=document.getElementById("release-checklist"),prefix=s=>s.replace(/#([\w-]+)/g,"#prep-$1"),all=s=>root.querySelectorAll(prefix(s));const $=s=>root.querySelector(prefix(s)),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const key='d24-preparation:'+DATA.context.fingerprint;let saved={};try{saved=JSON.parse(localStorage.getItem(key)||(DATA.legacy_checklist_fingerprint?localStorage.getItem('d24-preparation:'+DATA.legacy_checklist_fingerprint):null)||'{}')}catch{}
$('#identity').textContent=DATA.context.id;
if(DATA.context.source_scope){$('#source-note').textContent=DATA.context.source_scope;$('#source-note').hidden=false;}
$('#summary').innerHTML=`<span class="pill">${DATA.summary.references} physical references</span><span class="pill">${DATA.summary.sizing_screen_references} limited sizing screens</span><span class="pill blocked">${DATA.summary.remaining_joins===null?'Routing verification pending':DATA.summary.remaining_joins+' routing joins remain'}</span><span class="pill blocked">${DATA.summary.population_conflicts.length} population conflicts</span>${DATA.summary.board_findings?`<span class="pill blocked">${DATA.summary.board_findings.body_overlaps} body overlaps · ${DATA.summary.board_findings.uncertain_overlaps} uncertain outlines</span>`:''}`;
$('#silkscreen').innerHTML=DATA.silkscreen?`<p>CAD inventory: <strong>${DATA.silkscreen.name_entries} reference-name entries</strong>, <strong>${DATA.silkscreen.value_entries} value entries</strong>, and <strong>${DATA.silkscreen.package_ink_definitions.length} package definitions with placement ink</strong>.</p><p>Keep connection/setup labels, polarity and pin-1 marks, logo and release identity. Remove routine printable component NAME/VALUE graphics at the source while preserving component metadata. Deliberate customer information may use these layers.</p><p>${DATA.silkscreen.cleanup_applied?'Cleanup is applied in the matching board and library. The all-print-layer preflight passes, including names/values25–28. Underlying component data and copper are preserved.':'No cleanup was applied. Separate names/values on25–28 depend on CAM selection; custom-offset mask preview coverage remains limited.'}</p>`:'<p>Follow the documented operator-silkscreen policy and recheck the current library.</p>';
const titles=Object.fromEntries(DATA.workflow.gates.map(g=>[g.id,g.title]));
$('#gates').innerHTML=Object.entries(titles).map(([g,title])=>`<article class="card"><h3>${g} · ${title}</h3>${DATA.checks.filter(c=>c.gate===g).map(c=>`<details><summary><span class="${c.status}">${c.status.toUpperCase()}</span> · ${esc(c.title)}</summary><p>${esc(c.finding)}</p></details>`).join('')}</article>`).join('');
$('#coverage').textContent=`All ${DATA.rows.length} references are included, including DNP and PCB features. The ${DATA.summary.sizing_screen_references} green sizing entries still need full release qualification and current sourcing. MPN/model links alone are not approval.`;
// Selection and actions here never modify geometric board findings.
const componentRoot=$('#component-review'),componentTable=$('#components');
const componentSelection=new Set(),componentTasks=new Map();
let componentRows=[],componentAnchor=null,componentFocus=null,componentReady=false,componentBusy=false,componentToken=null,componentPending=null;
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
 const ignored=[...componentSelection].some(id=>componentTask(id).disposition==='ignored');
 $('#component-edit-ignore').disabled=!available||!ignored;$('#component-restore').disabled=!available||!ignored;
 for(const tr of componentTable.tBodies[0].rows){
  const ids=JSON.parse(tr.dataset.componentRefs),count=ids.filter(id=>componentSelection.has(id)).length;
  tr.setAttribute('aria-selected',String(count>0));tr.classList.toggle('component-partial',count>0&&count<ids.length);tr.classList.toggle('component-focused',tr.dataset.componentId===componentFocus);
  const label=tr.querySelector('.component-selection-detail');label.textContent=count&&count<ids.length?count+' of '+ids.length+' selected':'';
 }
}
function render(){
 const q=$('#search').value.toLowerCase(),f=$('#filter').value,owner=$('#component-owner').value,state=$('#component-show').value;
 const focusGroup=componentRows.find(r=>r.id===componentFocus);
 const focusedMember=focusGroup?.ids.find(id=>componentSelection.has(id))||focusGroup?.ids[0];
 const exact=DATA.rows.find(r=>r.reference.toLowerCase()===q);
 const filtered=DATA.rows.filter(r=>{const task=componentTask(componentId(r));return (!componentScope||componentScope.has(r.reference))&&(exact?r.reference===exact.reference:JSON.stringify(r).toLowerCase().includes(q))&&(owner==='all'||task.owner===owner)&&(state==='all'||task.disposition===state)&&(f==='all'||f==='issues'&&r.open_items.length||f==='screened'&&r.sizing_screen||f==='pending'&&!r.sizing_screen||f==='oriented'&&!['nonpolar','Bare PCB feature'].includes(r.orientation));});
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
  const members=r.members.map(m=>`<div class="component-member"><strong>${esc(m.reference)}</strong> · ${esc(m.side)} · ${esc(m.circuit_role)||'Role not declared'}<br>${esc(m.nets)}<br>Placement ${esc(m.x)}, ${esc(m.y)} · ${esc(m.rotation)}</div>`).join('');
  return `<tr data-component-id="${esc(id)}" data-component-refs="${esc(JSON.stringify(r.ids))}" tabindex="-1" aria-selected="false"><td class="${r.sizing_screen?'limited':''}"><span data-reference-sort="${esc(r.reference)}">${esc(short)}</span><small class="component-group-count">${refs.length} component${refs.length===1?'':'s'}</small><small class="component-selection-detail"></small></td><td>${esc(r.value)}</td><td>${esc(r.package)}</td><td>${esc(r.mpn)||'Unspecified'}</td><td>${esc(r.side)}</td><td>${esc(r.population)}</td><td>${esc(r.review_notes)||esc(r.specification_review)}<details ${expanded.has(id)?'open':''}><summary>Requirements and all ${refs.length} reference${refs.length===1?'':'s'}</summary>${esc(r.specification_review)}<br>Tolerance ${esc(r.tolerance)||'undeclared'} · power ${esc(r.power)||'undeclared'} · voltage ${esc(r.voltage)||'undeclared'}<br>${esc(r.orientation)} ${esc(r.target_pad)} · ${esc(r.marking_faces)}${members}</details></td><td>${esc(componentOwner(task.owner))}</td><td>${task.disposition==='ignored'?'Ignored':'Active'}${task.ignore_message?'<p>'+esc(task.ignore_message)+'</p>':''}</td></tr>`;
 }).join('');
 $('#row-count').textContent=componentRows.length+' review groups · '+filtered.length+' / '+DATA.rows.length+' components';componentControls();componentTable.parentElement.scrollTop=scroll;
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
for(const id of ['search','filter','component-owner','component-show'])$('#'+id).addEventListener(id==='search'?'input':'change',render);
componentTable.querySelectorAll('th[data-key]').forEach(th=>th.onclick=()=>{ascending=sort===th.dataset.key?!ascending:true;sort=th.dataset.key;render();});
$('#component-all').onclick=()=>{componentRows.forEach(r=>r.ids.forEach(id=>componentSelection.add(id)));componentControls();};
$('#component-none').onclick=()=>{componentSelection.clear();componentControls();};
async function loadComponentTasks(){
 if(componentBusy)return;
 try{const response=await fetch('/api/tasks?review='+COMPONENT_REVIEW.review_id,{cache:'no-store'});if(!response.ok)throw Error('Open the current hosted review to save assignments.');
  const data=await response.json();if(data.review_id!==COMPONENT_REVIEW.review_id||data.board_sha256!==COMPONENT_REVIEW.board_sha256||data.disposition_api_version!==2)throw Error('Component review identity/API mismatch.');
  componentToken=data.csrf_token;componentTasks.clear();data.tasks.forEach(t=>componentTasks.set(t.id,t));componentReady=true;
  $('#component-task-status').textContent='Assignments and ignore reasons saved locally. Ignore assigns the selection to Me; it does not approve a component or release.';
  if(data.previous_review_choices?.tasks.length){const history=$('#component-history');history.hidden=false;history.querySelector('div').textContent=data.previous_review_choices.tasks.map(t=>t.title+': '+t.current_status+(t.ignore_message?' — '+t.ignore_message:'')).join('\n');}render();
 }catch(error){componentReady=false;$('#component-task-status').textContent=error.message;componentControls();}
}
async function saveComponentTasks(operation,data){
 if(!componentReady||componentBusy)return false;
 componentBusy=true;componentControls();$('#component-task-status').textContent='Saving component review…';let ok=false,errorMessage='';
 try{const response=await fetch('/api/tasks/'+operation,{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':componentToken},body:JSON.stringify({review_id:(typeof COMPONENT_REVIEW!=='undefined'?COMPONENT_REVIEW.review_id:''),...data})});const result=await response.json();if(!response.ok)throw Error(response.status===409?'Another view changed this review. Latest state loaded; select and retry.':result.error||'Save failed.');ok=true;}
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
$('#component-me').onclick=()=>assignComponents('user');$('#component-ai').onclick=()=>assignComponents('ai');$('#component-unassign').onclick=()=>assignComponents('unassigned');$('#component-ignore').onclick=openComponentIgnore;$('#component-edit-ignore').onclick=openComponentIgnore;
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
 $('#search').value='';$('#filter').value='all';$('#component-owner').value='all';$('#component-show').value='all';
 componentSelection.clear();refs.forEach(ref=>componentSelection.add('component-'+ref));render();
 document.documentElement.dataset.reviewTaskContext='components';componentRoot.scrollIntoView({block:'start'});
 componentTable.focus({preventScroll:true});
});
render();loadComponentTasks();setInterval(()=>{if(!document.hidden&&!componentBusy)loadComponentTasks();},10000);
$('#assembly').innerHTML=`<p>${DATA.assembly.plain_holes.length} plain holes; ${DATA.assembly.declared_feature_components.length} declared mounting/fiducial components detected. Geometry and supplier acceptance remain open.</p><ul>${DATA.assembly.required.map(s=>'<li>'+esc(s)+'</li>').join('')}</ul><p class="sub">${esc(DATA.assembly.scope)}</p>`;
$('#exports').innerHTML=DATA.exports.map(r=>`<div class="export-row"><b>${esc(r.required_file)}</b> · ${esc(r.status)}<br>${esc(r.instruction)}</div>`).join('');
const steps=['Review component power, tolerance and package work queue','Review exact parts, consolidation and dated sourcing requirements','Review remaining routing, DRC and population conflicts','Review orientation, logo/QR, models, fiducials and mounting exclusions','Review the Fusion validation and same-version export loop','Review purchasing/JLCPCB Excel, software binding and prototype test requirements'];
$('#steps').innerHTML=steps.map((s,i)=>`<label class="step"><input type="checkbox" data-step="${i}" ${saved.checks?.[i]?'checked':''}>${esc(s)}</label>`).join('');$('#reviewer').value=saved.reviewer||'';$('#notes').value=saved.notes||'';
function values(){return {checks:[...all('[data-step]')].map(c=>c.checked),reviewer:$('#reviewer').value,notes:$('#notes').value}}function persist(){try{localStorage.setItem(key,JSON.stringify(values()))}catch{}}
all('[data-step],#reviewer,#notes').forEach(n=>n.addEventListener('change',persist));
function protocol(){const v=values();if(!v.reviewer.trim())throw Error('Enter the reviewer name before downloading.');return {schema_version:1,kind:'release_preparation_protocol',purpose:'preparation_only',context:DATA.context,reviewer:v.reviewer,notes:v.notes,checks:steps.map((s,i)=>({id:'prep-'+(i+1),title:s,checked:v.checks[i]})),complete:v.checks.every(Boolean),exported_at:new Date().toISOString(),manufacturing_approved:false,release_built:false}}
function download(data,type,name){const u=URL.createObjectURL(new Blob([data],{type})),a=document.createElement('a');a.href=u;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),2000)}
$('#save-json').onclick=()=>{try{download(JSON.stringify(protocol(),null,2),'application/json',DATA.context.id+'-protocol.json');$('#message').textContent='Preparation protocol downloaded; final release approval remains separate.'}catch(e){$('#message').textContent=e.message}};
$('#save-html').onclick=()=>{try{const r=protocol();download('<!doctype html><html><meta charset="utf-8"><title>Preparation review</title><body style="font:16px system-ui;background:#101920;color:#e6eef2;padding:30px"><h1>'+esc(DATA.context.id)+'</h1><p>Preparation review only. Manufacturing approved: false.</p><p>'+esc(r.reviewer)+' · '+esc(r.exported_at)+'</p><ul>'+r.checks.map(c=>'<li>'+(c.checked?'Checked':'Pending')+' — '+esc(c.title)+'</li>').join('')+'</ul><pre style="white-space:pre-wrap">'+esc(r.notes)+'</pre><h2>Source context</h2><pre style="white-space:pre-wrap">'+esc(JSON.stringify(r.context,null,2))+'</pre></body></html>','text/html',DATA.context.id+'-protocol.html');$('#message').textContent='Readable preparation protocol downloaded.'}catch(e){$('#message').textContent=e.message}};
const RWFLOW=document.getElementById('release-workflow');if(RWFLOW)RWFLOW.innerHTML='<p><strong>'+esc(DATA.workflow.phase)+'</strong> · '+esc(DATA.workflow.next_gate||'All recorded checks passed')+' is the first open gate.</p><p>'+esc(DATA.context.source_scope||'')+'</p><p>'+DATA.workflow.gates.map(g=>'<a class="pill '+g.status+'" href="#prep-gates">'+g.id+' '+g.status.toUpperCase()+'</a>').join('')+'</p>';})();
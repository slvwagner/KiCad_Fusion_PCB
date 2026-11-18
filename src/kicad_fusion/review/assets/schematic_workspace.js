/* Shared review layout and task service; schematic coordinates stay in the renderer. */
(()=>{
 'use strict';
 const $=id=>document.getElementById(id),data=window.SCHEMATIC_WORKSPACE,view=window.schematicView;
 const root=$('schematic-review'),main=$('sch-workspace'),left=$('display-sidebar');
 const oldLayout=$('sch-layout'),oldNotes=oldLayout.querySelector('aside'),toolbar=$('sch-toolbar');
 $('sw-sheets').append($('sch-sheet').closest('label'),$('sch-jump').closest('label'));
 $('sw-display').prepend($('sch-dark').closest('label'),$('sch-clear-text').closest('label'));
 $('sw-scope').append(root.querySelector('.sch-description'),$('sch-checks'));
 $('sw-inspector').append($('sch-selected-text'));
 $('sw-component-search').append(oldNotes.querySelector('label[for="sch-search"]'),$('sch-search'),$('sch-results'));
 oldNotes.querySelector('h3').remove();$('sw-note-content').append(...oldNotes.childNodes);
 $('board-column').append(toolbar,$('sch-stage'));
 oldLayout.before(main);oldLayout.remove();
 const toggle=document.createElement('button');toggle.id='sw-display-toggle';toggle.type='button';toggle.textContent='Sheets & display';toggle.setAttribute('aria-controls','display-sidebar');toolbar.prepend(toggle);
 toggle.onclick=()=>{left.hidden=!left.hidden;main.classList.toggle('display-controls-hidden',left.hidden);toggle.setAttribute('aria-expanded',String(!left.hidden));};toggle.setAttribute('aria-expanded','true');
 // The existing sidebar-resizer implementation calls this rendering hook.
 window.updateView=()=>view.refresh();
 function theme(mode){document.documentElement.dataset.theme=mode;$('theme-toggle').textContent=mode==='light'?'Dark mode':'Light mode';}
 try{theme(localStorage.getItem('review-theme')==='light'?'light':'dark');}catch{theme('dark');}
 $('theme-toggle').onclick=()=>{const mode=document.documentElement.dataset.theme==='light'?'dark':'light';theme(mode);try{localStorage.setItem('review-theme',mode);}catch{}};
 new ResizeObserver(()=>document.documentElement.style.setProperty('--review-header-height',Math.ceil($('review-header').getBoundingClientRect().height)+'px')).observe($('review-header'));
 for(const sheet of data.sheets)$('sch-sheet').options[sheet.index].textContent=sheet.title;
 for(const [id,attribute] of [['sw-issues','showIssues'],['sw-notes','showNotes']])$(id).onchange=()=>{$('sch-stage').dataset[attribute]=String($(id).checked);};
 const parity=$('sch-capabilities').querySelector('tbody');parity.replaceChildren();
 for(const row of data.parity){const tr=document.createElement('tr');for(const value of [row.feature+(row.note?' — '+row.note:''),row.status]){const td=document.createElement('td');td.textContent=value;tr.append(td);}parity.append(tr);}
 let selected=new Set(),active=null,anchor=null,tasks=new Map(),token=null,ready=false,busy=false;
 const findings=data.report.findings,byId=new Map(findings.map(f=>[f.id,f]));
 const text=(node,value)=>{node.textContent=value;};
 const say=value=>text($('sw-task-status'),value);
 const current=id=>tasks.get(id)||{owner:'unassigned',disposition:'active',revision:0,disposition_revision:0,instruction_revision:0};
 function visible(){return findings.filter(f=>{
  const task=current(f.id),query=$('sw-search').value.toLowerCase();
  return (!query||[f.title,f.kind,...f.references].join(' ').toLowerCase().includes(query))
   &&($('sw-kind').value==='all'||f.kind===$('sw-kind').value)
   &&($('sw-severity').value==='all'||f.severity===$('sw-severity').value)
   &&($('sw-state').value==='all'||task.disposition===$('sw-state').value)
   &&($('sw-owner').value==='all'||task.owner===$('sw-owner').value);
 });}
 function details(){
  const f=byId.get(active),box=$('sw-detail');box.replaceChildren();$('sw-zoom').disabled=!f?.locations.length;
  if(!f){text(box,'Select a finding to inspect its evidence.');return;}
  const heading=document.createElement('strong');heading.textContent=f.title;box.append(heading);
  for(const value of [f.severity+' · '+f.kind,f.sheet_path,...f.items.map(i=>i.description),
    f.locations.length?'Location: component anchor — '+f.locations.map(p=>p.reference).join(', '):'Location not verified.',
    current(f.id).instruction_message?'AI instructions: '+current(f.id).instruction_message:'',
    current(f.id).ignore_message?'Ignore reason: '+current(f.id).ignore_message:'']){
   if(value){const p=document.createElement('p');p.textContent=value;box.append(p);}
  }
  view.markLocations([...selected].flatMap(id=>byId.get(id).locations));
 }
 function actions(){
  const count=selected.size; text($('sw-selection'),count+' selected');
  for(const button of $('sw-actions').querySelectorAll('button'))button.disabled=!ready||busy||(!count&&button.id!=='sw-export');
  $('sw-edit-ai').disabled=!ready||busy||!count||[...selected].some(id=>current(id).owner!=='ai');
  $('sw-copy-selected').disabled=!count;
 }
 function draw(){
  const rows=visible();$('sw-findings').replaceChildren();text($('sw-count'),rows.length+' shown · '+findings.length+' ERC findings');
  for(const f of rows){const button=document.createElement('button');button.type='button';button.className='sw-finding '+f.severity;button.dataset.findingId=f.id;button.setAttribute('role','option');button.setAttribute('aria-selected',String(selected.has(f.id)));
   const title=document.createElement('span');title.textContent=f.title;const meta=document.createElement('small');meta.textContent=[f.references.join(', ')||f.sheet_path,f.kind,current(f.id).owner,current(f.id).disposition].join(' · ');button.append(title,meta);
   button.onclick=event=>{
    if(event.shiftKey&&anchor&&rows.some(row=>row.id===anchor)){
     const bounds=[rows.findIndex(row=>row.id===anchor),rows.indexOf(f)].sort((a,b)=>a-b);
     selected=new Set([...(event.ctrlKey||event.metaKey?selected:[]),...rows.slice(bounds[0],bounds[1]+1).map(row=>row.id)]);
    }else{if(event.ctrlKey||event.metaKey){selected.has(f.id)?selected.delete(f.id):selected.add(f.id);}else selected=new Set([f.id]);anchor=f.id;}active=f.id;
    if(f.locations.length)view.navigate(f.locations[0]);draw();$('sw-findings').querySelector('[data-finding-id="'+f.id+'"]').focus({preventScroll:true});
   };$('sw-findings').append(button);
  }actions();details();
 }
 for(const kind of [...new Set(findings.map(f=>f.kind))].sort())$('sw-kind').add(new Option(kind.replaceAll('_',' '),kind));
 for(const id of ['sw-search','sw-kind','sw-severity','sw-state','sw-owner'])$(id).addEventListener(id==='sw-search'?'input':'change',draw);
 $('sw-reset').onclick=()=>{$('sw-search').value='';for(const id of ['sw-kind','sw-severity','sw-owner'])$(id).value='all';$('sw-state').value='active';draw();};
 $('sw-select-all').onclick=()=>{selected=new Set(visible().map(f=>f.id));active=[...selected][0]||null;draw();};
 $('sw-clear').onclick=()=>{selected.clear();active=null;anchor=null;draw();view.markLocations([]);};
 $('sw-findings').onkeydown=event=>{const rows=[...$('sw-findings').querySelectorAll('button')];if(!rows.length)return;let index=rows.indexOf(document.activeElement);if(event.key==='ArrowDown')index=Math.min(rows.length-1,index+1);else if(event.key==='ArrowUp')index=Math.max(0,index-1);else if(event.key==='Home')index=0;else if(event.key==='End')index=rows.length-1;else return;event.preventDefault();rows[index].focus();};
 $('sw-zoom').onclick=()=>{const f=byId.get(active);if(f?.locations.length)view.navigate(f.locations[0]);};
 const copy=async rows=>{const value=rows.map(f=>f.severity+' · '+f.title+' · '+f.references.join(', ')+'\n'+f.items.map(i=>i.description).join('\n')).join('\n\n');try{await navigator.clipboard.writeText(value);say('Copied '+rows.length+' findings.');}catch{say('Clipboard unavailable. Download the task queue instead.');}};
 $('sw-copy-selected').onclick=()=>copy([...selected].map(id=>byId.get(id)));$('sw-copy-visible').onclick=()=>copy(visible());
 async function load(){
  try{
   const response=await fetch('/api/tasks?review='+encodeURIComponent(data.report.review_id),{cache:'no-store'});if(!response.ok)throw Error('Shared assignments unavailable; open the served workspace.');
   const value=await response.json();if(value.review_id!==data.report.review_id||value.board_sha256!==data.report.board_sha256)throw Error('Task evidence differs from this page.');
   token=value.csrf_token;tasks=new Map(value.tasks.map(t=>[t.id,t]));ready=true;draw();say('Shared review state loaded. Assigning does not start automatic work.');return value;
  }catch(error){ready=false;actions();say(error.message);return null;}
 }
 async function save(route,payload){
  busy=true;actions();
  try{const response=await fetch('/api/tasks/'+route,{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':token},body:JSON.stringify({review_id:data.report.review_id,...payload})});const value=await response.json();if(!response.ok)throw Error(value.error||'Could not save review state');await load();say('Saved to review history.');return true;}
  catch(error){await load();say(error.message);throw error;}
  finally{busy=false;actions();}
 }
 const assignment=owner=>save('assign',{owner,assignments:[...selected].map(id=>({finding_id:id,expected_revision:current(id).revision}))}).catch(()=>{});
 $('sw-assign-user').onclick=()=>assignment('user');$('sw-unassign').onclick=()=>assignment('unassigned');
 const dialog=createReviewInstructionDialog('sw-ai','findings');
 const instructions=editOnly=>dialog.open({editOnly,items:[...selected].map(id=>{const task=current(id);return {finding_id:id,label:byId.get(id).title,expected_revision:task.revision,expected_instruction_revision:task.instruction_revision,message:task.instruction_message||'',ignored:task.disposition==='ignored',needs_review:task.instruction_needs_review};}),onSave:request=>save('instructions',request)});
 $('sw-assign-ai').onclick=()=>instructions(false);$('sw-edit-ai').onclick=()=>instructions(true);
 let ignoredItems=[];
 function ignore(edit){ignoredItems=[...selected].map(id=>({finding_id:id,expected_revision:current(id).disposition_revision}));text($('sw-ignore-title'),edit?'Edit ignore message':'Ignore selected findings');$('sw-ignore-items').replaceChildren();for(const item of ignoredItems){const li=document.createElement('li');li.textContent=byId.get(item.finding_id).title;$('sw-ignore-items').append(li);}const reasons=[...new Set([...selected].map(id=>current(id).ignore_message||''))];$('sw-ignore-message').value=reasons.length===1?reasons[0]:'';$('sw-ignore-error').textContent='';$('sw-ignore-dialog').showModal();}
 $('sw-ignore').onclick=()=>ignore(false);$('sw-edit-ignore').onclick=()=>ignore(true);$('sw-ignore-cancel').onclick=()=>$('sw-ignore-dialog').close();
 $('sw-ignore-form').onsubmit=async event=>{event.preventDefault();const message=$('sw-ignore-message').value.trim();if(!message)return;try{await save('disposition',{items:ignoredItems,disposition:'ignored',message});$('sw-ignore-dialog').close();}catch(error){text($('sw-ignore-error'),error.message+' Your reason is retained.');}};
 $('sw-restore').onclick=()=>save('disposition',{items:[...selected].map(id=>({finding_id:id,expected_revision:current(id).disposition_revision})),disposition:'active'}).catch(()=>{});
 $('sw-export').onclick=async()=>{const state=await load();if(!state)return;delete state.csrf_token;const url=URL.createObjectURL(new Blob([JSON.stringify(state,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='schematic-tasks-'+data.report.review_id.slice(0,12)+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
 function components(){
  const query=$('sch-search').value.toLowerCase(),rows=data.components.filter(c=>[c.reference,c.value,c.footprint,c.symbol].join(' ').toLowerCase().includes(query));$('sw-component-rows').replaceChildren();text($('sw-component-count'),rows.length+' of '+data.components.length+' schematic instances');
  for(const c of rows){const tr=document.createElement('tr'),ref=document.createElement('td'),value=document.createElement('td'),button=document.createElement('button');tr.dataset.reference=c.reference;tr.setAttribute('aria-selected',String(window.reviewComponentSelection?.references().includes(c.reference)||false));button.type='button';button.textContent=c.reference;button.onclick=event=>{view.navigate(c);window.reviewComponentSelection?.select(c.reference,{source:'schematic',focus:false,toggle:event.ctrlKey||event.metaKey});text($('sch-selected-text'),[c.reference,c.value,c.symbol,c.footprint||'No footprint',c.sheet_path].join(' · '));};ref.append(button);value.textContent=c.value;tr.append(ref,value);$('sw-component-rows').append(tr);}
 }
 $('sch-search').addEventListener('input',components);window.addEventListener('schematic-sheet-changed',()=>view.markLocations([...selected].flatMap(id=>byId.get(id).locations)));
 components();draw();load();
 window.addEventListener('focus',()=>{if(!busy)load();});
})();

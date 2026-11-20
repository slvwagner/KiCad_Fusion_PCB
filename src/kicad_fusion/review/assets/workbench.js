/* Product workbench shell. Renders only what the build put into the
   workbench-data blob; nothing here judges, counts or derives evidence.
   The board, findings, 3D and schematic modules above this script are the
   review page's own. This script arranges their nodes (moving a node keeps its
   handlers and state) and talks to them only through the component-selection
   bus: window.reviewComponentSelection.set() and its
   'review-component-selection' event. */
(()=>{
 'use strict';
 const data=JSON.parse(document.getElementById('workbench-data').textContent);
 const by=id=>document.getElementById(id),app=by('wb-app');
 const spec=data.specification,questions=data.questions;
 const rowsById=new Map((spec?spec.rows:[]).map(row=>[row.id,row]));
 const state={layout:null,left:'schematic',view:'board',tab:'plan',drawer:false,inspector:false,requirement:null,question:null};
 function make(tag,className,text){
  const node=document.createElement(tag);if(className)node.className=className;if(text!==undefined)node.textContent=text;return node;
 }
 const short=hash=>hash?hash.slice(0,12):'none bound';
 function hashInto(id,hash){const node=by(id);if(!node)return;node.textContent=short(hash);node.title=hash||'No file is bound for this entry';}

 // Theme: the same stored preference as the review page.
 const themeButton=by('theme-toggle');
 function applyTheme(mode){document.documentElement.dataset.theme=mode;themeButton.textContent=mode==='light'?'Dark mode':'Light mode';}
 try{const stored=localStorage.getItem('review-theme');if(stored)applyTheme(stored);}catch{}
 themeButton.onclick=()=>{
  const next=document.documentElement.dataset.theme==='light'?'dark':'light';applyTheme(next);
  try{localStorage.setItem('review-theme',next);}catch{}
 };

 // Hosted nodes move once, after their modules have initialised.
 const findingPanel=by('finding-panel'),componentCard=by('component-inspector');
 if(findingPanel){by('wb-findings-empty').remove();by('wb-findings-host').append(findingPanel);const help=by('finding-explanations');if(help)help.open=false;}
 if(componentCard){by('wb-inspector-part-empty').remove();by('wb-inspector-part').append(componentCard);componentCard.open=true;}
 const schematicLayout=by('sch-layout'),schematicToolbar=by('sch-toolbar');
 if(schematicLayout&&schematicToolbar){
  const side=make('button','', 'Search & notes');side.type='button';side.id='wb-sch-side';side.setAttribute('aria-pressed','false');
  side.onclick=()=>{const open=schematicLayout.classList.toggle('wb-sch-side');side.setAttribute('aria-pressed',String(open));window.schematicView?.refresh();};
  schematicToolbar.append(side);
 }

 // Layout classes follow the window; the collapse order is in workbench.css.
 function layoutName(){
  const width=window.innerWidth,height=window.innerHeight;
  if(width<1600||height<800)return 'laptop';
  if(width<2200)return 'desktop';
  if(width<3000)return 'wide';
  return 'ultra';
 }
 function shownPanes(){
  if(state.layout==='ultra')return ['schematic','board','spec'];
  if(state.layout==='laptop')return ['schematic','board','spec'].includes(state.view)?[state.view]:[];
  return [state.left,'board'];
 }
 function shownStrips(){
  if(state.layout==='ultra')return ['plan','findings','cost'];
  if(state.layout==='wide')return [state.tab==='cost'?'cost':'plan','findings'];
  if(state.layout==='laptop')return [state.view==='cost'?'cost':'plan','findings'];
  return [state.tab];
 }
 function apply(){
  const next=layoutName(),strip=by('wb-strip-findings');
  if(next!==state.layout){
   state.layout=next;app.dataset.wbLayout=next;
   // On the smallest class the findings are a drawer beside the board.
   if(next==='laptop')by('wb-canvas').append(strip);else by('wb-strip-cost').before(strip);
   by('wb-layout-name').textContent=next.toUpperCase()+' · '+window.innerWidth+' x '+window.innerHeight;
  }
  app.dataset.wbView=state.view;
  app.dataset.wbDrawer=state.drawer?'open':'closed';
  app.dataset.wbInspector=state.inspector?'open':'closed';
  const panes=shownPanes(),strips=shownStrips();
  for(const pane of document.querySelectorAll('[data-wb-pane]'))pane.toggleAttribute('data-wb-hidden',!panes.includes(pane.dataset.wbPane));
  for(const section of document.querySelectorAll('[data-wb-strip]'))section.toggleAttribute('data-wb-hidden',!strips.includes(section.dataset.wbStrip));
  for(const tab of document.querySelectorAll('[data-wb-tab]'))tab.setAttribute('aria-selected',String(strips.includes(tab.dataset.wbTab)));
  const mode=window.boardView?window.boardView.mode():'2d';
  for(const button of document.querySelectorAll('[data-wb-go]')){
   const name=button.dataset.wbGo;let on;
   if(name==='board')on=panes.includes('board')&&mode!=='3d';
   else if(name==='3d')on=panes.includes('board')&&mode==='3d';
   else if(name==='findings')on=state.layout==='laptop'?state.drawer:strips.includes('findings');
   else if(name==='plan'||name==='cost')on=state.layout==='laptop'?state.view===name:strips.includes(name);
   else on=panes.includes(name);
   button.setAttribute('aria-pressed',String(on));
  }
  by('wb-inspect').setAttribute('aria-pressed',String(state.inspector));
  by('wb-findings-toggle').setAttribute('aria-pressed',String(state.drawer));
  // The hosted viewers size themselves from their boxes.
  window.schematicView?.refresh();
 }
 function go(name){
  const laptop=state.layout==='laptop';
  if(name==='schematic'||name==='spec'){if(laptop)state.view=name;else state.left=name;}
  else if(name==='board'||name==='3d'){state.view='board';window.boardView?.set(name==='3d'?'3d':'2d');}
  else if(name==='findings'){if(laptop){state.view='board';state.drawer=!state.drawer;}else state.tab='findings';}
  else if(name==='plan'||name==='cost'){if(laptop)state.view=name;state.tab=name;}
  apply();
 }
 for(const button of document.querySelectorAll('[data-wb-go]'))button.onclick=()=>go(button.dataset.wbGo);
 for(const tab of document.querySelectorAll('[data-wb-tab]'))tab.onclick=()=>go(tab.dataset.wbTab);
 by('wb-findings-toggle').onclick=()=>go('findings');
 by('wb-findings-close').onclick=()=>{state.drawer=false;apply();};
 by('wb-inspect').onclick=()=>{state.inspector=!state.inspector;apply();};
 by('wb-inspector-close').onclick=()=>{state.inspector=false;apply();};
 window.addEventListener('resize',()=>{if(layoutName()!==state.layout)apply();});
 window.addEventListener('board-view-mode-changed',()=>apply());
 for(const id of ['sch-show-2d','sch-show-3d'])by(id)?.addEventListener('click',()=>{if(state.layout==='laptop'){state.view='board';apply();}});

 // Inspector.
 const inspector=by('wb-inspector-selection'),chip=by('wb-selected-chip');
 function inspectorReset(){
  inspector.replaceChildren(make('p','wb-empty','Nothing selected. Select a requirement, a question or a part.'));
  chip.hidden=true;
 }
 function definition(list,term,text){if(!text)return;list.append(make('dt','',term),make('dd','',text));}
 function showButtons(references){
  const box=make('p','');
  for(const [label,target] of [['Show on board','board'],['Show in schematic','schematic']]){
   const button=make('button','wb-button',label);button.type='button';
   button.onclick=()=>{go(target);window.reviewComponentSelection?.set(references,{source:'workbench',focus:true});};
   box.append(button,' ');
  }
  return box;
 }
 function inspectRequirement(row){
  const nodes=[make('p','wb-inspector-title',row.id+' · '+row.statement)];
  const list=make('dl','');
  definition(list,'Value',row.value);definition(list,'Status',row.status);
  definition(list,'Origin',row.origin+(row.origin_class==='owner'?' (stated by the owner)':row.origin_class==='agent'?' (proposed by the agent)':''));
  definition(list,'Verdict','not verified: no verification record is bound');
  definition(list,'Priority',row.priority);definition(list,'Kind',row.kind);definition(list,'Rationale',row.rationale);
  for(const item of row.criteria)definition(list,'Check '+[item.method,item.stage].filter(Boolean).join(' · '),item.criterion);
  nodes.push(list,make('h3','','Design elements'));
  if(row.named.length){
   nodes.push(make('p','wb-basis',spec.link_basis));
   const refs=make('p','');
   for(const entry of row.named){
    const button=make('button','wb-ref',entry.reference);button.type='button';button.title='Found in the '+entry.fields.join(' and ');
    button.onclick=()=>window.reviewComponentSelection?.set([entry.reference],{source:'workbench',focus:true});refs.append(button);
   }
   nodes.push(refs,showButtons(row.named.map(entry=>entry.reference)));
  }else nodes.push(make('p','wb-empty','no design element named'));
  nodes.push(make('p','wb-muted','Nets are not linked in this version: the viewers select parts only.'));
  inspector.replaceChildren(...nodes);
  chip.hidden=false;chip.textContent='Selected '+row.id;
 }
 function inspectQuestion(row){
  const list=make('dl','');
  definition(list,'Why it matters',row.why);definition(list,'Unblocks',row.unblocks);
  inspector.replaceChildren(make('p','wb-inspector-title','Question '+row.number+' · '+row.question),list,
   make('p','wb-basis','read-only: decisions are recorded in the next step'),
   make('p','wb-muted','From the decision sheet '+questions.name+'.'));
  chip.hidden=false;chip.textContent='Selected question '+row.number;
 }
 // Every profile with its full text: the chips on the gate rail may be shortened or absent.
 function inspectProfiles(){
  const list=make('dl','');let open=0;
  for(const profile of spec.profiles){
   const value=make('dd',profile.open?'wb-open':'',profile.text||'(no value)');if(profile.open)open+=1;
   list.append(make('dt','',profile.name),value);
  }
  inspector.replaceChildren(make('p','wb-inspector-title','Profiles · '+spec.profiles.length),list,
   make('p','wb-muted',open+' of '+spec.profiles.length+' not decided yet. Read from the specification '+spec.name+'.'));
  state.requirement=null;state.question=null;state.inspector=true;
  chip.hidden=false;chip.textContent='Profiles';markRows();apply();
 }
 function inspectParts(references){
  const nodes=[make('p','wb-inspector-title',(references.length===1?'Part ':'Parts ')+references.join(', '))];
  if(!spec)nodes.push(make('p','wb-empty','No project specification'));
  else{
   nodes.push(make('p','wb-basis',spec.link_basis));
   for(const reference of references){
    const ids=spec.reverse[reference]||[];
    nodes.push(make('h3','',reference+' · '+ids.length+(ids.length===1?' requirement':' requirements')));
    if(!ids.length)nodes.push(make('p','wb-empty','No requirement names this part.'));
    for(const id of ids){
     const row=rowsById.get(id),button=make('button','wb-reqlink');button.type='button';button.dataset.wbRequirement=id;
     button.append(make('code','',id),document.createTextNode(row.statement));
     button.onclick=()=>selectRequirement(id,true);nodes.push(button);
    }
   }
  }
  inspector.replaceChildren(...nodes);
  chip.hidden=false;chip.textContent='Selected '+references.join(', ');
 }

 // Specification pane.
 const rowsHost=by('wb-rows'),rowNodes=new Map();
 function markRows(){
  const selected=window.reviewComponentSelection?window.reviewComponentSelection.references():[];
  for(const [id,node] of rowNodes){
   node.setAttribute('aria-selected',String(id===state.requirement));
   node.dataset.wbNames=String(selected.length>0&&rowsById.get(id).named.some(entry=>selected.includes(entry.reference)));
  }
  for(const card of document.querySelectorAll('.wb-card'))card.setAttribute('aria-pressed',String(card.dataset.wbQuestion===state.question));
 }
 function selectRequirement(id,reveal){
  const row=rowsById.get(id);if(!row)return;
  state.requirement=id;state.question=null;inspectRequirement(row);
  // The live link: the parts this requirement names, through the selection bus.
  window.reviewComponentSelection?.set(row.named.map(entry=>entry.reference),{source:'workbench',focus:true});
  markRows();
  if(reveal){const node=rowNodes.get(id);if(node){node.hidden=false;node.scrollIntoView({block:'nearest'});}}
 }
 function filterRows(){
  const origin=by('wb-filter-origin').value,status=by('wb-filter-status').value,named=by('wb-filter-named').checked;let shown=0;
  for(const [id,node] of rowNodes){
   const row=rowsById.get(id),visible=(!origin||row.origin===origin)&&(!status||row.status===status)&&(!named||row.named.length>0);
   node.hidden=!visible;if(visible)shown+=1;
  }
  by('wb-filter-shown').textContent='showing '+shown+' of '+rowNodes.size;
 }
 const originMark={owner:'O',agent:'A',other:'D'};
 function buildSpecification(){
  if(!spec){by('wb-spec-empty').hidden=false;return;}
  by('wb-spec-content').hidden=false;
  by('wb-spec-facts').textContent=(spec.draft?'draft · ':'')+'revision '+spec.revision+' · '+spec.name;
  by('wb-headline-count').textContent=String(spec.headline.not_verified);
  by('wb-headline-total').textContent='of '+spec.headline.total;
  const headlineChip=by('wb-headline-chip');headlineChip.hidden=false;
  headlineChip.textContent=spec.headline.not_verified+' of '+spec.headline.total+' not verified';
  const counts=by('wb-counts');
  for(const [label,list] of [['Status',spec.counts.status],['Origin',spec.counts.origin]]){
   const line=make('span','',label+': ');
   list.forEach((item,index)=>{line.append(make('b','',String(item.count)),' '+item.name+(index<list.length-1?' · ':''));});
   counts.append(line);
  }
  counts.append(make('span','',spec.named_rows+' of '+spec.rows.length+' name a part of the design'));
  for(const [id,list] of [['wb-filter-origin',spec.counts.origin],['wb-filter-status',spec.counts.status]])
   for(const item of list)by(id).add(new Option(item.name+' ('+item.count+')',item.name));
  for(const row of spec.rows){
   const node=make('div','wb-row');node.setAttribute('role','option');node.dataset.wbId=row.id;node.setAttribute('aria-selected','false');
   const mark=make('span','wb-origin',originMark[row.origin_class]);mark.dataset.wbOrigin=row.origin_class;mark.title=row.origin;
   const text=make('span','wb-row-text',row.statement);
   if(row.value)text.append(' ',make('span','wb-row-value',row.value));
   text.append(make('small','',row.named.length?'names '+row.named.map(entry=>entry.reference).join(', '):'no design element named'));
   const stateBox=make('span','wb-row-state');stateBox.append(make('span','wb-state',row.status),make('span','wb-chip wb-chip-nv','not verified'));
   node.append(mark,make('span','wb-row-id',row.id),text,stateBox);
   node.onclick=()=>selectRequirement(row.id,false);
   node.ondblclick=()=>{state.inspector=true;apply();};
   rowNodes.set(row.id,node);rowsHost.append(node);
  }
  for(const id of ['wb-filter-origin','wb-filter-status','wb-filter-named'])by(id).onchange=filterRows;
  filterRows();
  rowsHost.onkeydown=event=>{
   if(event.key!=='ArrowDown'&&event.key!=='ArrowUp')return;event.preventDefault();
   const visible=[...rowNodes].filter(([,node])=>!node.hidden).map(([id])=>id);if(!visible.length)return;
   const at=visible.indexOf(state.requirement),next=visible[Math.max(0,Math.min(visible.length-1,at+(event.key==='ArrowDown'?1:-1)))];
   selectRequirement(next,true);
  };
  if(spec.notes.length){const notes=by('wb-spec-notes');notes.hidden=false;notes.textContent='Read as written, probably not as meant: '+spec.notes.join(' · ');}
  const profiles=by('wb-profiles'),all=by('wb-profiles-all');
  if(spec.profiles.length){all.hidden=false;all.textContent='Profiles '+spec.profiles.length;all.onclick=inspectProfiles;}
  for(const profile of spec.profiles){
   const item=make('button','wb-profile');item.type='button';item.dataset.wbOpen=String(profile.open);item.title=profile.name+': '+profile.text;
   item.append(make('b','',profile.name),' '+profile.text);item.onclick=inspectProfiles;profiles.append(item);
  }
 }

 // Waiting on you: the first questions of the decision sheet, read-only.
 function buildQuestions(){
  const host=by('wb-wait-cards');
  if(!questions){host.append(make('span','wb-muted','No decision sheet is bound.'));return;}
  if(!questions.rows.length){host.append(make('span','wb-muted','No first questions found'));return;}
  by('wb-wait-count').textContent=String(questions.rows.length);
  for(const row of questions.rows){
   const card=make('button','wb-card');card.type='button';card.dataset.wbQuestion=row.number;card.setAttribute('aria-pressed','false');
   card.append(make('b','',row.number+' · '+row.question),make('small','',row.unblocks?'unblocks '+row.unblocks:row.why));
   card.onclick=()=>{state.question=row.number;state.requirement=null;state.inspector=true;inspectQuestion(row);markRows();apply();};
   host.append(card);
  }
  const all=make('button','wb-button wb-wait-more','All '+questions.rows.length);all.type='button';all.id='wb-wait-all';
  all.onclick=()=>{
   const nodes=[make('p','wb-inspector-title','Waiting on you · '+questions.rows.length+' first questions'),make('p','wb-basis','read-only: decisions are recorded in the next step')];
   for(const row of questions.rows){
    const button=make('button','wb-reqlink',row.number+' · '+row.question);button.type='button';
    button.onclick=()=>host.querySelector('[data-wb-question="'+CSS.escape(row.number)+'"]').click();nodes.push(button);
   }
   inspector.replaceChildren(...nodes);state.inspector=true;apply();
  };
  host.after(all);
 }

 // Status bar: hashes come from the build; the page's own hash from the server.
 function buildStatus(){
  by('wb-title').textContent=data.title;document.title='Product workbench · '+data.title;
  by('wb-menu-kicad').hidden=!data.has_kicad;
  hashInto('wb-hash-review',data.review.fingerprint);
  for(const id of ['wb-hash-board','wb-hash-board-pane'])hashInto(id,data.hashes.board);
  for(const id of ['wb-hash-schematic','wb-hash-schematic-pane'])hashInto(id,data.hashes.schematic);
  for(const id of ['wb-hash-spec','wb-hash-spec-pane'])hashInto(id,data.hashes.specification);
  hashInto('wb-hash-sheet',data.hashes.decision_sheet);hashInto('wb-hash-findings',data.hashes.findings_review);
  if(typeof DATA!=='undefined'&&DATA&&DATA.components)by('wb-board-facts').textContent=DATA.components.length+' references';
  const server=by('wb-status-server'),page=by('wb-hash-page');
  if(location.protocol==='file:'){server.textContent='opened as a file: open it from the review server for live 3D, tasks and the page hash';return;}
  fetch('/health',{cache:'no-store'}).then(response=>{if(!response.ok)throw Error('unavailable');return response.json();}).then(health=>{
   const key=decodeURIComponent(location.pathname).replace(/^\/+/,''),hash=(health.page_hashes||{})[key];
   server.textContent='server '+location.host+' ok';
   if(hash){page.textContent=short(hash);page.title=hash;}else page.textContent='not reported by this server';
  }).catch(()=>{server.textContent='server unavailable';});
 }

 // Popovers (Menu, Scope) close on a click outside and on Escape.
 const popovers=[...document.querySelectorAll('details.wb-menu')];
 document.addEventListener('click',event=>{for(const node of popovers)if(node.open&&!node.contains(event.target))node.open=false;});
 document.addEventListener('keydown',event=>{if(event.key==='Escape')for(const node of popovers)node.open=false;});

 window.addEventListener('review-component-selection',event=>{
  const references=event.detail.references;
  if(event.detail.source!=='workbench'){
   state.requirement=null;state.question=null;
   if(references.length)inspectParts(references);else inspectorReset();
  }
  markRows();
 });

 buildStatus();buildSpecification();buildQuestions();apply();
 const initial=window.reviewComponentSelection?window.reviewComponentSelection.references():[];
 if(initial.length){inspectParts(initial);markRows();}
 window.productWorkbench={state:()=>({...state}),go,selectRequirement};
})();

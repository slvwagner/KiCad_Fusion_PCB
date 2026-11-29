/* EPDP (product workbench) shell. Renders only what the build put into the
   workbench-data blob; nothing here judges, counts, parses or derives
   evidence: every status, link and measured value below was computed by the
   build. The board, findings, 3D and schematic modules above this script are
   the review page's own. This script arranges their nodes (moving a node keeps
   its handlers and state) and talks to them only through the
   component-selection bus (window.reviewComponentSelection.set() and its
   'review-component-selection' event) and their own view controls. */
(()=>{
 'use strict';
 const data=JSON.parse(document.getElementById('workbench-data').textContent);
 const by=id=>document.getElementById(id),app=by('wb-app');
 const spec=data.specification,questions=data.questions,decisions=data.decisions,statements=data.statements,models=data.models;
 const rowsById=new Map((spec?spec.rows:[]).map(row=>[row.id,row]));
 const PANES=['schematic','board','spec','decisions'];
 const state={layout:null,left:'schematic',right:'board',view:'board',tab:'plan',drawer:false,inspector:false,requirement:null,question:null,max:null,link:null};
 function make(tag,className,text){
  const node=document.createElement(tag);if(className)node.className=className;if(text!==undefined)node.textContent=text;return node;
 }
 function button(className,text,action){const node=make('button',className,text);node.type='button';if(action)node.onclick=action;return node;}
 const short=hash=>hash?hash.slice(0,12):'none bound';
 function hashInto(id,hash){const node=by(id);if(!node)return;node.textContent=short(hash);node.title=hash||'No file is bound for this entry';}
 const count=(n,one,many)=>n+' '+(n===1?one:many);

 // Text of a bound record, as the build read it: spans and blocks become nodes,
 // never markup. A decision identifier inside the text jumps to that decision.
 const decisionIds=new Set(decisions?decisions.decisions.map(item=>item.id):[]);
 function linked(node,text){
  if(!decisionIds.size){node.append(text);return;}
  for(const part of text.split(/\b([A-Z][A-Z0-9]*-\d+)\b/)){
   if(decisionIds.has(part))node.append(button('wb-dlink',part,event=>{event.stopPropagation();openDecision(part);}));
   else if(part)node.append(part);
  }
 }
 function inline(node,spans){
  for(const [text,style] of spans){
   if(style==='b')node.append(make('strong','',text));else if(style==='i')node.append(make('em','',text));
   else if(style==='c')node.append(make('code','',text));else linked(node,text);
  }
  return node;
 }
 function blocks(list){
  const box=make('div','wb-md');
  for(const block of list){
   if(block.type==='p')box.append(inline(make('p',''),block.spans));
   else if(block.type==='heading')box.append(inline(make('h4',''),block.spans));
   else if(block.type==='list'){const node=make(block.ordered?'ol':'ul','');for(const item of block.items)node.append(inline(make('li',''),item));box.append(node);}
   else if(block.type==='table'){
    const table=make('table',''),head=make('tr','');for(const cell of block.header)head.append(inline(make('th',''),cell));table.append(head);
    for(const row of block.rows){const line=make('tr','');for(const cell of row)line.append(inline(make('td',''),cell));table.append(line);}
    box.append(table);
   }
  }
  return box;
 }
 function mark(kind,text){const node=make('span','wb-mark',text);node.dataset.wbMark=kind;return node;}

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
 const schematicLayout=by('sch-layout'),schematicToolbar=by('sch-toolbar'),schematicReview=by('schematic-review');
 if(schematicLayout&&schematicToolbar){
  const side=button('','Search & notes');side.id='wb-sch-side';side.setAttribute('aria-pressed','false');
  side.onclick=()=>{const open=schematicLayout.classList.toggle('wb-sch-side');side.setAttribute('aria-pressed',String(open));window.schematicView?.refresh();};
  schematicToolbar.append(side);
 }
 // The schematic's check badges go into the pane header and its evidence
 // sections into a popover there, so the drawing gets the height of the pane.
 if(schematicReview){
  const checks=by('sch-checks');if(checks)by('wb-sch-checks-host').append(checks);
  const extras=[...schematicReview.querySelectorAll(':scope > details'),by('sch-binding')].filter(Boolean);
  if(extras.length){by('wb-sch-evidence-body').append(...extras);by('wb-sch-evidence').hidden=false;}
 }
 // A long, thin board gets the full width of its pane: the layers panel then
 // sits under the stage. The shape is read from the viewer's own fit view.
 const fitView=(typeof DATA!=='undefined'&&DATA&&Array.isArray(DATA.fit_view))?DATA.fit_view:null;
 if(fitView&&fitView[3]>0){
  app.style.setProperty('--wb-fit-aspect',fitView[2]+' / '+fitView[3]);
  app.dataset.wbBoard=fitView[2]/fitView[3]>=2.5?'long':'compact';
 }
 const displayHelp=by('display-selection-help'),displayHeading=document.querySelector('#display-sidebar > h2');
 if(displayHelp&&displayHeading)displayHeading.title=displayHelp.textContent;
 // The viewer's own hole legend sits at the end of the layer list, which is out
 // of sight in this shell: its sentence is repeated in the board pane's head.
 // Only when the board has a cut-out in its outline -- the case the legend is for.
 const holeLegend=by('hole-legend'),holeKey=by('wb-hole-key');
 if(holeLegend&&holeKey&&typeof DATA!=='undefined'&&DATA&&DATA.hole_counts&&DATA.hole_counts.outline_cutouts){
  holeKey.textContent=holeLegend.textContent;holeKey.title=holeLegend.textContent;holeKey.hidden=false;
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
  if(state.layout==='laptop')return PANES.includes(state.view)?[state.view]:[];
  if(state.max)return [state.max];
  if(state.layout==='ultra')return [state.left==='decisions'?'decisions':'schematic','board','spec'];
  return [state.left,state.right];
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
  }
  by('wb-layout-name').textContent=next.toUpperCase()+' · '+window.innerWidth+' x '+window.innerHeight;
  const mode=window.boardView?window.boardView.mode():'2d';
  app.dataset.wbView=state.view;app.dataset.wbMode=mode;
  app.dataset.wbDrawer=state.drawer?'open':'closed';
  app.dataset.wbInspector=state.inspector?'open':'closed';
  const panes=shownPanes(),strips=shownStrips();
  app.dataset.wbPanes=String(panes.length);
  for(const pane of document.querySelectorAll('[data-wb-pane]'))pane.toggleAttribute('data-wb-hidden',!panes.includes(pane.dataset.wbPane));
  for(const section of document.querySelectorAll('[data-wb-strip]'))section.toggleAttribute('data-wb-hidden',!strips.includes(section.dataset.wbStrip));
  for(const tab of document.querySelectorAll('[data-wb-tab]'))tab.setAttribute('aria-selected',String(strips.includes(tab.dataset.wbTab)));
  for(const node of document.querySelectorAll('[data-wb-go]')){
   const name=node.dataset.wbGo;let on;
   if(name==='board')on=panes.includes('board')&&mode!=='3d';
   else if(name==='3d')on=panes.includes('board')&&mode==='3d';
   else if(name==='findings')on=state.layout==='laptop'?state.drawer:strips.includes('findings');
   else if(name==='plan'||name==='cost')on=state.layout==='laptop'?state.view===name:strips.includes(name);
   else on=panes.includes(name);
   node.setAttribute('aria-pressed',String(on));
  }
  for(const node of document.querySelectorAll('[data-wb-max]')){
   const on=state.max===node.dataset.wbMax&&state.layout!=='laptop';
   node.setAttribute('aria-pressed',String(on));node.textContent=on?'Restore':'Max';
  }
  by('wb-inspect').setAttribute('aria-pressed',String(state.inspector));
  by('wb-findings-toggle').setAttribute('aria-pressed',String(state.drawer));
  // The hosted viewers size themselves from their boxes: the board drawing and
  // the whole-sheet view scale with their stage, the 3D view frames again.
  window.schematicView?.refresh();
 }
 function go(name){
  const laptop=state.layout==='laptop';
  if(name==='schematic'||name==='spec'||name==='decisions'){
   if(laptop)state.view=name;
   else if(state.layout==='ultra'){if(name!=='spec')state.left=name;}
   else if(name==='spec'){if(state.left==='decisions')state.right='spec';else{state.left='spec';state.right='board';}}
   else if(name==='decisions'){state.left='decisions';state.right='spec';}
   else{state.left='schematic';}
   if(state.max&&state.max!==name)state.max=null;
  }
  else if(name==='board'||name==='3d'){
   state.view='board';state.right='board';if(state.left==='spec'&&state.layout==='ultra')state.left='schematic';
   if(state.max&&state.max!=='board')state.max=null;window.boardView?.set(name==='3d'?'3d':'2d');
  }
  else if(name==='findings'){if(laptop){state.view='board';state.drawer=!state.drawer;}else state.tab='findings';}
  else if(name==='plan'||name==='cost'){if(laptop)state.view=name;state.tab=name;}
  apply();
 }
 for(const node of document.querySelectorAll('[data-wb-go]'))node.onclick=()=>go(node.dataset.wbGo);
 for(const tab of document.querySelectorAll('[data-wb-tab]'))tab.onclick=()=>go(tab.dataset.wbTab);
 for(const node of document.querySelectorAll('[data-wb-max]'))node.onclick=()=>{state.max=state.max===node.dataset.wbMax?null:node.dataset.wbMax;apply();};
 by('wb-findings-toggle').onclick=()=>go('findings');
 by('wb-findings-close').onclick=()=>{state.drawer=false;apply();};
 by('wb-inspect').onclick=()=>{state.inspector=!state.inspector;apply();};
 by('wb-inspector-close').onclick=()=>{state.inspector=false;apply();};
 window.addEventListener('resize',()=>apply());
 window.addEventListener('board-view-mode-changed',()=>apply());
 for(const id of ['sch-show-2d','sch-show-3d'])by(id)?.addEventListener('click',()=>{if(state.layout==='laptop'){state.view='board';apply();}else if(!shownPanes().includes('board')){state.right='board';state.max=null;apply();}});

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
   box.append(button('wb-button',label,()=>{go(target);window.reviewComponentSelection?.set(references,{source:'workbench',focus:true});}),' ');
  }
  return box;
 }
 function requirementButton(id){
  const row=rowsById.get(id),node=button('wb-reqlink');node.dataset.wbRequirement=id;
  node.append(make('code','',id),document.createTextNode(row?row.statement:'not a row of this specification'));
  if(row&&row.superseded)node.append(' ',make('span','wb-state wb-state-superseded','superseded'));
  if(row)node.onclick=()=>selectRequirement(id,true);else node.disabled=true;
  return node;
 }
 function inspectRequirement(row){
  const nodes=[make('p','wb-inspector-title',row.id+' · '+row.statement)];
  const list=make('dl','');
  definition(list,'Value',row.value);definition(list,'Status',row.status);
  definition(list,'Origin',row.origin+(row.origin_class==='owner'?' (stated by the owner)':row.origin_class==='agent'?' (proposed by the agent)':''));
  if(row.decided){const value=make('dd','');value.append(mark(row.decided,row.decided_text));list.append(make('dt','','Decided'),value);}
  if(row.wording)definition(list,'Wording',row.wording==='agent'?'the fact or decision is yours; the sentence was written by the agent':row.wording);
  definition(list,'Verdict',row.superseded?'Superseded':row.verdict.replace('_',' '));
  if(row.assessment){
   definition(list,'Result',row.assessment.summary);
   definition(list,'Evidence',row.assessment.evidence_name+' · SHA-256 '+row.assessment.evidence_sha256);
  }
  definition(list,'Priority',row.priority);definition(list,'Kind',row.kind);definition(list,'Rationale',row.rationale);
  for(const item of row.criteria)definition(list,'Check '+[item.method,item.stage].filter(Boolean).join(' · '),item.criterion);
  nodes.push(list);
  if(row.superseded){
   const info=row.superseded;nodes.push(make('h3','','Superseded'));
   if(info.by){const line=make('p','wb-superseded-line','Replaced by ');
    if(info.known)line.append(button('wb-ref',info.by,()=>selectRequirement(info.by,true)));else line.append(make('code','',info.by),' (not a row of this file)');
    nodes.push(line);}
   else nodes.push(make('p','wb-empty','no successor is named'));
   const more=make('dl','');definition(more,'Reason',info.reason);
   definition(more,'Status before',info.previous_status?info.previous_status+(info.previous_revision?' (in '+info.previous_revision+')':''):'');
   nodes.push(more);
  }
  nodes.push(make('h3','','Sources'));
  if(row.refs.length){
   const refs=make('p','');
   for(const ref of row.refs){
    if(decisionIds.has(ref))refs.append(button('wb-dlink',ref,()=>openDecision(ref)));
    else if(decisions&&decisions.reference_ids.includes(ref))refs.append(button('wb-dlink wb-dlink-doc',ref+' · decision record',()=>go('decisions')));
    else if(statements&&statements.reference_ids.includes(ref))refs.append(button('wb-dlink wb-dlink-doc',ref+' · your statements',()=>openStatement(null)));
    else refs.append(make('code','wb-refcode',ref));
    refs.append(' ');
   }
   nodes.push(refs);
  }else nodes.push(make('p','wb-empty','no source reference'));
  if(row.statements.length){
   const line=make('p','','Names your ');
   for(const number of row.statements)line.append(button('wb-dlink','statement '+number,()=>openStatement(number)),' ');
   nodes.push(line,make('p','wb-basis',statements.link_basis));
  }
  nodes.push(make('h3','','Design elements'));
  if(row.named.length){
   nodes.push(make('p','wb-basis',spec.link_basis));
   const refs=make('p','');
   for(const entry of row.named){
    const node=button('wb-ref',entry.reference,()=>window.reviewComponentSelection?.set([entry.reference],{source:'workbench',focus:true}));
    node.title='Found in the '+entry.fields.join(' and ');refs.append(node);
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
 // 3D model: the source the map names and the check tool's own report. Every
 // status and value here is the report's; this page checks nothing.
 function checkRow(check){
  const row=make('details','wb-check');row.dataset.wbCheck=check.name;row.dataset.wbState=check.state;
  const head=make('summary','');head.append(make('b','',check.name),mark(check.state,check.status),
   make('span','wb-check-value',check.detail||(check.state==='not_checked'?check.reason:check.measured)||''));
  row.append(head);
  const list=make('dl','');
  if(check.state==='not_checked')definition(list,'Reason',check.reason);
  if(check.detail)definition(list,'Finding',check.detail);
  if(check.measured)definition(list,'Measured',check.measured);
  for(const [name,value] of check.values)definition(list,name,value);
  row.append(list);return row;
 }
 function modelSection(reference){
  const box=make('div','wb-model');box.dataset.wbModel=reference;
  box.append(make('h3','','3D model · '+reference));
  if(!models||(!models.map&&!models.check)){box.append(make('p','wb-empty','not checked: no model map and no model check result are bound to this review'));return box;}
  const part=models.parts[reference]||{source:null,check:null,unmodelled:null},source=part.source,check=part.check;
  if(check){
   const head=make('p','wb-model-head');head.append(mark(check.state,check.status),' ',make('span','',check.summary));box.append(head);
   const list=make('dl','');definition(list,'Source',check.source||(source?source.text:''));
   definition(list,'File',check.file+(check.sha256?' · '+check.sha256.slice(0,12):''));
   definition(list,'Side',check.side);definition(list,'Footprint',check.footprint);box.append(list);
   const checks=make('div','wb-checks');for(const item of check.checks)checks.append(checkRow(item));box.append(checks);
  }else if(part.unmodelled||(source&&source.state==='no_model')){
   box.append(make('p','wb-model-none','no model: '+(source&&source.state==='no_model'?source.text:part.unmodelled.status)));
  }else if(source&&source.state==='modelled'){
   const list=make('dl','');definition(list,'Source',source.text);definition(list,'File',source.file+(source.sha256?' · '+source.sha256.slice(0,12):''));box.append(list);
   box.append(make('p','wb-empty',models.check?'not checked: the model check result has no entry for this reference':models.no_check));
  }else box.append(make('p','wb-empty',source?'not checked: '+source.text:models.check?'not checked: the model check result has no entry for this reference':models.no_check));
  if(models.map&&models.map.note){const note=make('details','wb-model-note');note.append(make('summary','','Source note of the model map'),make('p','',models.map.note));box.append(note);}
  return box;
 }
 function inspectBoardModel(){
  const check=models.check,nodes=[make('p','wb-inspector-title','3D model check · board')];
  for(const item of check.board_checks){
   const head=make('p','wb-model-head');head.append(make('b','',item.name+' '),mark(item.state,item.status));nodes.push(head);
   if(item.text)nodes.push(make('p','',item.text));
   if(item.note&&item.note!==item.text)nodes.push(make('p','wb-muted',item.note));
   const list=make('dl','');for(const [name,value] of item.values)if(name!=='note')definition(list,name,value);nodes.push(list);
  }
  if(check.scope)nodes.push(make('p','wb-basis',check.scope));
  nodes.push(make('p','wb-muted','From the model check result '+check.name+'. Nothing is computed on this page.'));
  inspector.replaceChildren(...nodes);state.requirement=null;state.question=null;state.inspector=true;
  chip.hidden=false;chip.textContent='3D model check · board';markRows();apply();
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
    for(const id of ids)nodes.push(requirementButton(id));
   }
  }
  if(data.has_board)for(const reference of references)nodes.push(modelSection(reference));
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
  if(reveal){
   if(!shownPanes().includes('spec'))go('spec');
   const node=rowNodes.get(id);if(node){node.hidden=false;node.scrollIntoView({block:'nearest'});}
  }
 }
 function linkRows(){
  if(!state.link)return null;
  const source=state.link.kind==='decision'?decisions.decisions.find(item=>item.id===state.link.id):statements.rows.find(item=>item.number===state.link.id);
  return new Set(source?source.rows:[]);
 }
 function filterRows(){
  const origin=by('wb-filter-origin').value,status=by('wb-filter-status').value,named=by('wb-filter-named').checked,superseded=by('wb-filter-superseded').checked,link=linkRows();let shown=0;
  for(const [id,node] of rowNodes){
   const row=rowsById.get(id),visible=(!origin||row.origin===origin)&&(!status||row.status===status)&&(!named||row.named.length>0)&&(superseded||!row.superseded)&&(!link||link.has(id));
   node.hidden=!visible;if(visible)shown+=1;
  }
  by('wb-filter-shown').textContent='showing '+shown+' of '+rowNodes.size;
  const linkChip=by('wb-filter-link');linkChip.hidden=!state.link;
  if(state.link)by('wb-filter-link-text').textContent=state.link.kind==='decision'?'cites '+state.link.id:'names statement '+state.link.id;
 }
 function setLink(link){
  state.link=link;if(spec)filterRows();
  for(const card of document.querySelectorAll('[data-wb-decision]'))card.dataset.wbFiltering=String(!!link&&link.kind==='decision'&&link.id===card.dataset.wbDecision);
  for(const item of document.querySelectorAll('[data-wb-statement]'))item.dataset.wbFiltering=String(!!link&&link.kind==='statement'&&link.id===item.dataset.wbStatement);
 }
 const originMark={owner:'O',agent:'A',other:'D'};
 function buildSpecification(){
  if(!spec){by('wb-spec-empty').hidden=false;return;}
  by('wb-spec-content').hidden=false;
  by('wb-spec-facts').textContent=(spec.draft?'draft · ':'')+'revision '+spec.revision+' · '+spec.name;
  by('wb-headline-count').textContent=String(spec.headline.not_verified);
  by('wb-headline-total').textContent='of '+spec.headline.total;
  const verdicts=Object.fromEntries(spec.counts.verdict.map(item=>[item.name,item.count]));
  by('wb-headline-text').textContent='Not verified · '+(verdicts.pass||0)+' passed · '+(verdicts.fail||0)+' failed';
  const headlineChip=by('wb-headline-chip');headlineChip.hidden=false;
  headlineChip.textContent=spec.headline.not_verified+' of '+spec.headline.total+' not verified';
  if(spec.headline.superseded){
   const note=by('wb-headline-superseded');note.hidden=false;note.textContent=count(spec.headline.superseded,'superseded row is','superseded rows are')+' not counted';
   by('wb-filter-superseded-label').hidden=false;
  }
  const counts=by('wb-counts');
  for(const [label,list] of [['Status',spec.counts.status],['Origin',spec.counts.origin]]){
   const line=make('span','',label+': ');
   list.forEach((item,index)=>{line.append(make('b','',String(item.count)),' '+item.name+(index<list.length-1?' · ':''));});
   counts.append(line);
  }
  if(spec.counts.decided.length){
   const line=make('span','','Decided: ');
   spec.counts.decided.forEach((item,index)=>{line.append(make('b','',String(item.count)),' '+item.name+(index<spec.counts.decided.length-1?' · ':''));});
   counts.append(line);
  }
  counts.append(make('span','',spec.named_rows+' of '+spec.rows.length+' name a part of the design'));
  for(const [id,list] of [['wb-filter-origin',spec.counts.origin],['wb-filter-status',spec.counts.status]])
   for(const item of list)by(id).add(new Option(item.name+' ('+item.count+')',item.name));
  for(const row of spec.rows){
   const node=make('div','wb-row'+(row.superseded?' wb-row-superseded':''));node.setAttribute('role','option');node.dataset.wbId=row.id;node.setAttribute('aria-selected','false');
   const origin=make('span','wb-origin',originMark[row.origin_class]);origin.dataset.wbOrigin=row.origin_class;origin.title=row.origin;
   const text=make('span','wb-row-text');text.append(make('span','wb-row-statement',row.statement));
   if(row.value)text.append(' ',make('span','wb-row-value',row.value));
   text.append(make('small','',row.named.length?'names '+row.named.map(entry=>entry.reference).join(', '):'no design element named'));
   if(row.decided||row.decisions.length||row.statements.length){
    const links=make('span','wb-row-links');
    if(row.decided)links.append(mark(row.decided,row.decided_text));
    for(const id of row.decisions)links.append(button('wb-dlink',id,event=>{event.stopPropagation();openDecision(id);}));
    for(const number of row.statements)links.append(button('wb-dlink wb-dlink-statement','statement '+number,event=>{event.stopPropagation();openStatement(number);}));
    text.append(links);
   }
   const stateBox=make('span','wb-row-state');
   if(row.superseded){
    stateBox.append(make('span','wb-state wb-state-superseded','superseded'));
    if(row.superseded.by){
     const successor=button('wb-successor','→ '+row.superseded.by,event=>{event.stopPropagation();selectRequirement(row.superseded.by,true);});
     successor.title='Superseded by '+row.superseded.by+(row.superseded.known?'':' (not a row of this file)');successor.disabled=!row.superseded.known;stateBox.append(successor);
    }else stateBox.append(make('span','wb-muted','no successor named'));
   }else{
    const unverified=row.verdict==='not_verified';
    const verdict=make('span','wb-chip'+(unverified?' wb-chip-nv':''),row.verdict.replace('_',' '));
    if(row.assessment)verdict.title=row.assessment.summary;
    stateBox.append(make('span','wb-state',row.status),verdict);
   }
   node.append(origin,make('span','wb-row-id',row.id),text,stateBox);
   node.onclick=()=>selectRequirement(row.id,false);
   node.ondblclick=()=>{state.inspector=true;apply();};
   rowNodes.set(row.id,node);rowsHost.append(node);
  }
  for(const id of ['wb-filter-origin','wb-filter-status','wb-filter-named','wb-filter-superseded'])by(id).onchange=filterRows;
  by('wb-filter-link-clear').onclick=()=>setLink(null);
  filterRows();
  rowsHost.onkeydown=event=>{
   if(event.key!=='ArrowDown'&&event.key!=='ArrowUp')return;event.preventDefault();
   const visible=[...rowNodes].filter(([,node])=>!node.hidden).map(([id])=>id);if(!visible.length)return;
   const at=visible.indexOf(state.requirement),next=visible[Math.max(0,Math.min(visible.length-1,at+(event.key==='ArrowDown'?1:-1)))];
   selectRequirement(next,true);
  };
  // Valid YAML, read as YAML defines it: each note names an entry of a flow mapping written without a value.
  if(spec.notes.length){const notes=by('wb-spec-notes');notes.hidden=false;notes.textContent='Reader notes (the file is valid YAML and was read as YAML defines it): '+spec.notes.join(' · ');}
  const profiles=by('wb-profiles'),all=by('wb-profiles-all');
  if(spec.profiles.length){all.hidden=false;all.textContent='Profiles '+spec.profiles.length;all.onclick=inspectProfiles;}
  for(const profile of spec.profiles){
   const item=button('wb-profile');item.dataset.wbOpen=String(profile.open);item.title=profile.name+': '+profile.text;
   item.append(make('b','',profile.name),' '+profile.text);item.onclick=inspectProfiles;profiles.append(item);
  }
 }

 // Decisions view: the decision record, what is not decided, and the owner's
 // later statements, each with the requirement rows that cite it.
 const decisionsHost=by('wb-decisions-content');
 let quiet=false;
 function citedRows(ids,emptyText){
  const box=make('div','wb-cited');
  if(!ids.length){box.append(make('p','wb-empty',emptyText));return box;}
  for(const id of ids)box.append(requirementButton(id));
  return box;
 }
 function buildDecisions(){
  const facts=[];
  if(!decisions&&!statements){decisionsHost.append(make('p','wb-empty','No decision record is bound.'),make('p','wb-empty','No owner statements are bound.'));return;}
  if(decisions){
   hashInto('wb-hash-decisions-pane',decisions.sha256);
   facts.push(count(decisions.decisions.length,'decision','decisions'));
   decisionsHost.append(make('h3','wb-section','Decisions · '+decisions.decisions.length));
   decisionsHost.append(make('p','wb-muted',(decisions.title?decisions.title+' · ':'')+decisions.name+' · a row links here when its source.ref names the decision'));
   if(!decisions.decisions.length)decisionsHost.append(make('p','wb-empty','No decision found in the record.'));
   for(const item of decisions.decisions){
    const card=make('details','wb-dcard');card.dataset.wbDecision=item.id;
    const head=make('summary','');head.append(make('code','',item.id),make('b','',item.title),mark(item.mark,item.mark_text));
    if(item.open_points)head.append(mark('open-points','has open points'));
    head.append(make('span','wb-dcount',count(item.rows.length,'row','rows')));
    const body=make('div','wb-dcard-body');
    const decided=make('p','wb-decided');decided.append(make('b','','Decided: '),item.decided||'not stated in the record');body.append(decided);
    body.append(blocks(item.blocks));
    body.append(make('h4','',spec?'Requirement rows that cite '+item.id+' · '+item.rows.length:'Requirement rows'));
    if(spec&&item.rows.length)body.append(button('wb-button wb-show-rows','Show these rows in the specification',()=>{setLink({kind:'decision',id:item.id});go('spec');}));
    body.append(citedRows(item.rows,spec?'No requirement row cites this decision.':'No project specification is bound.'));
    card.append(head,body);
    card.addEventListener('toggle',()=>{
     if(quiet||!spec)return;
     if(card.open)setLink({kind:'decision',id:item.id});
     else if(state.link&&state.link.kind==='decision'&&state.link.id===item.id)setLink(null);
    });
    decisionsHost.append(card);
   }
   if(spec&&decisions.record_rows.length){
    const whole=make('details','wb-dcard wb-dcard-plain');
    whole.append(make('summary','',count(decisions.record_rows.length,'row cites','rows cite')+' the record as a whole ('+decisions.reference_ids.join(', ')+'), not one decision'),citedRows(decisions.record_rows,''));
    decisionsHost.append(whole);
   }
   const open=decisions.not_decided;
   facts.push(count(open?open.rows.length:0,'item not decided','items not decided'));
   decisionsHost.append(make('h3','wb-section','Not decided · '+(open?open.rows.length:0)));
   if(!open||!open.rows.length)decisionsHost.append(make('p','wb-empty','The record lists nothing as not decided.'));
   else{
    decisionsHost.append(make('p','wb-muted','These are not decisions. They stay open until you decide them.'));
    for(const row of open.rows){
     const line=make('div','wb-nd');line.dataset.wbNotDecided=row.item;
     const text=make('span','wb-nd-text');text.append(make('b','',row.item));text.append(inline(make('span','wb-nd-state'),row.state));
     line.append(mark('not-decided','not decided'),text);decisionsHost.append(line);
    }
   }
  }else decisionsHost.append(make('h3','wb-section','Decisions'),make('p','wb-empty','No decision record is bound.'));
  decisionsHost.append(make('h3','wb-section','Your statements'+(statements?' · '+statements.rows.length:'')));
  if(!statements)decisionsHost.append(make('p','wb-empty','No owner statements are bound.'));
  else{
   facts.push(count(statements.rows.length,'statement','statements'));
   decisionsHost.append(make('p','wb-muted',(statements.title?statements.title+' · ':'')+statements.name));
   if(spec)decisionsHost.append(make('p','wb-basis',statements.link_basis));
   if(!statements.rows.length)decisionsHost.append(make('p','wb-empty','No numbered statement found in the file.'));
   for(const row of statements.rows){
    const item=make('div','wb-stmt');item.dataset.wbStatement=row.number;
    const text=make('div','wb-stmt-text');text.append(inline(make('p','wb-stmt-words'),row.statement));
    if(row.effect.length){const effect=make('p','wb-stmt-effect');effect.append(make('span','wb-muted',(statements.effect_label||'Effect')+': '));inline(effect,row.effect);text.append(effect);}
    const links=make('p','wb-stmt-rows');
    if(!spec)links.append(make('span','wb-muted','No project specification is bound.'));
    else if(!row.rows.length)links.append(make('span','wb-muted','no requirement row names this statement'));
    else{
     for(const id of row.rows){const link=button('wb-ref',id,()=>selectRequirement(id,true));link.dataset.wbRequirement=id;links.append(link);}
     links.append(button('wb-button wb-show-rows','Show rows',()=>{setLink({kind:'statement',id:row.number});go('spec');}));
    }
    text.append(links);item.append(make('span','wb-stmt-number',row.number),text);decisionsHost.append(item);
   }
   if(spec&&statements.record_rows.length){
    const whole=make('details','wb-dcard wb-dcard-plain');
    whole.append(make('summary','',count(statements.record_rows.length,'row cites','rows cite')+' the statements file as a whole ('+statements.reference_ids.join(', ')+')'),citedRows(statements.record_rows,''));
    decisionsHost.append(whole);
   }
   if(statements.after.length){const more=make('details','wb-dcard wb-dcard-plain');more.append(make('summary','','Also in this file, after the statements (as written there)'),blocks(statements.after));decisionsHost.append(more);}
  }
  if(decisions&&(decisions.preamble.length||decisions.sections.length)){
   decisionsHost.append(make('h3','wb-section','Background of the decision record'));
   if(decisions.preamble.length){const intro=make('details','wb-dcard wb-dcard-plain');intro.append(make('summary','','How to read the record'),blocks(decisions.preamble));decisionsHost.append(intro);}
   for(const section of decisions.sections){const more=make('details','wb-dcard wb-dcard-plain');more.append(make('summary','',section.title),blocks(section.blocks));decisionsHost.append(more);}
  }
  by('wb-decisions-facts').textContent=facts.join(' · ');
 }
 function reveal(node){node.scrollIntoView({block:'nearest'});node.classList.add('wb-flash');setTimeout(()=>node.classList.remove('wb-flash'),1600);}
 function openDecision(id){
  go('decisions');
  const card=[...document.querySelectorAll('[data-wb-decision]')].find(node=>node.dataset.wbDecision===id);if(!card)return;
  quiet=true;card.open=true;
  // the toggle event of <details> is asynchronous: stay quiet until it has run
  setTimeout(()=>{quiet=false;},0);
  reveal(card);
 }
 function openStatement(number){
  go('decisions');
  const item=number===null?document.querySelector('[data-wb-statement]'):[...document.querySelectorAll('[data-wb-statement]')].find(node=>node.dataset.wbStatement===number);
  if(item)reveal(item);
 }

 // Waiting on you: the first questions of the decision sheet, read-only.
 function buildQuestions(){
  const host=by('wb-wait-cards');
  if(!questions){host.append(make('span','wb-muted','No decision sheet is bound.'));return;}
  if(!questions.rows.length){host.append(make('span','wb-muted','No first questions found'));return;}
  by('wb-wait-count').textContent=String(questions.rows.length);
  for(const row of questions.rows){
   const card=button('wb-card');card.dataset.wbQuestion=row.number;card.setAttribute('aria-pressed','false');
   card.append(make('b','',row.number+' · '+row.question),make('small','',row.unblocks?'unblocks '+row.unblocks:row.why));
   card.onclick=()=>{state.question=row.number;state.requirement=null;state.inspector=true;inspectQuestion(row);markRows();apply();};
   host.append(card);
  }
  const all=button('wb-button wb-wait-more','All '+questions.rows.length);all.id='wb-wait-all';
  all.onclick=()=>{
   const nodes=[make('p','wb-inspector-title','Waiting on you · '+questions.rows.length+' first questions'),make('p','wb-basis','read-only: decisions are recorded in the next step')];
   for(const row of questions.rows)nodes.push(button('wb-reqlink',row.number+' · '+row.question,()=>host.querySelector('[data-wb-question="'+CSS.escape(row.number)+'"]').click()));
   const answered=questions.answered;
   if(answered&&answered.rows.length){
    const done=make('details','wb-answered');done.id='wb-answered';
    done.append(make('summary','',(answered.title||'Answered')+' · '+answered.rows.length));
    for(const row of answered.rows){
     const item=make('div','wb-answered-row');
     item.append(make('p','wb-answered-question',row.question&&row.question!=='—'?row.question:'(no earlier question)'),make('p','wb-answered-answer',row.answer));
     if(row.rows)item.append(make('p','wb-muted','rows: '+row.rows));
     done.append(item);
    }
    nodes.push(done);
   }else nodes.push(make('p','wb-muted','The sheet lists no answered questions.'));
   inspector.replaceChildren(...nodes);state.inspector=true;chip.hidden=false;chip.textContent='Waiting on you';apply();
  };
  host.after(all);
 }

 // Findings area: the mismatches of the model check, as findings of their own
 // kind. The list is the check tool's; selecting one selects the part.
 function buildModelFindings(){
  const host=by('wb-model-findings');if(!data.has_board||!models)return;
  host.hidden=false;
  const check=models.check;
  if(!check){host.append(make('p','wb-model-findings-head','3D model check: '+models.no_check.replace(/^not checked: /,'not checked — ')));return;}
  const box=make('details','wb-model-findings-box');box.open=true;
  const head=make('summary','wb-model-findings-head');
  head.append(make('b','','3D model check'),mark(check.mismatches.length?'mismatch':check.counts.not_checked?'not_checked':'pass',count(check.mismatches.length,'mismatch','mismatches')),
   make('span','wb-muted',check.counts.pass+' pass · '+check.counts.mismatch+' mismatch · '+check.counts.not_checked+' not checked of '+count(check.counts.parts,'modelled part','modelled parts')+' · '+count(check.counts.unmodelled,'part','parts')+' without a model'));
  box.append(head);
  for(const item of check.mismatches){
   const line=button('wb-model-finding');line.dataset.wbModelFinding=item.reference||'(board)';line.dataset.wbCheck=item.check;
   line.append(mark('mismatch','mismatch'),make('b','',(item.reference||'board')+' · '+item.check),make('span','',item.detail));
   line.onclick=item.reference?()=>{window.reviewComponentSelection?.set([item.reference],{source:'workbench-findings',focus:true});state.inspector=true;apply();inspector.querySelector('[data-wb-model]')?.scrollIntoView({block:'start'});}:inspectBoardModel;
   box.append(line);
  }
  if(!check.mismatches.length)box.append(make('p','wb-empty','The model check reports no mismatch.'));
  if(check.scope)box.append(make('p','wb-muted',check.scope));
  host.append(box);
 }

 // Board checks (fiducials for assembly, holes): each is its tool's bound
 // report. A finding selects the part it names; a waived side always says who
 // waived it and when; without a report the check is said to be not checked.
 // They stand first in the findings area, one line each with the verdict and
 // the report's summary, and open on a click: the area is short.
 const CHECK_MARK={pass:['pass','pass'],findings:['mismatch','findings'],finding:['mismatch','finding'],not_verified:['not_checked','not verified'],waived:['owner','waived by owner'],not_required:['pass','not required']};
 function buildBoardChecks(){
  const host=by('wb-model-findings'),checks=data.board_checks||[];if(!data.has_board||!checks.length)return;
  host.hidden=false;
  const first=host.firstChild;
  for(const check of checks){
   if(!check.bound){const line=make('p','wb-model-findings-head',check.title+': '+check.no_check.replace(/^not checked: /,'not checked — '));line.dataset.wbBoardCheck=check.kind;host.insertBefore(line,first);continue;}
   const box=make('details','wb-model-findings-box');box.dataset.wbBoardCheck=check.kind;box.dataset.wbVerdict=check.verdict;
   const head=make('summary','wb-model-findings-head'),[kind,label]=CHECK_MARK[check.verdict];
   head.append(make('b','',check.title),mark(kind,label),make('span','wb-muted',check.summary));box.append(head);
   for(const row of check.status){
    const [rowKind,rowLabel]=CHECK_MARK[row.state],line=make('p','wb-check-status');line.dataset.wbCheckSide=row.label;line.dataset.wbCheckState=row.state;
    line.append(make('b','',row.label+' side'),mark(rowKind,rowLabel),make('span','',row.text));
    if(row.references.length){const show=button('wb-button','Show '+count(row.references.length,'fiducial','fiducials'),()=>window.reviewComponentSelection?.set(row.references,{source:'workbench-findings',focus:true}));line.append(show);}
    box.append(line);
   }
   if(check.exception){const e=check.exception,line=make('p','wb-check-status');line.dataset.wbCheckException=String(!!e.counts);
    line.append(make('b','','Exception'),mark(e.counts?'owner':'not_checked',e.counts?'confirmed by '+e.authorized_by+', '+e.date:'does not count'),
     make('span','',e.counts?'fiducials on the panel ('+e.sides.join(', ')+'): '+e.reason:(e.gaps||[]).join('; ')||'made for another board'));box.append(line);}
   for(const item of check.findings){
    const line=button('wb-check-finding');line.dataset.wbCheckFinding=item.id;if(item.reference)line.dataset.wbCheckReference=item.reference;
    line.append(mark('mismatch','finding'),make('b','',item.id),make('span','',item.detail||item.title));
    if(item.reference)line.onclick=()=>{window.reviewComponentSelection?.set([item.reference],{source:'workbench-findings',focus:true});};
    else line.disabled=true;
    box.append(line);
   }
   for(const text of check.not_verified){const line=make('p','wb-check-status');line.dataset.wbCheckOpen='true';line.append(mark('not_checked','not verified'),make('span','',text));box.append(line);}
   if(check.features){
    const table=make('details','wb-check-features');table.append(make('summary','',count(check.features.length,'hole-like feature','hole-like features')+' listed by the check'));
    for(const f of check.features){const line=make('p','wb-check-status');line.dataset.wbHoleKind=f.kind;
     line.append(make('b','',f.id),make('span','',(check.kinds[f.kind]||f.kind)+' · '+f.diameter_mm+' mm · '+(f.reference?f.reference+' ('+f.footprint+')':'on the board')+' · '+f.layers.join(', ')));table.append(line);}
    box.append(table);
   }
   if(check.rules_source)box.append(make('p','wb-muted','Required: '+Object.entries(check.rules).map(([k,v])=>k+' '+(v===null?'not given':v)).join(' · ')+'. Source: '+check.rules_source));
   host.insertBefore(box,first);
  }
 }

 // Status bar: hashes come from the build; the page's own hash from the server.
 function buildStatus(){
  by('wb-title').textContent=data.title;document.title='EPDP · '+data.title;
  by('wb-menu-kicad').hidden=!data.has_kicad;
  hashInto('wb-hash-review',data.review.fingerprint);
  for(const id of ['wb-hash-board','wb-hash-board-pane'])hashInto(id,data.hashes.board);
  for(const id of ['wb-hash-schematic','wb-hash-schematic-pane'])hashInto(id,data.hashes.schematic);
  for(const id of ['wb-hash-spec','wb-hash-spec-pane'])hashInto(id,data.hashes.specification);
  hashInto('wb-hash-sheet',data.hashes.decision_sheet);hashInto('wb-hash-findings',data.hashes.findings_review);
  hashInto('wb-hash-decisions',data.hashes.decision_record);hashInto('wb-hash-statements',data.hashes.owner_statements);hashInto('wb-hash-modelcheck',data.hashes.model_check);
  if(!decisions)hashInto('wb-hash-decisions-pane','');
  if(typeof DATA!=='undefined'&&DATA&&DATA.components)by('wb-board-facts').textContent=DATA.components.length+' references'+(DATA.width&&DATA.height?' · '+(+Number(DATA.width).toFixed(3))+' x '+(+Number(DATA.height).toFixed(3))+' mm':'');
  const server=by('wb-status-server'),page=by('wb-hash-page');
  if(location.protocol==='file:'){server.textContent='opened as a file: open it from the review server for live 3D, tasks and the page hash';return;}
  fetch('/health',{cache:'no-store'}).then(response=>{if(!response.ok)throw Error('unavailable');return response.json();}).then(health=>{
   const key=decodeURIComponent(location.pathname).replace(/^\/+/,''),hash=(health.page_hashes||{})[key];
   server.textContent='server '+location.host+' ok';
   if(hash){page.textContent=short(hash);page.title=hash;}else page.textContent='not reported by this server';
  }).catch(()=>{server.textContent='server unavailable';});
 }

 // Popovers (Menu, Scope, Evidence) close on a click outside and on Escape.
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

 buildStatus();buildSpecification();buildDecisions();buildQuestions();buildModelFindings();buildBoardChecks();apply();
 const initial=window.reviewComponentSelection?window.reviewComponentSelection.references():[];
 if(initial.length){inspectParts(initial);markRows();}
 window.productWorkbench={state:()=>({...state}),go,selectRequirement,openDecision,openStatement};
})();

// Owner read-backs (review/return_jobs.py): the server picks the file; the page only starts and watches.
(()=>{
 const fusion=document.getElementById('wb-return-fusion'),kicad=document.getElementById('wb-return-kicad'),out=document.getElementById('wb-return-status');
 if(!fusion||location.protocol==='file:'){if(fusion){fusion.hidden=true;kicad.hidden=true;}return;}
 let token=null,timer=null;
 const show=state=>{
  const inbox=state.inbox&&state.inbox.fusion;
  fusion.title=inbox?'Read back '+inbox.name+' ('+inbox.saved+') and publish':'Drop a returned .f3z into the chat first';
  const j=state.job;if(!j){out.textContent='';return false;}
  if(j.state==='running'){out.textContent='Reading back '+(j.kind==='fusion'?'Fusion':'KiCad')+' since '+j.started+' …';return true;}
  out.textContent=j.state==='failed'?'Read-back failed: '+(j.error||('exit '+j.exit_code))+' (log '+j.log+')'
   :j.changed===false?'Nothing to read back: '+(j.reason||'no difference')
   :j.published?'Read back and published at '+j.finished+'; reloading.':'Read-back finished at '+j.finished+'.';
  if(j.published&&j.state==='complete')setTimeout(()=>location.reload(),2000);
  return false;};
 const poll=async()=>{try{const r=await fetch('/api/returns',{cache:'no-store'});const d=await r.json();token=d.csrf_token;
   if(show(d)){timer=setTimeout(poll,3000);}else{timer=null;fusion.disabled=kicad.disabled=false;}}catch(e){out.textContent='Read-back status unavailable';}};
 const start=async kind=>{fusion.disabled=kicad.disabled=true;out.textContent='Starting…';
  try{if(!token)await poll();const r=await fetch('/api/returns/'+kind,{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':token},body:'{}'});
   const d=await r.json();if(!r.ok)throw Error(d.error||'Could not start');if(!timer)poll();}
  catch(e){out.textContent=e.message;fusion.disabled=kicad.disabled=false;}};
 fusion.addEventListener('click',()=>start('fusion'));kicad.addEventListener('click',()=>start('kicad'));
 poll();
})();

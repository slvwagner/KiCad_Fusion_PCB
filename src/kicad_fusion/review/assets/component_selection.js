/* Revision-bound selection shared by schematic, PCB, 3D and sibling review tabs. */
(()=>{
 'use strict';
 const data=window.COMPONENT_SELECTION_DATA;if(!data)return;
 const byId=id=>document.getElementById(id),board=typeof DATA!=='undefined'?DATA:null;
 const known=new Set([...data.board_references,...data.components.map(c=>c.reference)]);
 const revision=data.board_sha256+':'+data.schematic_sha256+':'+data.schematic_revision,key='review-component-selection-v1:'+revision;
 const origin=crypto.randomUUID(),channel=typeof BroadcastChannel!=='undefined'?new BroadcastChannel(key):null;
 let refs=[],quiet=false;const seen=new Set();
 function publish(references,{source='external',focus=true,broadcast=true}={}){
  refs=[...new Set(references)].filter(r=>known.has(r));
  const message={schema_version:1,revision,origin,id:crypto.randomUUID(),references:refs};
  paint(source,focus);window.dispatchEvent(new CustomEvent('review-component-selection',{detail:{references:[...refs],source}}));
  if(broadcast){try{localStorage.setItem(key,JSON.stringify(message));}catch{}channel?.postMessage(message);}
 }
 function receive(message){
  if(!message||message.schema_version!==1||message.revision!==revision||message.origin===origin||seen.has(message.id)||!Array.isArray(message.references))return;
  seen.add(message.id);if(seen.size>256)seen.delete(seen.values().next().value);publish(message.references,{source:'other-view',focus:true,broadcast:false});
 }
 function select(reference,options={}){
  publish(options.toggle?(refs.includes(reference)?refs.filter(r=>r!==reference):[...refs,reference]):[reference],options);
 }
 window.reviewComponentSelection={references:()=>[...refs],select,set:publish,clear:()=>publish([]),revision};
 function paint(source,focus){
  window.schematicView?.selectComponents?.(refs,{focus:focus&&source!=='schematic'});
  const available=board?refs.filter(r=>board.components.some(c=>c.reference===r)):[];
  if(board&&typeof choose==='function'){
   quiet=true;
   if(available.length){
    if(source!=='pcb')choose(available.at(-1));
    else selected=available.at(-1);
   }else selected=null;
   highlight();quiet=false;
  }
  if(window.board3D?.ready)window.board3D.select(available,focus&&window.boardView?.mode()==='3d',typeof side==='string'?side:'top');
  for(const row of document.querySelectorAll('#sw-component-rows tr[data-reference]'))row.setAttribute('aria-selected',String(refs.includes(row.dataset.reference)));
  const status=byId('component-selection-status');if(status){
   const missing=refs.filter(r=>!data.board_references.includes(r));
   status.textContent=refs.length?'Selected: '+refs.join(', ')+(missing.length?' · No PCB footprint: '+missing.join(', '):' · Shared with PCB'+(data.has_3d?' and 3D':'')):'Click a schematic component to select it. Ctrl/Cmd-click adds or removes a component.';
  }
 }
 if(board&&typeof choose==='function'){
  const oldChoose=choose;choose=function(reference,...args){const result=oldChoose(reference,...args);if(!quiet)select(reference,{source:'pcb',focus:true});return result;};
  const oldHighlight=highlight;highlight=function(...args){const result=oldHighlight(...args),group=byId('selection');
   if(group)for(const ref of refs.filter(r=>r!==selected)){const c=board.components.find(c=>c.reference===ref);if(!c||c.side!==side&&!byId('xray').checked)continue;
    const rect=document.createElementNS('http://www.w3.org/2000/svg','rect'),b=c.bounds;
    for(const [k,v] of Object.entries({x:b[0]-.2,y:b[1]-.2,width:b[2]-b[0]+.4,height:b[3]-b[1]+.4,'data-component-reference':ref}))rect.setAttribute(k,v);group.append(rect);
   }return result;};
 }
 window.addEventListener('review-component-picked',event=>select(event.detail.reference,{source:event.detail.source||'pcb',toggle:!!event.detail.toggle,focus:false}));
 window.addEventListener('board3d-ready',()=>paint('3d-ready',false));
 window.addEventListener('board3d-clear-selection',()=>publish([],{source:'3d',focus:false}));
 channel?.addEventListener('message',event=>receive(event.data));
 window.addEventListener('storage',event=>{if(event.key===key&&event.newValue){try{receive(JSON.parse(event.newValue));}catch{}}});
 const toolbar=byId('sch-toolbar');if(toolbar){
  const status=document.createElement('p');status.id='component-selection-status';status.setAttribute('role','status');toolbar.after(status);
  const clear=document.createElement('button');clear.type='button';clear.id='sch-clear-selection';clear.textContent='Clear selection';clear.onclick=()=>publish([],{focus:false});toolbar.append(clear);
  for(const [mode,title] of [['2d','Show PCB'],['3d','Show 3D']]){
   const link=document.createElement('a');link.textContent=title;link.id='sch-show-'+mode;link.href='review.html?view='+mode+'#board-view';
   link.style.cssText='color:var(--text);background:var(--control);border:1px solid var(--line);border-radius:4px;padding:5px 8px;font-size:12px;text-decoration:none';
   if(mode==='3d'&&!data.has_3d){link.setAttribute('aria-disabled','true');link.title='No 3D model is bound to this revision';link.onclick=e=>e.preventDefault();}
   else if(board)link.onclick=event=>{event.preventDefault();window.boardView?.set(mode);byId('board-column').scrollIntoView({block:'start'});window.scrollBy(0,-((byId('review-header')?.offsetHeight||0)+8));};
   toolbar.append(link);
  }
 }
 try{const saved=JSON.parse(localStorage.getItem(key)||'null');if(saved?.revision===revision&&Array.isArray(saved.references))refs=saved.references.filter(r=>known.has(r));}catch{}
 paint('initial',refs.length>0);
 const requested=new URL(location.href).searchParams.get('view');if(board&&requested==='3d')window.boardView?.set('3d');
})();

/* Reuse the actual board controls and handlers in a compact workspace.
   Contract port of the sibling display-controls module (vendor/PROVENANCE.md):
   unchanged except the header note. */
(()=>{
 // Initial review defaults only; later user changes remain in control.
 // X-ray defaults off (measured against the sibling artwork viewer, 2026-10-31:
 // a clean single face is the standing look; the reviewer re-arms it when a
 // placement question needs the other face).
 $('xray').checked=false;$('opacity').value='30';updateLayers();
 const main=document.getElementById('board-main'),column=main.querySelector(':scope > section'),faces=$('board-face-controls');
 main.classList.add('board-review-layout');column.id='board-column';
 const sidebar=document.createElement('aside');sidebar.id='display-sidebar';sidebar.setAttribute('aria-label','Layers and copper pours');
 const heading=document.createElement('h2');heading.textContent='Layers & pours';sidebar.append(heading);main.prepend(sidebar);
 const toggle=document.createElement('button');toggle.id='display-toggle';toggle.type='button';toggle.textContent='Layers & pours';toggle.setAttribute('aria-controls','display-sidebar');faces.prepend(toggle);
 const toolbar=$('xray').closest('.toolbar');faces.append(...toolbar.children);toolbar.remove();
 const small=matchMedia('(max-width:1050px)');let manual=false;
 function setOpen(open){sidebar.hidden=!open;main.classList.toggle('display-controls-hidden',!open);toggle.setAttribute('aria-expanded',String(open));updateView();}
 toggle.onclick=()=>{manual=true;setOpen(sidebar.hidden);};small.addEventListener('change',()=>{if(!manual)setOpen(!small.matches);});
 const hint=document.createElement('p');hint.className='display-selection-help';hint.id='display-selection-help';
 hint.textContent='Click or ↑/↓ to select · Shift+↑/↓: range · Ctrl/Cmd+↑/↓: focus · Ctrl/Cmd+Space: toggle · Ctrl/Cmd+Shift+↑/↓: add range. Ctrl/Cmd-click toggles; Shift-click selects a range.';sidebar.append(hint);
 const multi=document.createElement('button');multi.type='button';multi.id='display-multiselect';multi.textContent='Multi-select';multi.setAttribute('aria-pressed','false');sidebar.append(multi);
 multi.onclick=()=>multi.setAttribute('aria-pressed',String(multi.getAttribute('aria-pressed')!=='true'));
 const syncLists=[];
 function searchList(container,listId,searchId,label){
  const list=document.createElement('div');list.id=listId;list.className='display-option-list';list.tabIndex=0;
  list.setAttribute('role','listbox');list.setAttribute('aria-label',label);list.setAttribute('aria-multiselectable','true');list.setAttribute('aria-describedby','display-selection-help');
  const entries=[];let anchor=null,active=null,keyboardRange=null;
  for(const old of [...container.querySelectorAll(':scope > label')]){
   const row=document.createElement('div');row.className='display-option';row.id=listId+'-option-'+entries.length;row.setAttribute('role','option');
   row.append(...old.childNodes);old.remove();const input=row.querySelector('input');input.hidden=true;input.tabIndex=-1;
   row.dataset.optionValue=input.dataset.layer||input.dataset.pourNet;
   const item={row,input};entries.push(item);list.append(row);
  }
  const shown=()=>entries.filter(e=>!e.row.hidden);
  const checked=e=>e.input.dataset.layer ? !!visible.get(e.input.dataset.layer) : selectedPours.has(e.input.dataset.pourNet);
  function set(e,value){e.input.checked=value;if(e.input.dataset.layer)visible.set(e.input.dataset.layer,value);else if(value)selectedPours.add(e.input.dataset.pourNet);else selectedPours.delete(e.input.dataset.pourNet);}
  const status=document.createElement('p');status.id=listId+'-status';status.className='display-list-status';status.setAttribute('aria-live','polite');
  function sync(){
   const rows=shown();if(!active||active.row.hidden)active=rows.find(checked)||rows[0]||null;
   for(const e of entries){const selected=checked(e);e.input.checked=selected;e.row.setAttribute('aria-selected',String(selected));e.row.classList.toggle('is-active',e===active);}
   if(active)list.setAttribute('aria-activedescendant',active.row.id);else list.removeAttribute('aria-activedescendant');
   status.textContent=entries.filter(checked).length+' / '+entries.length+' selected'+(rows.length!==entries.length?' · '+rows.length+' shown':'');
  }
  function choose(item,event,toggle=false,single=false){
   keyboardRange=null;
   const rows=shown(),add=!single&&(event.ctrlKey||event.metaKey||multi.getAttribute('aria-pressed')==='true');
   if(event.shiftKey){
    const first=rows.includes(anchor)?anchor:item,a=rows.indexOf(first),b=rows.indexOf(item);
    if(!add)entries.forEach(e=>set(e,false));rows.slice(Math.min(a,b),Math.max(a,b)+1).forEach(e=>set(e,true));anchor=first;
   }else{const was=checked(item);if(!add&&!toggle)entries.forEach(e=>set(e,false));set(item,add||toggle?!was:true);anchor=item;}
   active=item;updateLayers();
  }
  list.addEventListener('click',event=>{const item=entries.find(e=>e.row===event.target.closest('[role=option]'));if(!item)return;list.focus({preventScroll:true});choose(item,event);});
  list.addEventListener('keydown',event=>{
   if(event.altKey)return;
   const rows=shown(),ctrl=event.ctrlKey||event.metaKey;if(!rows.length&&event.key!=='Escape')return;
   if(ctrl&&event.key.toLowerCase()==='a'){event.preventDefault();keyboardRange=null;rows.forEach(e=>set(e,true));updateLayers();return;}
   if(event.key==='Escape'){event.preventDefault();keyboardRange=null;entries.forEach(e=>set(e,false));anchor=null;updateLayers();return;}
   if(event.key===' '||event.key==='Enter'){event.preventDefault();choose(active||rows[0],event,event.key===' ');return;}
   if(!['ArrowDown','ArrowUp','Home','End'].includes(event.key))return;event.preventDefault();
   let index=rows.indexOf(active);index=event.key==='Home'?0:event.key==='End'?rows.length-1:Math.max(0,Math.min(rows.length-1,index+(event.key==='ArrowDown'?1:-1)));
   const item=rows[index];
   if(event.shiftKey){
    if(!keyboardRange||keyboardRange.additive!==ctrl||!rows.includes(keyboardRange.anchor)){
     keyboardRange={anchor:rows.includes(anchor)?anchor:(active||item),additive:ctrl,base:new Set(ctrl?entries.filter(checked):[])};
    }
    anchor=keyboardRange.anchor;const a=rows.indexOf(anchor);
    entries.forEach(e=>set(e,keyboardRange.base.has(e)));
    rows.slice(Math.min(a,index),Math.max(a,index)+1).forEach(e=>set(e,true));active=item;updateLayers();
   }else if(ctrl){keyboardRange=null;active=item;anchor=item;sync();}else choose(item,event,false,true);
   const bounds=item.row.getBoundingClientRect(),viewport=list.getBoundingClientRect();
   if(bounds.top<viewport.top)list.scrollTop+=bounds.top-viewport.top;
   else if(bounds.bottom>viewport.bottom)list.scrollTop+=bounds.bottom-viewport.bottom;
  });
  list.addEventListener('keyup',event=>{if(event.key==='Shift')keyboardRange=null;});
  const search=document.createElement('input');search.type='search';search.id=searchId;search.placeholder=label;search.setAttribute('aria-label',label);
  search.addEventListener('input',()=>{keyboardRange=null;const q=search.value.trim().toLowerCase();for(const e of entries)e.row.hidden=!e.row.textContent.toLowerCase().includes(q);sync();});
  container.append(search,list,status);syncLists.push(sync);sync();return list;
 }
 const layers=$('layers');sidebar.append(layers);searchList(layers,'layer-list','layer-search','Find a layer');
 const actions=document.createElement('div');actions.className='display-list-actions';
 for(const [label,enabled] of [['All layers',true],['No layers',false]]){
  const button=document.createElement('button');button.type='button';button.textContent=label;button.id=enabled?'layers-all':'layers-none';
  button.onclick=()=>{for(const input of layers.querySelectorAll('[data-layer]')){input.checked=enabled;visible.set(input.dataset.layer,enabled);}updateLayers();};actions.append(button);
 }
 layers.insertBefore(actions,$('layer-search'));
 const pours=$('pour-panel');sidebar.append(pours);searchList($('pour-nets'),'pour-list','pour-search','Find a pour net');
 // Visual styles use the exact saved paths, including clearance holes.
 const styleLabel=document.createElement('label');styleLabel.textContent='Pour display';
 const pourStyle=document.createElement('select');pourStyle.id='pour-style';pourStyle.setAttribute('aria-label','Pour display style');
 for(const [value,label] of [['filled','Translucent fill + boundary'],['hatched','Hatched fill + boundary'],['outline','Boundary only']]){const option=document.createElement('option');option.value=value;option.textContent=label;pourStyle.append(option);}
 styleLabel.append(pourStyle);pours.insertBefore(styleLabel,pours.firstChild);
 const styleHint=document.createElement('p');styleHint.className='display-selection-help';styleHint.textContent='Display only. Copper geometry and thermal settings come from your Fusion export.';styleLabel.after(styleHint);
 function applyPourStyle(){
  for(const group of projection.querySelectorAll('[data-pour-id]')){
   const p=DATA.pours.find(p=>p.id===group.dataset.pourId);if(!p)continue;
   if(pourStyle.value==='hatched'&&!group.querySelector('pattern')){
    const defs=document.createElementNS(svgNS,'defs'),pattern=document.createElementNS(svgNS,'pattern'),line=document.createElementNS(svgNS,'path');
    pattern.id='hatch-'+p.id;pattern.setAttribute('patternUnits','userSpaceOnUse');pattern.setAttribute('width','.8');pattern.setAttribute('height','.8');
    line.setAttribute('d','M -.2 .2 L .2 -.2 M 0 .8 L .8 0 M .6 1 L 1 .6');line.setAttribute('stroke',p.color);line.setAttribute('stroke-width','.12');line.setAttribute('fill','none');pattern.append(line);defs.append(pattern);group.prepend(defs);
   }
   for(const path of group.querySelectorAll('path[fill-rule="evenodd"]')){
    path.setAttribute('fill',pourStyle.value==='outline'?'none':pourStyle.value==='hatched'?'url(#hatch-'+p.id+')':p.color);
    path.setAttribute('stroke',p.color);path.setAttribute('stroke-width','.65');path.setAttribute('vector-effect','non-scaling-stroke');
   }
  }
 }
 pourStyle.onchange=()=>{applyPourStyle();updateLayers();};
 // Existing all/none and artwork controls share the same authoritative state.
 const previousUpdateLayers=updateLayers;updateLayers=function(...args){const result=previousUpdateLayers.apply(this,args);applyPourStyle();syncLists.forEach(sync=>sync());return result;};
 const note=document.querySelector('body > .note');if(note){const details=document.createElement('details');details.id='artwork-notes';const summary=document.createElement('summary');summary.textContent='Artwork scope and limitations';note.before(details);details.append(summary,note);}
 const toolbarSize=()=>{document.querySelector('.stage').style.setProperty('--board-controls-bottom',(faces.offsetHeight+16)+'px');updateView();};
 new ResizeObserver(toolbarSize).observe(faces);setOpen(!small.matches);toolbarSize();
})();

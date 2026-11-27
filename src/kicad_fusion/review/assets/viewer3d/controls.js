/* Adopted from the sibling review implementation (board3d_controls.js),
   with merged native-project mode; it builds the 2D/3D/KiCad mode bar, the mode switch, the retry/status
   chips, the 3D x-ray controls and the sidebar 3D visibility lists, and
   drives this build's viewer through the same window.board3D contract.
   Source and deltas are recorded in vendor/PROVENANCE.md. */
/* Current-board 3D view and source-bound model review, sharing the existing review selection. */
(()=>{
 const $=id=>document.getElementById(id);
 // A bound assembly can be reviewed before a 2D board has been supplied.
 // In that case the board viewer's globals and selection model do not exist.
 if(typeof DATA==='undefined'){
  const host=$('views3d-live');if(!host)return;
  host.hidden=false;
  window.board3DModel=createBoard3DLoader(host.dataset.model);
  window.boardView={mode:()=> '3d'};
  const retry=document.createElement('button');retry.type='button';retry.textContent='Retry 3D load';retry.hidden=true;
  host.prepend(retry);retry.onclick=()=>window.retryBoard3D?.();
  window.addEventListener('board3d-load-start',()=>{retry.hidden=true;});
  window.addEventListener('board3d-load-error',()=>{retry.hidden=false;});
  window.addEventListener('board3d-picked',event=>{
   const ref=event.detail.reference;window.board3D?.select(ref?[ref]:[],!!event.detail.fit);
  });
  window.addEventListener('board3d-clear-selection',()=>window.board3D?.select([]));
  requestAnimationFrame(()=>window.startBoard3D());
  return;
 }
 const column=$('board-column'),stage=column.querySelector('.stage');
 const mode=document.createElement('div');mode.id='board-view-mode';mode.setAttribute('role','group');mode.setAttribute('aria-label','Board view');mode.innerHTML='<button id="board-view-2d" type="button" aria-pressed="true">2D</button> <button id="board-view-3d" type="button" aria-pressed="false">3D</button>';stage.before(mode);if(window.KICAD_REVIEW){const b=document.createElement('button');b.id='board-view-kicad';b.type='button';b.textContent='KiCad';b.setAttribute('aria-pressed','false');mode.append(b);}
 const nativePanel=$('kicad-review-panel');if(nativePanel){mode.after(nativePanel);nativePanel.hidden=true;}
 const host=$('views3d-live');mode.after(host);host.hidden=true;const cameraButtons=$('views3d-live-buttons');mode.append(cameraButtons);cameraButtons.hidden=true;let viewMode='2d',started=false,lastVisibleSelection=null,switchRequest=0;
 const dataStatus=document.createElement('span');dataStatus.id='board3d-data-status';dataStatus.setAttribute('role','status');dataStatus.style.fontSize='12px';dataStatus.textContent='3D data queued';mode.append(dataStatus);
 const retry=document.createElement('button');retry.id='board3d-data-retry';retry.type='button';retry.textContent='Retry 3D load';retry.hidden=true;mode.append(retry);
 window.board3DModel=createBoard3DLoader(host.dataset.model,{onState:s=>{
  dataStatus.textContent=s.phase==='loading'?'3D data: '+(s.total?Math.round(100*s.loaded/s.total)+'%':(s.loaded/1048576).toFixed(1)+' MB'):s.phase==='downloaded'?'3D data ready':s.phase==='ready'?'3D ready':s.phase==='error'?'3D data: '+s.error:'3D data queued';retry.hidden=s.phase!=='error';
 }});
 retry.onclick=()=>{if(window.retryBoard3D)window.retryBoard3D();else board3DModel.load().catch(()=>{});};
 window.addEventListener('board3d-load-start',()=>{retry.hidden=true;});
 window.addEventListener('board3d-load-error',event=>{dataStatus.textContent='3D load: '+event.detail;retry.hidden=false;});
 const preload=()=>{if(board3DModel.state().phase!=='ready')board3DModel.load().catch(()=>{});};
 if(window.requestIdleCallback)requestIdleCallback(preload,{timeout:1500});else setTimeout(preload,100);
 const xrayButton=document.createElement('button');xrayButton.type='button';xrayButton.id='board3d-xray';xrayButton.textContent='X-ray';xrayButton.setAttribute('aria-pressed','false');xrayButton.disabled=true;cameraButtons.append(xrayButton);
 const xrayLabel=document.createElement('label');xrayLabel.textContent='Opacity ';const xrayRange=document.createElement('input');xrayRange.id='board3d-xray-opacity';xrayRange.type='range';xrayRange.min='10';xrayRange.max='80';xrayRange.value='30';xrayRange.setAttribute('aria-label','3D X-ray opacity');xrayRange.style.width='80px';xrayRange.disabled=true;const xrayValue=document.createElement('span');xrayValue.textContent='30%';xrayLabel.append(xrayRange,xrayValue);cameraButtons.append(xrayLabel);
 xrayButton.onclick=()=>board3D.setXray(!board3D.xrayState().enabled,Number(xrayRange.value)/100);xrayRange.oninput=()=>board3D.setXray(true,Number(xrayRange.value)/100);
 window.addEventListener('board3d-xray-changed',()=>{const s=board3D.xrayState();xrayButton.setAttribute('aria-pressed',String(s.enabled));xrayRange.disabled=!s.enabled;xrayRange.value=String(Math.round(s.opacity*100));xrayValue.textContent=xrayRange.value+'%';});
 const displayToggle=$('display-toggle');mode.prepend(displayToggle);
 const sidebar=$('display-sidebar'),heading=sidebar.querySelector('h2'),threePanel=document.createElement('div');threePanel.id='display-3d';threePanel.hidden=true;sidebar.append(threePanel);threePanel.textContent='3D layer and component controls load with the model.';
 const refs=()=>window.reviewComponentSelection?.references().length?window.reviewComponentSelection.references().filter(r=>DATA.components.some(c=>c.reference===r)):selected?[selected]:chosenFinding?[...new Set([...selectedFindings].flatMap(id=>{const f=findingById.get(id);return f.kind==='routing_detour'?detourReferences(f):(f.references||[])}))]:[];
 const sync=(focus=false)=>{if(window.board3D?.ready){const current=refs();window.board3D.select(current,focus&&viewMode==='3d',side);if(viewMode==='3d')lastVisibleSelection=JSON.stringify(current)}};
 function switchMode(next){
  if(!['2d','3d',...(nativePanel?['kicad']:[])].includes(next))return;if(next===viewMode)return;const request=++switchRequest;viewMode=next;cameraButtons.hidden=next!=='3d';stage.hidden=next!=='2d';host.hidden=next!=='3d';$('board-view-2d').setAttribute('aria-pressed',String(next==='2d'));$('board-view-3d').setAttribute('aria-pressed',String(next==='3d'));
  if(nativePanel){nativePanel.hidden=next!=='kicad';$('board-view-kicad').setAttribute('aria-pressed',String(next==='kicad'));displayToggle.hidden=next==='kicad';dataStatus.hidden=next==='kicad';}
  const is3D=next==='3d';$('layer-card').hidden=is3D;$('pour-card').hidden=is3D;threePanel.hidden=!is3D;heading.textContent=displayToggle.textContent=is3D?'Layers & components':'Layers & pours';
  if(is3D){if(!started){
   dataStatus.textContent='Opening 3D…';const canvas=$('views3d-canvas');canvas.style.height='70vh';canvas.style.background='#0b1117';let hint=$('board3d-starting');if(!hint){hint=document.createElement('p');hint.id='board3d-starting';hint.setAttribute('role','status');hint.textContent='Preparing 3D view…';canvas.append(hint);}
   // Paint the mode change before WebGL/GLTF initialization can occupy the main thread.
   requestAnimationFrame(()=>requestAnimationFrame(()=>setTimeout(()=>{if(request!==switchRequest||viewMode!=='3d'||started)return;started=true;$('board3d-starting')?.remove();window.startBoard3D();},0)));
  }else sync(false)}else {if(!started){$('board3d-starting')?.remove();dataStatus.textContent=board3DModel.state().phase==='downloaded'?'3D data ready':'3D data loading…';}updateView();}
  window.dispatchEvent(new Event('resize'));window.dispatchEvent(new Event('board-view-mode-changed'));
 }
 $('board-view-2d').onclick=()=>switchMode('2d');$('board-view-3d').onclick=()=>switchMode('3d');if(nativePanel)$('board-view-kicad').onclick=()=>switchMode('kicad');
 window.addEventListener('board3d-ready',()=>{
  xrayButton.disabled=false;threePanel.replaceChildren();const note=document.createElement('p');note.className='display-selection-help';note.textContent=BOARD3D_DATA.source_kind==='step_assembly'?'Supplied STEP geometry. Component XY origins and rotations match the PCB; the source and thickness note appear below the view. X-ray makes board surfaces transparent.':'3D contains board surfaces, holes, pads, fiducials, silkscreen and component models. X-ray makes these surfaces transparent; tracks and copper pours are available in 2D.';threePanel.append(note);
  // The rendered-coverage law, stated in numbers: a board whose parts did
  // not render is never silently shown done. Placement rows only (feature
  // rows are board geometry, not models).
  const placementRows=BOARD3D_DATA.rows.filter(r=>!r.feature_kind);
  const modelled=placementRows.filter(r=>r.status==='modelled').length,flat=placementRows.length-modelled;
  if(placementRows.length){const p=document.createElement('p');p.id='board3d-coverage';p.textContent=modelled+'/'+placementRows.length+' placements carry the current model set'+(flat?' — '+flat+' render flat (never with lookalikes):':' — (every instance modelled):');p.style.fontWeight='600';threePanel.append(p);}
  const missing=BOARD3D_DATA.rows.filter(r=>!r.feature_kind&&r.status==='missing model');if(missing.length){const p=document.createElement('p');p.id='board3d-missing-models';p.textContent=missing.map(r=>r.reference+' ('+(r.family||'?')+' · '+(r.quality||'no family match')+')').join(', ');threePanel.append(p);}
  const lists=[];
  function addList(groups,id,label,labelFor){
   const container=document.createElement('fieldset');threePanel.append(container);const byId=new Map(groups.map(g=>[g.uuid,g]));
   for(const g of groups){const row=document.createElement('label'),input=document.createElement('input');input.type='checkbox';input.dataset.option=g.uuid;input.checked=g.visible;row.append(input,document.createTextNode(labelFor(g)));container.append(row);}
   const update=()=>{board3D.refreshVisibility();boardDisplayLists.refresh();};
   const list=boardDisplayLists.create(container,id,id+'-search','Find '+label.toLowerCase(),{checked:key=>byId.get(key).visible,set:(key,on)=>{byId.get(key).visible=on;},update});lists.push(list);
   const actions=document.createElement('div');actions.className='display-list-actions';
   for(const [text,on] of [['Show all',true],['Hide all',false]]){const b=document.createElement('button');b.type='button';b.textContent=text;b.id=id+(on?'-all':'-none');b.onclick=()=>{groups.forEach(g=>g.visible=on);update();};actions.append(b);}container.prepend(actions);
   boardDisplayLists.card(container,id+'-card',label,()=>groups.filter(g=>g.visible).length);
  }
  addList(board3D.boardGroups(),'board3d-layer-list','3D layers',g=>g.userData.label);
  addList([...board3D.groups()].sort((a,b)=>a.name.localeCompare(b.name,undefined,{numeric:true})),'board3d-component-list',BOARD3D_DATA.rows.some(r=>r.feature_kind)?'Components & fiducials':'Components',g=>{const row=BOARD3D_DATA.rows.find(r=>r.reference===g.name);return g.name+' · '+(row?row.value+' · '+row.side:g.userData.family||'');});
  window.addEventListener('board3d-visibility-changed',()=>boardDisplayLists.refresh());sync(false);
 });
 const oldPaint=paintSelection;paintSelection=function(...args){const v=oldPaint.apply(this,args);sync(false);return v};
 const oldFocus=focusFinding;focusFinding=function(f,fit=true){const v=oldFocus.call(this,f,fit);sync(fit);return v};
 const oldChoose=choose;choose=function(ref,fit=viewMode==='2d'){const previousView=[...view],previousSide=side;const v=oldChoose(ref);if(viewMode==='3d'&&!fit){view=previousView;side=previousSide;updateView()}sync(fit);return v};
 function clearModelSelection(){selected=null;chosenFinding=null;sync(false)}
 window.addEventListener('board3d-clear-selection',clearModelSelection);
 window.addEventListener('board3d-picked',e=>{if(e.detail.reference===null){if(window.reviewComponentSelection)window.reviewComponentSelection.clear();else clearModelSelection();return}if(DATA.components.some(c=>c.reference===e.detail.reference)){if(window.reviewComponentSelection)window.reviewComponentSelection.select(e.detail.reference,{source:'3d',focus:!!e.detail.fit,toggle:!!e.detail.toggle});else choose(e.detail.reference,!!e.detail.fit)}});
 window.boardView={mode:()=>viewMode,set:switchMode};
})();

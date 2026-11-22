/* Engine SVG is validated by the builder; notes never enter innerHTML. */
(()=>{
 'use strict';
 const doc=JSON.parse(document.getElementById('schematic-review-data').textContent);
 const el=id=>document.getElementById(id),canvas=el('sch-canvas'),select=el('sch-sheet');
 const key='schematic-notes-v1:'+doc.revision;
 const sheetViews=new Map();
 let notes=[],selected=0,box,initial,location=null,drag=null,texts=[],readSize=1,viewMode='read',focusLabel=null,componentRefs=[];
 const stage=el('sch-stage'),overview=el('sch-overview');
 // Map KiCad plot colors explicitly. Original styles remain intact for light mode.
 const darkPalette={'#000000':'#e6edf3','#0f0f0f':'#e6edf3','#f5f4ef':'#0d1117','#ffffc2':'#202a36',
  '#009600':'#3fb950','#008000':'#3fb950','#840000':'#ff7b72','#a90000':'#ff9b91',
  '#006464':'#79c0ff','#008484':'#79c0ff','#0000c2':'#a5b4fc','#0000ff':'#a5b4fc'};
 function themeArtwork(svg){
  for(const node of svg.querySelectorAll('[style],[fill],[stroke]')){
   for(const property of ['fill','stroke']){
    const original=(node.style.getPropertyValue(property)||node.getAttribute(property)||'').trim().toLowerCase();
    // CSSStyleDeclaration may normalize hex to rgb; compare the numeric color.
    const channels=/^rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)$/.exec(original);
    const color=channels?'#'+channels.slice(1).map(n=>Number(n).toString(16).padStart(2,'0')).join(''):original;
    if(darkPalette[color]){
     node.setAttribute('data-sch-'+property,color);
     node.style.setProperty('--sch-dark-'+property,darkPalette[color]);
    }
   }
  }
 }
 function syncPageTheme(){
  const dark=document.documentElement.dataset.theme!=='light';
  stage.dataset.dark=String(dark);el('sch-dark').checked=dark;
 }
 // The page owns the persisted preference; old drawing-only preferences no
 // longer override it. Observe initial restoration as well as either control.
 new MutationObserver(syncPageTheme).observe(document.documentElement,
  {attributes:true,attributeFilter:['data-theme']});
 syncPageTheme();
 const feedback=text=>{el('sch-feedback').textContent=text;};
 try{const stored=JSON.parse(localStorage.getItem(key)||'[]');if(Array.isArray(stored))notes=stored;}catch{feedback('Browser storage unavailable. Export notes before closing.');}
 const ns='http://www.w3.org/2000/svg';
 function point(event){return new DOMPoint(event.clientX,event.clientY).matrixTransform(canvas.getScreenCTM().inverse());}
 function update(){
  canvas.setAttribute('viewBox',box.join(' '));
  const viewport=overview.querySelector('[data-viewport]');
  if(viewport){const inverse=canvas.getScreenCTM().inverse(),r=canvas.getBoundingClientRect();
   const a=new DOMPoint(r.left,r.top).matrixTransform(inverse),b=new DOMPoint(r.right,r.bottom).matrixTransform(inverse);
   for(const [k,v] of Object.entries({x:a.x,y:a.y,width:b.x-a.x,height:b.y-a.y}))viewport.setAttribute(k,v);
  }
  const px=readSize*Math.abs(canvas.getScreenCTM().a);
  el('sch-scale').textContent=(viewMode==='overview'?'Overview · ':'')+'Small labels ≈ '+Math.round(px)+' px';
  el('sch-read').setAttribute('aria-pressed',String(viewMode==='read'));
 }
 function readAt(at){
  viewMode='read';const r=canvas.getBoundingClientRect(),scale=16/readSize;
  const center=at||{x:box[0]+box[2]/2,y:box[1]+box[3]/2};
  // A hidden pane has no size yet: keep the centre, and the resize observer
  // sets the reading scale when the pane is shown.
  const width=r.width?r.width/scale:initial[2],height=r.height?r.height/scale:initial[3];
  box=[center.x-width/2,center.y-height/2,width,height];update();
 }
 function fit(){viewMode='overview';box=[...initial];update();}
 // A page may ask for a sheet's first view at reading size instead of the whole
 // sheet (window.SCHEMATIC_REVIEW_OPTIONS={firstView:'read'}); Whole sheet stays
 // one click away and a remembered view of the sheet always wins.
 const firstRead=window.SCHEMATIC_REVIEW_OPTIONS?.firstView==='read';
 let autoCentre=null;
 function contentCentre(){
  const rows=components().filter(c=>c.sheet===selected).map(c=>c.bounds||[c.x,c.y,c.x,c.y]);
  if(!rows.length)return {x:initial[0]+initial[2]/2,y:initial[1]+initial[3]/2};
  return {x:(Math.min(...rows.map(b=>b[0]))+Math.max(...rows.map(b=>b[2])))/2,y:(Math.min(...rows.map(b=>b[1]))+Math.max(...rows.map(b=>b[3])))/2};
 }
 function firstView(){
  if(!firstRead){fit();return;}
  autoCentre=contentCentre();readAt(autoCentre);
 }
 // The component positions arrive after this script: centre the first sheet on
 // its parts once they are there, unless the reader has already moved the view.
 if(firstRead)document.addEventListener('DOMContentLoaded',()=>{
  if(!box||!autoCentre||viewMode!=='read')return;
  if(Math.abs(box[0]+box[2]/2-autoCentre.x)>1e-6||Math.abs(box[1]+box[3]/2-autoCentre.y)>1e-6)return;
  firstView();
 },{once:true});
 function zoom(factor,p){viewMode='custom';const at=p||{x:box[0]+box[2]/2,y:box[1]+box[3]/2};box=[at.x+(box[0]-at.x)*factor,at.y+(box[1]-at.y)*factor,box[2]*factor,box[3]*factor];update();}
 function selectLabel(row){
  focusLabel=row;el('sch-selected-text').textContent=row.text;
  canvas.querySelector('[data-highlight]')?.remove();
  const rect=document.createElementNS(ns,'rect');rect.dataset.highlight='true';
  for(const [k,v] of Object.entries({x:row.x-.5,y:row.y-.5,width:row.w+1,height:row.h+1,fill:'none',stroke:'#ffcf62','stroke-width':.15,'pointer-events':'none'}))rect.setAttribute(k,v);
  canvas.append(rect);
 }
 function focus(row){selectLabel(row);readAt({x:row.x+row.w/2,y:row.y+row.h/2});}
 function components(){return window.COMPONENT_SELECTION_DATA?.components||[];}
 function componentMarkers(){
  canvas.querySelector('[data-component-selection]')?.remove();
  const group=document.createElementNS(ns,'g');group.dataset.componentSelection='true';group.setAttribute('pointer-events','none');
  for(const c of components().filter(c=>c.sheet===selected&&componentRefs.includes(c.reference))){
   const b=c.bounds||[c.x-2,c.y-2,c.x+2,c.y+2],rect=document.createElementNS(ns,'rect');
   for(const [k,v] of Object.entries({x:b[0],y:b[1],width:b[2]-b[0],height:b[3]-b[1],fill:'#ffd16622',stroke:'#ffd166','stroke-width':2,'vector-effect':'non-scaling-stroke','data-reference':c.reference}))rect.setAttribute(k,v);
   const title=document.createElementNS(ns,'title');title.textContent=c.reference+(c.bounds?'':' (symbol anchor)');rect.append(title);group.append(rect);
  }canvas.append(group);
 }
 function selectComponents(references,{focus=false}={}){
  componentRefs=[...references];const matches=components().filter(c=>componentRefs.includes(c.reference));
  if(focus&&matches.length){const active=matches.filter(c=>c.reference===componentRefs.at(-1)),c=active.find(c=>c.sheet===selected)||active[0]||matches[0];
   if(c.sheet!==selected){select.value=String(c.sheet);showSheet();}
   const b=c.bounds;readAt(b?{x:(b[0]+b[2])/2,y:(b[1]+b[3])/2}:{x:c.x,y:c.y});
  }
  componentMarkers();
  if(matches.length)el('sch-selected-text').textContent=matches.map(c=>[c.reference,c.value].filter(Boolean).join(' · ')).join('; ');
 }
 function indexText(){
  const inverse=canvas.getScreenCTM().inverse();
  texts=[...canvas.querySelectorAll('[data-artwork] text')].map(t=>{
   const b=t.getBBox(),m=inverse.multiply(t.getScreenCTM());
   const points=[[b.x,b.y],[b.x+b.width,b.y],[b.x,b.y+b.height],[b.x+b.width,b.y+b.height]].map(([x,y])=>new DOMPoint(x,y).matrixTransform(m));
   const xs=points.map(p=>p.x),ys=points.map(p=>p.y);
   return {text:t.textContent.trim(),x:Math.min(...xs),y:Math.min(...ys),w:Math.max(...xs)-Math.min(...xs),h:Math.max(...ys)-Math.min(...ys),size:parseFloat(t.getAttribute('font-size'))};
  }).filter(t=>t.text&&Number.isFinite(t.size)&&t.size>0);
  // Readability is a screen-space target, not a CAD text-size change.
  readSize=Math.min(...texts.map(t=>t.size),1.27);
  if(!Number.isFinite(readSize)||readSize<=0)readSize=1.27;
  const jump=el('sch-jump');jump.replaceChildren(new Option('Component…',''));
  texts.map((t,i)=>({t,i})).filter(({t})=>/^[A-Z]{1,4}\d+[A-Z]?$/.test(t.text))
   .sort((a,b)=>a.t.text.localeCompare(b.t.text,undefined,{numeric:true})).forEach(({t,i})=>jump.add(new Option(t.text,String(i))));
 }
 function search(){
  const query=el('sch-search').value.trim().toLowerCase(),results=el('sch-results');results.replaceChildren();
  if(!query)return;
  const matches=texts.filter(t=>t.text.toLowerCase().includes(query));
  const count=document.createElement('small');count.textContent=matches.length+' matching labels';results.append(count);
  for(const row of matches.slice(0,40)){const button=document.createElement('button');button.type='button';button.textContent=row.text;button.onclick=()=>focus(row);results.append(button);}
  if(matches.length>40){const more=document.createElement('p');more.textContent='First 40 shown. Narrow the search for the remaining labels.';results.append(more);}
 }
 function markers(){
  canvas.querySelector('[data-notes]')?.remove();const g=document.createElementNS(ns,'g');g.dataset.notes='true';
  notes.forEach((note,i)=>{if(note.sheet_sha256!==doc.sheets[selected].sha256)return;
   const circle=document.createElementNS(ns,'circle');circle.setAttribute('cx',note.x);circle.setAttribute('cy',note.y);circle.setAttribute('r',1.8);circle.setAttribute('fill','#f5aa26');circle.setAttribute('stroke','#503100');circle.setAttribute('stroke-width','.3');
   const title=document.createElementNS(ns,'title');title.textContent=note.text;circle.append(title);g.append(circle);
   const text=document.createElementNS(ns,'text');text.setAttribute('x',note.x);text.setAttribute('y',note.y+.7);text.setAttribute('text-anchor','middle');text.setAttribute('font-size','2');text.setAttribute('fill','#111');text.textContent=i+1;g.append(text);
  });canvas.append(g);
 }
 function showSheet(){
  // Keep each sheet's latest view for this page session. Explicit navigation
  // (components, findings and notes) can still focus its requested location.
  if(box)sheetViews.set(selected,{box:[...box],viewMode});
  selected=Number(select.value);const svg=new DOMParser().parseFromString(doc.sheets[selected].svg,'image/svg+xml').documentElement;
  const savedView=sheetViews.get(selected);drag=null;
  initial=svg.getAttribute('viewBox').trim().split(/[ ,]+/).map(Number);box=[...initial];
  for(const rect of svg.querySelectorAll('rect')){
   if(Math.abs(Number(rect.getAttribute('width'))-initial[2])<.01&&Math.abs(Number(rect.getAttribute('height'))-initial[3])<.01)rect.dataset.paper='true';
  }
  themeArtwork(svg);
  const art=document.createElementNS(ns,'g');art.dataset.artwork='true';
  art.append(...Array.from(svg.childNodes).map(n=>document.importNode(n,true)));canvas.replaceChildren(art);update();
  // Source drawings can extend beyond the paper; fit all engine artwork too.
  const extent=art.getBBox(),left=Math.min(initial[0],extent.x)-2,top=Math.min(initial[1],extent.y)-2;
  initial=[left,top,Math.max(initial[0]+initial[2],extent.x+extent.width)-left+2,Math.max(initial[1]+initial[3],extent.y+extent.height)-top+2];box=[...initial];update();
  const miniature=art.cloneNode(true);delete miniature.dataset.artwork;miniature.dataset.miniature='true';
  const viewport=document.createElementNS(ns,'rect');viewport.dataset.viewport='true';overview.replaceChildren(miniature,viewport);overview.setAttribute('viewBox',initial.join(' '));
  indexText();search();focusLabel=null;el('sch-selected-text').textContent='Click a label to read its full text here.';
  if(savedView){box=[...savedView.box];viewMode=savedView.viewMode;update();}
  else firstView();
  markers();componentMarkers();
  location=null;el('sch-location').textContent='Enable “Mark a note location”, then click the sheet.';
  window.dispatchEvent(new CustomEvent('schematic-sheet-changed',{detail:{sheet:selected}}));
 }
 function list(){el('sch-notes').replaceChildren();notes.forEach((note,i)=>{
  const li=document.createElement('li'),button=document.createElement('button');button.type='button';button.textContent=note.text;
  button.onclick=()=>{select.value=String(doc.sheets.findIndex(s=>s.sha256===note.sheet_sha256));showSheet();readAt({x:note.x,y:note.y});};
  li.append(button);el('sch-notes').append(li);
 });markers();}
 doc.sheets.forEach((sheet,i)=>{const option=document.createElement('option');option.value=i;option.textContent=sheet.title||sheet.name;select.append(option);});
 select.onchange=showSheet;el('sch-fit').onclick=fit;el('sch-read').onclick=()=>readAt();
 el('sch-jump').onchange=()=>{const value=el('sch-jump').value;if(value!=='')focus(texts[Number(value)]);};
 el('sch-search').oninput=search;
 el('sch-dark').onchange=()=>{
  if(el('sch-dark').checked!==(document.documentElement.dataset.theme!=='light'))el('theme-toggle').click();
  syncPageTheme();
 };
 el('sch-clear-text').onchange=()=>{stage.dataset.clearText=String(el('sch-clear-text').checked);};
 function expand(value){el('schematic-review').classList.toggle('sch-expanded',value);el('sch-expand').textContent=value?'Exit expanded view':'Expand';el('sch-expand').setAttribute('aria-pressed',String(value));}
 el('sch-expand').onclick=()=>expand(!el('schematic-review').classList.contains('sch-expanded'));
 document.addEventListener('keydown',event=>{if(event.key==='Escape')expand(false);});
 new ResizeObserver(()=>{if(!box)return;if(viewMode==='read')readAt();else update();}).observe(canvas);
 overview.onpointerdown=event=>{if(event.button!==0)return;const p=new DOMPoint(event.clientX,event.clientY).matrixTransform(overview.getScreenCTM().inverse());readAt(p);};
 el('sch-in').onclick=()=>zoom(.75);el('sch-out').onclick=()=>zoom(1/.75);
 canvas.addEventListener('wheel',event=>{event.preventDefault();zoom(event.deltaY>0?1.15:1/1.15,point(event));},{passive:false});
 canvas.ondblclick=event=>{if(!el('sch-mark').checked)readAt(point(event));};
 canvas.onkeydown=event=>{
  const directions={ArrowLeft:[-.2,0],ArrowRight:[.2,0],ArrowUp:[0,-.2],ArrowDown:[0,.2]};
  if(directions[event.key]){const [x,y]=directions[event.key];box[0]+=x*box[2];box[1]+=y*box[3];update();event.preventDefault();}
  if(event.key==='Home'){fit();event.preventDefault();}if(event.key.toLowerCase()==='r')readAt();if(event.key==='+'||event.key==='=')zoom(.75);if(event.key==='-')zoom(1/.75);
 };
 el('sch-mark').onchange=()=>canvas.classList.toggle('marking',el('sch-mark').checked);
 canvas.onpointerdown=event=>{
  if(event.button!==0)return;
  if(el('sch-mark').checked){location=point(event);el('sch-location').textContent=`Location: ${location.x.toFixed(2)}, ${location.y.toFixed(2)} mm`;el('sch-note').focus();return;}
  drag={point:point(event),screen:{x:event.clientX,y:event.clientY},moved:false};canvas.setPointerCapture(event.pointerId);
 };
 canvas.onpointermove=event=>{if(!drag)return;drag.moved ||= Math.hypot(event.clientX-drag.screen.x,event.clientY-drag.screen.y)>3;const p=point(event);box[0]+=drag.point.x-p.x;box[1]+=drag.point.y-p.y;update();};
 canvas.onpointerup=event=>{if(drag&&!drag.moved){
  const p=point(event),hit=texts.filter(t=>p.x>=t.x-.3&&p.x<=t.x+t.w+.3&&p.y>=t.y-.3&&p.y<=t.y+t.h+.3).sort((a,b)=>a.w*a.h-b.w*b.h)[0];
  const candidates=components().filter(c=>c.sheet===selected),label=hit&&candidates.find(c=>c.reference===hit.text);
  const body=candidates.filter(c=>c.bounds&&p.x>=c.bounds[0]&&p.x<=c.bounds[2]&&p.y>=c.bounds[1]&&p.y<=c.bounds[3]).sort((a,b)=>(a.bounds[2]-a.bounds[0])*(a.bounds[3]-a.bounds[1])-(b.bounds[2]-b.bounds[0])*(b.bounds[3]-b.bounds[1]))[0];
  if(hit)selectLabel(hit);const component=label||body;
  if(component)window.reviewComponentSelection?.select(component.reference,{source:'schematic',focus:false,toggle:event.ctrlKey||event.metaKey});
 }drag=null;};canvas.onpointercancel=()=>{drag=null;};
 el('sch-save').onclick=()=>{
  const text=el('sch-note').value.trim();if(!text||!location){feedback('Choose a location and enter a comment.');return;}
  notes.push({sheet:doc.sheets[selected].name,sheet_sha256:doc.sheets[selected].sha256,x:location.x,y:location.y,text,created_at:new Date().toISOString()});
  try{localStorage.setItem(key,JSON.stringify(notes));feedback('Note saved in this browser.');}catch{feedback('Note is in memory only. Export notes before closing.');}
  el('sch-note').value='';location=null;el('sch-location').textContent='Choose another location for the next note.';list();
 };
 el('sch-export').onclick=()=>{
  const content={schema_version:1,kind:'schematic_review_notes',revision:doc.revision,schematic_sha256:doc.schematic_sha256,inputs:doc.inputs,notes};
  const url=URL.createObjectURL(new Blob([JSON.stringify(content,null,2)],{type:'application/json'}));
  const a=document.createElement('a');a.href=url;a.download='schematic-notes-'+doc.revision.slice(0,12)+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 };
 for(const [label,check] of [['Source connectivity',doc.parity],['KiCad ERC',doc.erc],['Wires drawn',doc.wire_drawing]].filter(([,check])=>check)){
  const badge=document.createElement('span');badge.textContent=label+': '+check.status;badge.className=check.status;el('sch-checks').append(badge);
  const p=document.createElement('p');p.textContent=label+': '+check.finding;el('sch-details').append(p);
 }
 const ul=document.createElement('ul');for(const violation of doc.violations){const li=document.createElement('li');li.textContent=`${violation.severity}: ${violation.description} (${violation.sheet}) — `+(violation.items||[]).map(i=>i.description).join('; ');ul.append(li);}el('sch-details').append(ul);
 if(doc.display_changes?.length){const p=document.createElement('p');p.textContent='Plot-only copy: missing wire, bus and junction drawing defaults were supplied from the recorded KiCad template. The reviewed project and its electrical rules were not changed.';el('sch-details').prepend(p);}
 for(const row of doc.capabilities){const tr=document.createElement('tr');for(const value of [row.feature,row.status]){const td=document.createElement('td');td.textContent=value;tr.append(td);}el('sch-capabilities').querySelector('tbody').append(tr);}
 el('sch-binding').textContent=`KiCad ${doc.engine} · schematic ${doc.schematic_sha256.slice(0,12)} · review ${doc.revision.slice(0,12)}`;
 const nav=el('review-navigation'),link=document.createElement('a');link.href='#schematic-review';link.textContent='Schematic review';nav.prepend(link);
 window.schematicView={
  sheet:()=>selected,
  selectComponents,
  selectedComponents:()=>[...componentRefs],
  refresh:()=>{if(box)update();},
  navigate(location){
   if(location.sheet!==selected){select.value=String(location.sheet);showSheet();}
   readAt({x:location.x,y:location.y});
  },
  markLocations(locations){
   canvas.querySelector('[data-issue-markers]')?.remove();const group=document.createElementNS(ns,'g');group.dataset.issueMarkers='true';
   for(const p of locations.filter(p=>p.sheet===selected)){
    const circle=document.createElementNS(ns,'circle');
    for(const [key,value] of Object.entries({cx:p.x,cy:p.y,r:2,fill:'none',stroke:'#ffb52e','stroke-width':2,'vector-effect':'non-scaling-stroke'}))circle.setAttribute(key,value);
    const title=document.createElementNS(ns,'title');title.textContent=p.reference||'Component anchor';circle.append(title);group.append(circle);
   }canvas.append(group);
  }
 };
 showSheet();list();
})();

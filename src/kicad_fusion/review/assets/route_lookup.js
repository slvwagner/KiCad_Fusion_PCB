/* Adopted from the sibling review implementation (same page platform, same DOM
   id contract); source and deltas are recorded in vendor/PROVENANCE.md. */
/* Extra source-bound lookup; the reviewed findings and assignment IDs stay intact. */
function routeComponentContext(f){return (f.kind==='routing_detour'&&typeof ROUTE_COMPONENT_CONTEXT!=='undefined')?ROUTE_COMPONENT_CONTEXT.by_finding[f.id]:null;}
function detourReferences(f){const c=routeComponentContext(f);return c?[...new Set(c.net_contacts.map(p=>p.reference))]:f.references;}
function detourSearchText(f){const c=routeComponentContext(f);return c?c.net_contacts.map(p=>p.label+' '+p.reference).join(' '):'';}
function appendDetourSummary(parent,f){
 const c=routeComponentContext(f);if(!c)return;
 const line=document.createElement('small');line.className='detour-components';
 const refs=detourReferences(f);line.textContent='Net components: '+(refs.length?refs.slice(0,6).join(' · ')+(refs.length>6?' · +'+(refs.length-6)+' more':''):'no component pads');
 line.title=c.net_contacts.map(p=>p.label).join(', ');parent.append(line);
}
function appendDetourComponents(parent,f){
 const c=routeComponentContext(f);if(!c)return;
 const section=document.createElement('section');section.className='detour-component-detail';
 const heading=document.createElement('strong');heading.textContent='Connected components · '+c.net;section.append(heading);
 const note=document.createElement('p');note.className='finding-help';note.textContent='Net membership from the design. Click a reference to locate its component; pad numbers help you find the same connection in Fusion.';section.append(note);
 const group=document.createElement('div');group.className='detour-component-links';
 for(const ref of detourReferences(f)){
  const pads=c.net_contacts.filter(p=>p.reference===ref),button=document.createElement('button');button.type='button';button.dataset.routeReference=ref;
  button.textContent=ref+' · '+pads.map(p=>p.pad).join(', ');button.title='Locate '+ref+' ('+pads[0].component_side+') · '+pads.map(p=>p.label).join(', ');
  button.onclick=()=>{choose(ref);document.querySelector('.stage').scrollIntoView({block:'center',behavior:'smooth'});};group.append(button);
 }
 section.append(group);
 const touch=document.createElement('p');touch.className='detour-section-contacts';touch.textContent='Pads touching highlighted section: '+(c.section_contacts.join(', ')||'none; this section does not touch a component pad')+'.';section.append(touch);
 const ends=document.createElement('p');ends.className='detour-endpoints';ends.textContent=c.endpoints.map(e=>(e.end==='start'?'Start':'End')+': '+(e.pads.length?e.pads.join(', '):'no pad at this endpoint')+' (layer '+e.layer+', '+e.position_mm.map(n=>Number(n).toFixed(3)).join(', ')+' mm)').join(' · ');section.append(ends);
 if(c.net_contacts.some(p=>!c.section_contacts.includes(p.label))){const scope=document.createElement('p');scope.className='finding-help';scope.textContent='Other pads belong to the same net but lie beyond this highlighted section. This list does not verify their physical connection through the rest of the routing or pours.';section.append(scope);}
 parent.append(section);
}

// Reuse the same physical-body polygons as drawing and hover. Net membership
// never comes from a nearby body or from the endpoint marker's position.
const detourBodyCache=new Map();
const detourColors=['#67e5d1','#ffd17b','#9baaff'];
function detourBodyShapes(){
 if(!detourBodyCache.size)for(const face of ['top','bottom']){
  const doc=new DOMParser().parseFromString(DATA.faces[face],'image/svg+xml');
  for(const node of doc.querySelectorAll('.hits [data-ref]'))detourBodyCache.set(node.getAttribute('data-ref'),node.innerHTML);
 }
 return detourBodyCache;
}
function appendDetourHighlights(parent,f){
 const context=routeComponentContext(f);if(!context||!visible.get('bodies'))return;
 const shapes=detourBodyShapes();
 for(const [index,ref] of detourReferences(f).entries()){
  const pads=context.net_contacts.filter(p=>p.reference===ref),face=pads[0].component_side;
  const opposite=face!==side;if(opposite&&(!$('xray').checked||Number($('opacity').value)<=0))continue;
  const svg=shapes.get(ref);if(!svg)continue;
  const g=document.createElementNS(svgNS,'g');g.classList.add('routing-component-highlight');
  g.dataset.findingBody=ref;g.dataset.routeComponent=ref;g.dataset.componentSide=face;
  g.dataset.routeContact=pads.some(p=>context.section_contacts.includes(p.label))?'section':'net-only';
  g.dataset.opposite=String(opposite);g.style.setProperty('--route-component-color',detourColors[index%detourColors.length]);
  g.innerHTML=svg;parent.append(g);
 }
}

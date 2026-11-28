/* Adopted from the sibling review implementation; the working review page
   is the same platform (same DOM id contract, same DATA/FINDING_REVIEW blobs).
   Source and deltas are recorded in vendor/PROVENANCE.md. */
'use strict';
const $ = id => document.getElementById(id);
const svgNS = 'http://www.w3.org/2000/svg';
const board = $('board'), projection = $('projection'), tooltip = $('tooltip');
let side = 'top', view = [...DATA.fit_view], drag = null, selected = null, hovered = null;
$('overview').setAttribute('viewBox',DATA.fit_view.join(' '));
// A circle on the outline layer is a hole in the board that no drill file lists:
// it gets its own entry beside the drilled holes, only when the board has one.
const hasCutouts = (DATA.cutouts || []).length > 0;
const visible = new Map([['outline', true], ['mask', true], ['mask-openings', false], ['bodies', true], ['silk', true], ['holes', true], ...(hasCutouts ? [['cutouts', true]] : []), ['references', false], ...((DATA.keepouts||[]).length ? [['keepouts', false]] : []), ...DATA.routes.map(r => [r.id, false])]);
const names = {keepouts:'Keepout areas',outline:'Board outline',mask: 'Copper pads / vias', 'mask-openings': 'Solder-mask edges', bodies: 'Component bodies', silk: 'Silkscreen', holes: 'Drilled holes', cutouts: 'Outline cut-outs (not drills)', references: 'Reference labels', ...Object.fromEntries(DATA.routes.map(r => [r.id, r.label + ' traces']))};
// What the two hole entries mean, as a tooltip on the entry itself: the legend below the list can be out of sight.
const layerHints = {keepouts:'Dashed rule-area boundaries: restrictions on tracks, vias, pads, copper pours or footprints; not copper',holes: 'Drilled holes: pad drills, slots and vias, as a drill file lists them', cutouts: 'Cut-out in the outline, not a drill: it is in no drill file'};
const selectedPours = new Set();
// the board data orders pours by poured area (its planes first); no net names are assumed here
const pourOrder = Array.isArray(DATA.pour_order) ? DATA.pour_order : [];
// one entry per pour, not per net: a net poured on two layers is two pours (owner, 2026-11-28)
const pourLayerRank = l=>{const i=DATA.routes.findIndex(r=>r.layer===l);return i<0?DATA.routes.length:i;};
const pourEntries = [...DATA.pours].sort((a,b)=>{
    const rank=n=>pourOrder.includes(n)?pourOrder.indexOf(n):pourOrder.length;
    return rank(a.net)-rank(b.net)||a.net.localeCompare(b.net)||pourLayerRank(a.layer)-pourLayerRank(b.layer);
});
for (const pour of pourEntries) {
    const label=document.createElement('label'),box=document.createElement('input'),swatch=document.createElement('span');
    box.type='checkbox';box.dataset.pourId=pour.id;box.style.accentColor=pour.color;
    swatch.className='swatch';swatch.style.backgroundColor=pour.color;
    label.title=pour.net+' on '+(pour.label||pour.layer);
    box.onchange=()=>{if(box.checked)selectedPours.add(pour.id);else selectedPours.delete(pour.id);updateLayers();};
    label.append(box,' ',swatch,pour.net+' · '+(pour.label||pour.layer));$('pour-nets').append(label);
}
for(const layer of DATA.routes){const option=document.createElement('option');option.value=layer.layer;option.textContent=layer.label;$('pour-layer').append(option);}
function selectAllPours(enabled){selectedPours.clear();if(enabled)pourEntries.forEach(p=>selectedPours.add(p.id));document.querySelectorAll('[data-pour-id]').forEach(b=>{if(b.tagName==='INPUT')b.checked=enabled;});updateLayers();}
$('pours-all').onclick=()=>selectAllPours(true);$('pours-none').onclick=()=>selectAllPours(false);
$('pour-layer').onchange=updateLayers;$('pour-opacity').oninput=updateLayers;
for (const [id, enabled] of visible) {
    const label = document.createElement('label'), box = document.createElement('input');
    box.type = 'checkbox'; box.checked = enabled; box.dataset.layer = id;
    box.onchange = () => {visible.set(id, box.checked); updateLayers();};
    label.append(box, ' ' + names[id]); if (layerHints[id]) label.title = layerHints[id]; $('layers').append(label);
}
function info(c) {
    return `${c.reference} · ${c.side}\nType: ${c.type || 'Not specified'}\nValue: ${c.value || 'Not specified'}\nPackage: ${c.package}\nMPN: ${c.mpn || 'Not specified'}\nPopulation: ${c.population || 'Not specified'}` +
        (c.kind ? `\nOrientation: ${c.kind}, pad ${c.pad} · ${c.net || 'NC'}` : '') +
        (c.selection_source==='pad_bounds'?'\nBody outline unavailable; selection uses the pad extent.':'') +
        (c.selection_source==='graphic_bounds'?'\nNo pad and no body outline; selection follows what the footprint draws on the board (copper, mask opening or cut-out).':'');
}
function updateView() {
    board.setAttribute('viewBox', view.join(' '));
    for (const [name, value] of ['x','y','width','height'].map((name, i) => [name, view[i]])) $('viewport').setAttribute(name, value);
}
function updateLayers() {
    if(hovered&&!$('xray').checked&&DATA.components.find(c=>c.reference===hovered)?.side!==side)clearComponentHover();
    projection.querySelectorAll('[data-layer]').forEach(g => {g.style.display = visible.get(g.dataset.layer) ? '' : 'none';});
    projection.querySelectorAll('[data-face]').forEach(g => {
        g.style.display = g.dataset.face === side || $('xray').checked ? '' : 'none';
        g.style.opacity = g.dataset.face === side ? '1' : String(Number($('opacity').value)/100);
        // Both faces need translucent bodies in X-ray: an opaque opposite
        // body otherwise erases its own pads before face opacity is applied.
        g.querySelector('[data-layer="bodies"]').style.opacity = $('xray').checked ? '.45' : '1';
    });
    projection.querySelectorAll('[data-keepout-id]').forEach(g=>{
        const area=(DATA.keepouts||[]).find(k=>k.id===g.dataset.keepoutId);
        g.style.display=area && (area.layers.includes(side==='top'?'F.Cu':'B.Cu') || $('xray').checked) ? '' : 'none';
    });
    const activePours=DATA.pours.filter(p=>selectedPours.has(p.id)&&($('pour-layer').value==='all'||p.layer===$('pour-layer').value));
    projection.querySelectorAll('[data-pour-id]').forEach(g=>{
        g.style.display=activePours.some(p=>p.id===g.dataset.pourId)?'':'none';
        g.style.opacity=String(Number($('pour-opacity').value)/100);
    });
    $('pour-status').textContent=selectedPours.size===0?'No pours selected. Choose a rail or GND above.':
        activePours.length===0?'No saved pours for the selected nets on this layer.':
        activePours.length+' net/layer groups · '+activePours.reduce((n,p)=>n+p.shapes,0)+' saved islands · '+
        activePours.map(p=>p.net+' / '+p.label).join(' · ');
    // Clone only visible visual primitives: never duplicate hit targets or element IDs.
    const clone = projection.cloneNode(true);
    clone.removeAttribute('id'); clone.querySelectorAll('[id]').forEach(n => n.removeAttribute('id'));
    clone.querySelectorAll('.hits').forEach(n => n.remove()); $('miniature').replaceChildren(clone);
}
function show(s, keepView = false) {
    clearComponentHover();
    if (s !== side && keepView) view[0] = DATA.width - view[0] - view[2];
    side = s;
    const opposite = side === 'top' ? 'bottom' : 'top';
    // Board data is in KiCad's own frame (origin-shifted mm, y pointing down), so
    // the top face is drawn as-is, exactly as the PCB editor shows it; the
    // bottom face mirrors x only (seen from below).
    projection.setAttribute('transform', side === 'top' ? 'translate(0 0)' : `translate(${DATA.width} 0) scale(-1 1)`);
    const stack=side==='top'?[...DATA.routes].reverse():DATA.routes;
    const copper=stack.map(r=>DATA.pours.filter(p=>p.layer===r.layer).map(p=>`<g data-pour-id="${p.id}" pointer-events="none">${p.svg}</g>`).join('')+`<g data-layer="${r.id}">${r.svg}</g>`).join('');
    projection.innerHTML = '<g class="board-surface" pointer-events="none">'+DATA.substrate+'</g>'+DATA.faces[opposite] + copper + DATA.faces[side] + '<g data-layer="outline" pointer-events="none">'+DATA.outline+'</g><g data-layer="keepouts" pointer-events="none">'+(DATA.keepouts||[]).map(k=>`<g data-keepout-id="${k.id}">${k.svg}</g>`).join('')+'</g><g id="component-hover" fill="none" stroke="#ffb52e" stroke-width=".12" pointer-events="none"/><g id="selection" fill="none" stroke="#ffb52e" stroke-width=".12" pointer-events="none"/>';
    $('top').setAttribute('aria-pressed', String(side === 'top')); $('bottom').setAttribute('aria-pressed', String(side === 'bottom'));
    // Reference overlays read normally from the currently selected assembly side.
    projection.querySelectorAll('.reference').forEach(t => t.setAttribute('transform', `translate(${t.dataset.x} ${t.dataset.y}) scale(${side === 'bottom' ? -1 : 1} 1)`));
    // Silk text sits at its native position and angle (KiCad angles read
    // counter-clockwise on a y-down board, hence rotate(-r)); on the bottom
    // view it is counter-mirrored so it reads like the references do.
    projection.querySelectorAll('.silktext').forEach(t => t.setAttribute('transform', `translate(${t.dataset.x} ${t.dataset.y}) rotate(${-Number(t.dataset.r || 0)}) scale(${side === 'bottom' ? -1 : 1} 1)`));
    updateLayers(); highlight(); updateView();
}
function drawComponentOutline(group,c) {
    const shape=document.createElementNS(svgNS,'g');shape.dataset.componentReference=c.reference;
    const b=c.selection_bounds||c.bounds;
    shape.innerHTML=c.selection_svg||`<rect x="${b[0]}" y="${b[1]}" width="${b[2]-b[0]}" height="${b[3]-b[1]}"/>`;
    group.append(shape);
}
function clearComponentHover() { hovered=null;$('component-hover')?.replaceChildren();tooltip.hidden=true; }
function highlight() {
    const g = $('selection'); if (!g) return; g.replaceChildren();
    if (!selected) return;
    const c = DATA.components.find(c => c.reference === selected);
    if (!c || (c.side !== side && !$('xray').checked && !c.markers.some(m=>m.side===side))) return;
    drawComponentOutline(g,c);
    for (const m of c.markers.filter(m => m.side === side)) {
        const circle = document.createElementNS(svgNS,'circle');
        [['cx',m.center_mm[0]],['cy',m.center_mm[1]],['r',m.size_mm/2+.25]].forEach(([k,v])=>circle.setAttribute(k,v)); g.append(circle);
    }
}
function choose(ref) {
    const c = DATA.components.find(c => c.reference === ref); selected = ref;
    show(c.side); const b = c.selection_bounds||c.bounds, size = Math.max(b[2]-b[0], b[3]-b[1], 4)+5;
    let x = (b[0]+b[2])/2; if(side==='bottom') x=DATA.width-x;
    view = [x-size/2, (b[1]+b[3])/2-size/2,size,size]; updateView(); $('info').textContent=info(c);
}
function fit() {view = [...DATA.fit_view]; updateView();}
function point(event, element=board) {const p=element.createSVGPoint();p.x=event.clientX;p.y=event.clientY;return p.matrixTransform(element.getScreenCTM().inverse());}
function zoom(factor, p={x:view[0]+view[2]/2,y:view[1]+view[3]/2}) {
    const width=Math.max(2,Math.min(DATA.width*3,view[2]*factor)), ratio=width/view[2];
    view=[p.x+(view[0]-p.x)*ratio,p.y+(view[1]-p.y)*ratio,width,view[3]*ratio];updateView();
}
board.addEventListener('wheel', e => {e.preventDefault(); zoom(Math.exp(Math.max(-200,Math.min(200,e.deltaY))*.004),point(e));clearComponentHover();}, {passive:false});
board.addEventListener('pointerdown', e => {if(e.button!==0)return;drag={id:e.pointerId,p:point(e),view:[...view],start:[e.clientX,e.clientY],moved:false};board.setPointerCapture(e.pointerId);board.classList.add('dragging');clearComponentHover();});
board.addEventListener('pointermove', e => {
    if(drag && drag.id===e.pointerId){const p=point(e);if(Math.hypot(e.clientX-drag.start[0],e.clientY-drag.start[1])>3)drag.moved=true;view[0]+=drag.p.x-p.x;view[1]+=drag.p.y-p.y;updateView();return;}
    const hit=e.target.closest('[data-ref]');if(!hit){clearComponentHover();return;}
    const c=DATA.components.find(c=>c.reference===hit.dataset.ref);if(!c)return;
    if(hovered!==c.reference){hovered=c.reference;const hover=$('component-hover');hover.replaceChildren();drawComponentOutline(hover,c);}
    tooltip.textContent=info(c);tooltip.hidden=false;$('info').textContent=info(c);
    tooltip.style.left=Math.max(5,Math.min(e.clientX+16,innerWidth-tooltip.offsetWidth-8))+'px';tooltip.style.top=Math.max(5,Math.min(e.clientY+16,innerHeight-tooltip.offsetHeight-8))+'px';
});
board.addEventListener('pointerup', e=>{if(!drag)return;const moved=drag.moved;drag=null;board.releasePointerCapture(e.pointerId);board.classList.remove('dragging');if(!moved){const hit=document.elementFromPoint(e.clientX,e.clientY)?.closest('[data-ref]');if(hit){selected=hit.dataset.ref;$('info').textContent=info(DATA.components.find(c=>c.reference===selected));highlight();window.dispatchEvent(new CustomEvent('review-component-picked',{detail:{reference:selected,toggle:e.ctrlKey||e.metaKey,source:'pcb'}}));}}});
board.addEventListener('pointercancel',()=>{drag=null;board.classList.remove('dragging');});
board.addEventListener('pointerleave',clearComponentHover);board.addEventListener('dblclick',fit);
board.addEventListener('keydown',e=>{if(e.key==='Home'){fit();e.preventDefault();}else if(['+','=','-'].includes(e.key)){zoom(e.key==='-'?1.3:1/1.3);e.preventDefault();}else if(e.key.startsWith('Arrow')){const d=view[2]*.1;if(e.key==='ArrowLeft')view[0]-=d;if(e.key==='ArrowRight')view[0]+=d;if(e.key==='ArrowUp')view[1]-=d;if(e.key==='ArrowDown')view[1]+=d;updateView();e.preventDefault();}});
$('overview').onclick=e=>{const p=point(e,$('overview'));view[0]=p.x-view[2]/2;view[1]=p.y-view[3]/2;updateView();};
$('top').onclick=()=>show('top',true);$('bottom').onclick=()=>show('bottom',true);$('reset').onclick=fit;
$('xray').onchange=()=>{updateLayers();highlight();};$('opacity').oninput=updateLayers;
$('zoom-in').onclick=()=>zoom(1/1.5);$('zoom-out').onclick=()=>zoom(1.5);
for(const c of DATA.components){const row=document.createElement('tr');row.dataset.ref=c.reference;row.dataset.search=[c.reference,c.type,c.value,c.package,c.side,c.kind,c.mpn].join(' ').toLowerCase();
    const cell=document.createElement('td'),button=document.createElement('button');button.textContent=c.reference;button.onclick=()=>choose(c.reference);cell.append(button);row.append(cell);
    for(const value of [c.side,c.value||c.type]){const td=document.createElement('td');td.textContent=value;row.append(td);}$('components').append(row);}
function filter(){const q=$('search').value.toLowerCase();let count=0;document.querySelectorAll('#components tr').forEach(r=>{r.hidden=!r.dataset.search.includes(q);if(!r.hidden)count++;});$('count').textContent=`${count} of ${DATA.components.length} PCB references. Orange outlines are review aids and are not printed.`;}
$('search').oninput=filter;filter();show('top');

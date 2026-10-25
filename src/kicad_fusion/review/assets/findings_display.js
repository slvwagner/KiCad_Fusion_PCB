/* Board-linked findings; extends the board viewer without changing CAD.
   Contract port of the sibling findings module (vendor/PROVENANCE.md): identical
   DOM id contract and FINDING_REVIEW blob shape; the only edits are the summary
   fallback for reports without a counts block. */
'use strict';
const findingRows = FINDING_REVIEW.findings;
// Stable within this source report: filters never renumber a finding.
const numberedFindings=[...findingRows.filter(f=>f.status!=='resolved'),...findingRows.filter(f=>f.status==='resolved')];
const findingNumbers=new Map(numberedFindings.map((f,i)=>[f.id,i+1]));
let pendingIgnore=null;
let findingKeyboardRange=null;
let initialFindingSelection=true;
let chosenFinding = null,selectionAnchor=null;const selectedFindings=new Set();
let assignmentReady=false,assignmentBusy=false,assignmentToken=null,dispositionReady=false;const assignedTasks=new Map();
const findingById = new Map(findingRows.map(f => [f.id, f]));
const findingLabels = {silk_body_outline:'Orientation body silkscreen',generic_net_name:'Generic net name',body_overlap:'Body overlap',envelope_overlap:'Uncertain outline',body_land_overlap:'Body / solder land',body_proximity:'Tight gap',body_model_review:'Model / outline review',missing_outline:'Missing outline',crowding:'Crowding suggestion',routing_detour:'Routing detour',wire_stub:'Loose track end',missed_pad:'Possible missed pad',pad_anchor:'Pad-centre contact',junction_contact:'Implicit junction',native_stub:'KiCad dangling track',native_open:'KiCad open',native_thermal:'KiCad starved thermal'};
const onFindingFace=(f,face)=>f.net_name?f.net_name.board_location:f.kind==='routing_detour'||!!f.connection||!f.side||f.side===face;
const connectionMeasure=f=>f.connection.native?'Source-matched KiCad10 evidence':f.connection.offset_mm!==undefined?(f.connection.offset_mm*1000).toFixed(3)+' µm centre offset':fmt(f.connection.segment_length_mm||0)+' mm loose segment';
const circuitConstrained=f=>Boolean(f.kind==='crowding'&&f.circuit_context?.move_requires_circuit_review);
const findingType=f=>circuitConstrained(f)?'Circuit placement review':findingLabels[f.kind]||f.kind;
const findingFace=f=>f.net_name?(f.net_name.board_location?'PCB + schematic':'Schematic only'):f.connection?'Layer '+(f.connection.layers||[f.connection.layer]).join(' / '):f.kind==='routing_detour'?'Layers '+f.routing.layers.join(' / '):!f.side?'Both faces':(f.side==='top'?'Top':'Bottom');
const fmt = n => Number(n).toFixed(3);
const counts = FINDING_REVIEW.counts || {};
$('finding-summary').textContent = Object.keys(counts).length
    ? `${counts.body_overlaps||0} body overlaps · ${counts.uncertain_overlaps||0} uncertain overlaps · ${counts.body_land_overlaps||0} additional body/land findings · ${counts.proximity||0} tight gaps · ${counts.model_reviews||0} model/outline reviews · ${counts.resolved||0} corrected · ${counts.crowding||0} crowding reviews (${counts.circuit_crowding||0} circuit constrained) · ${counts.routing_detours||0} routing detours · ${counts.connection_findings||0} source connection reviews · ${counts.native_connection_findings||0} KiCad connection findings · ${counts.generic_net_names||0} generic net names · ${counts.silk_body_outlines||0} body-silkscreen findings`
    : `${findingRows.length} findings in this report · ${findingRows.filter(f=>f.status==='resolved').length} corrected`;
$('finding-source').textContent = (FINDING_REVIEW.total_parts!==undefined)
    ? `Nominal outlines: ${FINDING_REVIEW.covered_parts}/${FINDING_REVIEW.total_parts}. No 3D/tolerance approval. Source ${FINDING_REVIEW.board_sha256.slice(0,12)}.`
    : `Source ${FINDING_REVIEW.board_sha256.slice(0,12)}. Findings are review aids, not DRC verdicts.`;
const isIgnored=id=>assignedTasks.get(id)?.disposition==='ignored';
function matchingFindings() {
    const query=$('finding-search').value.trim().toLowerCase(), kind=$('finding-filter').value, face=$('finding-side').value,owner=$('finding-owner').value;
    return findingRows.filter(f => ($('finding-state').value==='all'||isIgnored(f.id)===($('finding-state').value==='ignored')) && (owner==='all'||(assignedTasks.get(f.id)?.owner||'unassigned')===owner) && (face==='all'||onFindingFace(f,face)) && [f.title,f.description,f.kind,f.side].join(' ').toLowerCase().includes(query) &&
        (kind==='resolved'?f.status==='resolved':f.status!=='resolved'&&(kind==='all'||kind==='overlaps'&&['body_overlap','envelope_overlap'].includes(f.kind)||kind===f.kind||kind==='circuit_crowding'&&circuitConstrained(f)||kind==='body_land_overlap'&&f.land_intersections?.length)));
}
function renderFindingList() {
    const list=$('finding-list'),active=document.activeElement,hadFocus=list.contains(active),focusedId=active?.closest('.finding-row')?.dataset.findingId;
    const rows=matchingFindings(),visibleIds=new Set(rows.map(f=>f.id));
    // Select the initial overview once. Queue polling must never undo a user selection.
    if(initialFindingSelection){rows.forEach(f=>selectedFindings.add(f.id));initialFindingSelection=false;}
    for(const id of selectedFindings)if(!visibleIds.has(id))selectedFindings.delete(id);
    if(chosenFinding&&!selectedFindings.has(chosenFinding)){chosenFinding=[...selectedFindings].at(-1)||null;if(chosenFinding)showFindingDetails(findingById.get(chosenFinding));else{$('finding-detail').textContent='Select a finding to see measurements.';$('finding-zoom').disabled=true;$('finding-previous').checked=false;$('previous-label').hidden=true;}}
    const scroll=$('finding-list').scrollTop;$('finding-list').replaceChildren();
    const history=$('finding-filter').value==='resolved';
    const total=findingRows.filter(f=>(f.status==='resolved')===history).length,hidden=total-rows.length;
    $('finding-count').textContent=`${rows.length} of ${total} ${history?'corrected':'current'} findings${hidden?' · '+hidden+' hidden by filters':''}`;
    const ignored=findingRows.filter(f=>f.status!=='resolved'&&isIgnored(f.id)).length;
    if(ignored)$('finding-count').textContent+=' · '+ignored+' ignored';
    $('finding-reset-filters').disabled=$('finding-filter').value==='all'&&$('finding-side').value==='all'&&$('finding-owner').value==='all'&&$('finding-state').value==='active'&&!$('finding-search').value;

    for(const [rowIndex,f] of rows.entries()){
        const button=document.createElement('button');button.type='button';button.className='finding-row '+f.severity;button.dataset.findingId=f.id;button.setAttribute('role','option');button.setAttribute('aria-selected',String(selectedFindings.has(f.id)));button.setAttribute('aria-pressed',String(selectedFindings.has(f.id)));
        const title=document.createElement('strong');title.textContent=findingNumbers.get(f.id)+' · '+f.title;
        const meta=document.createElement('span');meta.textContent=`${isIgnored(f.id)?'Ignored · ':''}${findingFace(f)} · ${f.status==='resolved'?'Corrected':findingType(f)}`;
        const measure=document.createElement('small');measure.textContent=f.model_assignment_missing?'No 3D model linked':f.silkscreen?`${(100*(f.silkscreen.visible_fraction||0)).toFixed(0)}% body contour visible`:f.net_name?`${f.net_name.contacts.length} PCB pads · ${f.net_name.sheets.map(s=>'sheet '+s.number).join(', ')||'no schematic location'}`:f.connection?connectionMeasure(f):f.kind==='routing_detour'?`${fmt(f.routing.length_mm)} mm · ${f.routing.detour_ratio===null?'loop':f.routing.detour_ratio.toFixed(2)+'× reference'} · ${f.routing.via_count} vias`:f.kind==='crowding'?`${circuitConstrained(f)?'Circuit review · geometric score':'Score'} ${Number(f.score).toFixed(1)} / 100 · optional`:f.overlap_mm2>0?`${fmt(f.overlap_mm2)} mm² overlap`:f.gap_mm!=null?`${fmt(f.gap_mm)} mm ${f.gap_basis==='manufacturer_maximum_body'?'calculated body gap':'outline gap'}`:f.bounds?'Location only; no measurement':'Outline needs verification';
        const assignment=document.createElement('small');assignment.className='assignment-badge';assignment.textContent=assignmentReady?ownerLabel(assignedTasks.get(f.id)?.owner||'unassigned'):'Assignment unavailable';button.append(title,meta,measure,assignment);button.addEventListener('click',e=>handleFindingSelection(f.id,e));
        button.addEventListener('dblclick',e=>{e.preventDefault();selectFinding(f.id,true,true);});
        button.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();selectFinding(f.id,true,true);}});
        if(isIgnored(f.id)){const note=document.createElement('small');note.className='ignore-note';note.textContent='Review message: '+(assignedTasks.get(f.id)?.ignore_message||'Not recorded in the older review');button.append(note);}
        $('finding-list').append(button);
    }
    if(!rows.length){const p=document.createElement('p');p.className='finding-empty';p.textContent='No findings match this filter.';$('finding-list').append(p);}
    if(hadFocus){const replacement=[...list.querySelectorAll('.finding-row')].find(row=>row.dataset.findingId===focusedId);(replacement||list).focus({preventScroll:true});}
    $('finding-list').scrollTop=scroll;if(chosenFinding)showFindingDetails(findingById.get(chosenFinding));paintSelection();updateLayers();
}
function showFindingDetails(f) {
    const detail=$('finding-detail');detail.replaceChildren();
    const title=document.createElement('strong');title.textContent=f.title+' · '+(f.status==='resolved'?'Corrected':findingType(f));
    const text=document.createElement('p');text.textContent=f.description;
    const numbers=document.createElement('p');numbers.textContent=f.model_assignment_missing?'The current CAD has no assigned 3D model. The highlighted 2D body is still used for clearance checks.':f.silkscreen?'Printed outline coverage needs review; see the highlighted body and silkscreen layer.':f.net_name?`${f.net_name.contacts.length} PCB pads. ${f.net_name.board_location?'Highlighted copper and pads belong to this net.':'No PCB geometry exists for this schematic net.'}`:f.connection?connectionMeasure(f)+'; automatic deletion is disabled.':f.kind==='routing_detour'?`Current explicit path ${fmt(f.routing.length_mm)} mm; obstacle-free 45° reference ${fmt(f.routing.reference_length_mm)} mm; excess ${fmt(f.routing.excess_mm)} mm. ${f.routing.via_count} vias, ${f.routing.corners} corners. ${f.routing.policy==='ordinary_digital'?'Digital control path':'Specialist constraints required'}. Reference ignores obstacles; it is not a verified shortening.`:f.kind==='crowding'?`Opportunity score ${Number(f.score).toFixed(1)} / 100. Current land/mask gap ${fmt(f.metrics.current_min_gap_mm)} mm; sampled gap up to ${fmt(f.metrics.sampled_gap_mm)} mm. Nearby unoccupied component area ${(100*f.metrics.nearby_free_fraction).toFixed(0)}%; ${f.metrics.feasible_samples}/${f.metrics.samples_tested} space samples fit. Optional review, not a required move.`:f.overlap_mm2>0?`Overlap area: ${fmt(f.overlap_mm2)} mm².`:f.gap_mm!=null?`${f.gap_basis==='manufacturer_maximum_body'?'Calculated body clearance':'Source-outline clearance'}: ${fmt(f.gap_mm)} mm.`:f.bounds?'Location marked; no gap or overlap measurement is implied.':'Body geometry unavailable.';
    if(circuitConstrained(f))numbers.textContent=`Geometric score ${Number(f.score).toFixed(1)} / 100; body/land-mask envelope gap ${fmt(f.metrics.current_min_gap_mm)} mm. The independent move sample is withheld because the circuit association must be reviewed. No clearance or assembly requirement is waived.`;
    const legend=document.createElement('p');legend.className='finding-legend';
    f.references.forEach((ref,i)=>{const chip=document.createElement('span');chip.textContent=ref+(i<f.references.length-1?' · ':'');chip.style.color=['#67e5d1','#ffd17b','#9baaff'][i%3];legend.append(chip);});legend.append(' — body outlines. Magenta: overlapping area. Review overlays are not printed.');
    if(f.gap_basis==='manufacturer_maximum_body')legend.textContent='Coloured bodies: reviewed manufacturer maximum IC/diode dimensions and the source outline of the other component. CAD positions and copper are unchanged. Capacitor MPN/tolerance and actual Fusion model attachment remain unverified.';
    if(f.kind==='routing_detour')legend.textContent='Coloured lines: current copper by native layer. Green/white dots: inspected path ends. No replacement route is implied. Native connectivity, pours and DRC must validate a repair.';
    if(f.net_name)legend.textContent='Amber: the actual net copper and pads, when present. Review the schematic function before choosing a name; no automatic renaming.';
    if(f.connection)legend.textContent='Red: inspected copper/endpoints. Gold: diagnostic connection between points, not a route to apply. Blue: candidate pad. A nearby pad does not prove intended attachment.';
    detail.append(title,text,numbers,legend);
    if(f.circuit_context){
        const evidence=document.createElement('details');evidence.open=true;evidence.className='circuit-placement-context';
        const heading=document.createElement('summary');heading.textContent='Schematic placement relationships';const list=document.createElement('ul');
        for(const link of f.circuit_context.relationships){
            const item=document.createElement('li');
            const points=link.evidence.map(e=>e.pin?`${link.owner}.${e.pin}, ${e.net} / ${e.return_net}; sheet ${e.sheet} (${e.sheet_name})`:`${e.nets.join(' / ')}; sheets ${e.sheets.join(', ')}`);
            item.textContent=`${link.component} (${link.value}): ${points.join('; ')}. ${link.owner?'Local schematic connection.':'Owner unresolved; shared-rail candidates: '+(link.owner_candidates.join(', ')||'none')+'.'}`;
            list.append(item);
        }
        evidence.append(heading,list);detail.append(evidence);
    }

    if(isIgnored(f.id)){const note=document.createElement('p');note.className='ignore-note';note.textContent='Ignore message: '+(assignedTasks.get(f.id)?.ignore_message||'Not recorded in the older review');detail.append(note);}
    if(f.land_intersections?.length){const land=document.createElement('p');land.className='land-clearance-details';land.textContent='Body / solder-land review: '+f.land_intersections.map(c=>`${c.body_reference} body / ${c.land_reference}.${c.pad}: ${fmt(c.area_mm2)} mm²`).join('; ')+'. Blue: affected pad; magenta: projected intersection. Lead/height clearance is unverified.';detail.append(land);}
if(f.kind==='crowding'){const scope=document.createElement('p');scope.textContent=circuitConstrained(f)?'No independent movement sample is shown. Keep the circuit relationships under review; physical overlaps, pad/mask clearance and native DRC remain separate checks.':'Blue: sampled component space, not a routed placement. Check bypass loops, signal integrity, existing copper/vias and thermal needs before spreading this group.';detail.append(scope);}$('finding-zoom').disabled=!f.bounds;$('previous-label').hidden=!f.previous;
}
function paintSelection(){
    document.querySelectorAll('.finding-row').forEach(r=>{const yes=selectedFindings.has(r.dataset.findingId);r.setAttribute('aria-selected',String(yes));r.setAttribute('aria-pressed',String(yes));});
    $('selection-count').textContent=selectedFindings.size+' selected';updateAssignmentPanel();
    $('copy-selected-findings').disabled=selectedFindings.size===0;
    $('copy-selected-findings').textContent=selectedFindings.size?`Copy selected (${selectedFindings.size})`:'Copy selected';
    const visibleCount=matchingFindings().length;$('copy-visible-findings').disabled=visibleCount===0;
    $('finding-select-all').disabled=visibleCount===0;
    $('copy-visible-findings').textContent=`Copy visible (${visibleCount})`;
    $('finding-copy-status').textContent='';
}
function handleFindingSelection(id,event,pan=true){
    findingKeyboardRange=null;
    const ids=matchingFindings().map(f=>f.id),toggle=event.ctrlKey||event.metaKey;
    if(event.shiftKey && selectionAnchor && ids.includes(selectionAnchor)){
        const a=ids.indexOf(selectionAnchor),b=ids.indexOf(id);if(!toggle)selectedFindings.clear();
        ids.slice(Math.min(a,b),Math.max(a,b)+1).forEach(x=>selectedFindings.add(x));
    }else if(toggle){if(selectedFindings.has(id))selectedFindings.delete(id);else selectedFindings.add(id);selectionAnchor=id;}
    else{selectedFindings.clear();selectedFindings.add(id);selectionAnchor=id;}
    const primary=selectedFindings.has(id)?id:[...selectedFindings].at(-1);
    if(primary){
        selectFinding(primary,false,true);
        if(pan&&!toggle&&!event.shiftKey)focusFinding(findingById.get(primary),false);
    }else clearFindingSelection();
}
function clearFindingSelection(){
    findingKeyboardRange=null;
    selectedFindings.clear();chosenFinding=null;selectionAnchor=null;$('finding-previous').checked=false;$('previous-label').hidden=true;$('finding-history-badge').hidden=true;$('finding-zoom').disabled=true;$('finding-detail').textContent='Select a finding to see measurements.';paintSelection();updateLayers();
}
function selectFinding(id, focus, preserve=false) {
    const f=findingById.get(id);if(!f)return;
    if(!preserve||!selectedFindings.has(id)){selectedFindings.clear();selectedFindings.add(id);selectionAnchor=id;}
    chosenFinding=id;selected=null;$('finding-previous').checked=false;
    showFindingDetails(f);paintSelection();
    // Modifier selection/assignment stays put. Plain clicks centre separately;
    // explicit double-click/Enter/Zoom actions also fit the finding bounds.
    if(focus)focusFinding(f);
    else{highlight();updateLayers();}
}
function focusFinding(f, zoomToFit=true) {
    // Keep the current zoom/aspect for a plain click, including across faces.
    if(!f.bounds){highlight();updateLayers();return;}
    const width=view[2],height=view[3];
    if(f.kind!=='routing_detour'&&!f.connection&&!f.net_name&&side!==f.side)show(f.side,true);
    const b=f.bounds,span=Math.max(b[2]-b[0],b[3]-b[1],3)+3;
    const w=zoomToFit?span:width,h=zoomToFit?span:height;
    let x=(b[0]+b[2])/2;if(side==='bottom')x=DATA.width-x;
    view=[x-w/2,DATA.height-(b[1]+b[3])/2-h/2,w,h];updateView();updateLayers();
}
function drawFindingOverlay() {
    $('finding-history-badge').hidden=true;
    let group=$('finding-overlay');if(!group){group=document.createElementNS(svgNS,'g');group.id='finding-overlay';projection.append(group);}group.replaceChildren();
    // Numbered screen-space markers are laid out by board_finding_labels.js.
    for(const id of selectedFindings){
        const f=findingById.get(id);if(!f||!onFindingFace(f,side))continue;
        const detail=document.createElementNS(svgNS,'g');detail.dataset.selectedFinding=id;if(id===chosenFinding)detail.id='finding-highlight';detail.setAttribute('pointer-events','none');
        const old=id===chosenFinding&&$('finding-previous').checked&&f.previous,geometry=old?f.previous:f;detail.dataset.history=String(Boolean(old));
        if(f.kind==='crowding'&&f.space_svg){const space=document.createElementNS(svgNS,'g');space.classList.add('crowding-space');if(id===chosenFinding)space.id='crowding-space';space.innerHTML=f.space_svg;detail.append(space);const sample=document.createElementNS(svgNS,'g');sample.classList.add('crowding-sample');if(id===chosenFinding)sample.id='crowding-sample';sample.innerHTML=f.sample_svg;detail.append(sample);}
        if(f.kind==='routing_detour'||f.connection||f.net_name){const route=document.createElementNS(svgNS,'g');route.classList.add('routing-current-path');route.innerHTML=f.route_svg;detail.append(route);}
        for(const item of geometry.bodies||[]){const g=document.createElementNS(svgNS,'g');g.dataset.findingBody=item.reference;g.innerHTML=item.svg;detail.append(g);}
        for(const land of geometry.lands||[]){const g=document.createElementNS(svgNS,'g');g.dataset.findingLand=land.reference+'.'+land.pad;g.innerHTML=land.svg;detail.append(g);}
        if(!old&&f.land_overlap_svg&&f.kind!=='body_land_overlap'){const area=document.createElementNS(svgNS,'g');area.classList.add('finding-land-overlap-area');area.innerHTML=f.land_overlap_svg;detail.append(area);}
        if(geometry.overlap_svg){const area=document.createElementNS(svgNS,'g');area.classList.add('finding-overlap-area');if(id===chosenFinding)area.id='finding-overlap-area';area.innerHTML=geometry.overlap_svg;detail.append(area);}
        group.append(detail);if(old)$('finding-history-badge').hidden=false;
    }
}
const originalLayerUpdate=updateLayers;
updateLayers=function(){drawFindingOverlay();originalLayerUpdate();};
const historyBadge=document.createElement('div');historyBadge.id='finding-history-badge';historyBadge.hidden=true;historyBadge.textContent='Historical placement overlay — current board underneath';document.querySelector('.stage').append(historyBadge);
for(const [id,event] of [['finding-search','input'],['finding-filter','change'],['finding-side','change'],['finding-owner','change'],['finding-state','change']])$(id).addEventListener(event,()=>{clearFindingSelection();renderFindingList();});
function findingTable(rows){
    const cells=[['Finding','Type','Side','References','Status','Assigned to','Score / 100','Gap (mm)','Overlap (mm2)','Description','Route length (mm)','Reference (mm)','Vias','Layers','Connection centre offset (mm)','Ignore message','Schematic circuit context']];
    for(const f of rows)cells.push([f.title,findingType(f),findingFace(f),f.references.join(', '),f.status==='resolved'?'Corrected':isIgnored(f.id)?'Ignored':'Current',assignmentReady?ownerLabel(assignedTasks.get(f.id)?.owner||'unassigned'):'Unavailable',f.score??'',f.gap_mm??'',f.overlap_mm2??'',f.description,f.routing?.length_mm??'',f.routing?.reference_length_mm??'',f.routing?.via_count??'',f.routing?.layers.join(', ')??f.connection?.layers?.join(', ')??f.connection?.layer??'',f.connection?.offset_mm??'',assignedTasks.get(f.id)?.ignore_message||'',f.circuit_context?.summary||'']);
    return cells.map(row=>row.map(value=>String(value??'').replace(/[\t\r\n]+/g,' ')).join('\t')).join('\r\n');
}
async function writeReviewClipboard(text){
    try{
        if(!navigator.clipboard?.writeText)throw Error('Clipboard API unavailable');
        await navigator.clipboard.writeText(text);
    }catch(primaryError){
        // Support local-file previews without reading the user's clipboard.
        const previous=document.activeElement,field=document.createElement('textarea');
        field.value=text;field.readOnly=true;field.style.cssText='position:fixed;left:-9999px;top:0';document.body.append(field);
        try{field.select();if(!document.execCommand('copy'))throw primaryError;}
        finally{field.remove();previous?.focus({preventScroll:true});}
    }
}
async function copyFindings(selectedOnly){
    const rows=matchingFindings().filter(f=>!selectedOnly||selectedFindings.has(f.id));if(!rows.length)return;
    const text=findingTable(rows),message=$('finding-copy-status');
    try{
        await writeReviewClipboard(text);
        message.textContent=`Copied ${rows.length} ${rows.length===1?'finding':'findings'} — paste into Excel or a text editor.`;
    }catch(error){message.textContent='Copy failed: clipboard access was blocked. Allow clipboard access and try again.';}
}
let lastHoverContext=null,componentUnderPointer=false;
board.addEventListener('pointermove',e=>{
    componentUnderPointer=false;if(drag)return;
    const hit=e.target.closest('[data-ref]'),component=hit&&DATA.components.find(c=>c.reference===hit.dataset.ref);
    if(!component)return;componentUnderPointer=true;
    if(lastHoverContext?.reference===component.reference)return;
    lastHoverContext={reference:component.reference,text:info(component)};
    $('copy-hover-details').disabled=false;$('copy-hover-details').textContent='Copy '+component.reference+' details';
    $('hover-copy-context').textContent='Last hovered: '+component.reference+' — Ctrl+C also copies while hovering.';
    $('hover-copy-status').textContent='';
});
board.addEventListener('pointerleave',()=>{componentUnderPointer=false;});
async function copyHoverDetails(){
    const context=lastHoverContext;if(!context)return;
    try{await writeReviewClipboard(context.text);$('hover-copy-status').textContent='Copied '+context.reference+' hover details.';}
    catch(error){$('hover-copy-status').textContent='Copy failed: clipboard access was blocked.';}
}
$('copy-hover-details').onclick=copyHoverDetails;
document.addEventListener('keydown',e=>{
    if(!(e.ctrlKey||e.metaKey)||e.key.toLowerCase()!=='c'||!componentUnderPointer||!lastHoverContext)return;
    if(e.target.closest('input,textarea,select,[contenteditable="true"]')||window.getSelection()?.toString())return;
    e.preventDefault();copyHoverDetails();
});
$('copy-selected-findings').onclick=()=>copyFindings(true);
$('copy-visible-findings').onclick=()=>copyFindings(false);
$('finding-reset-filters').onclick=()=>{
    $('finding-search').value='';$('finding-filter').value='all';$('finding-side').value='all';$('finding-owner').value='all';$('finding-state').value='active';
    clearFindingSelection();renderFindingList();
};
function selectAllFindings(){
    findingKeyboardRange=null;selectedFindings.clear();matchingFindings().forEach(f=>selectedFindings.add(f.id));
    chosenFinding=[...selectedFindings][0]||null;selectionAnchor=chosenFinding;
    if(chosenFinding)selectFinding(chosenFinding,false,true);else clearFindingSelection();
}
$('finding-select-all').onclick=selectAllFindings;
function stepFinding(direction,event){
    const ids=matchingFindings().map(f=>f.id);if(!ids.length)return;
    const focused=document.activeElement?.closest('.finding-row')?.dataset.findingId;
    const current=ids.includes(focused)?focused:chosenFinding,index=ids.indexOf(current);
    const next=index<0?(direction>0?0:ids.length-1):Math.max(0,Math.min(ids.length-1,index+direction));
    const id=ids[next],ctrl=event.ctrlKey||event.metaKey;
    if(event.shiftKey){
        if(!findingKeyboardRange||findingKeyboardRange.additive!==ctrl||!ids.includes(findingKeyboardRange.anchor)){
            const anchor=ids.includes(selectionAnchor)?selectionAnchor:(current||id);
            findingKeyboardRange={anchor,additive:ctrl,base:ctrl?new Set(selectedFindings):new Set()};
        }
        selectionAnchor=findingKeyboardRange.anchor;
        selectedFindings.clear();for(const kept of findingKeyboardRange.base)if(ids.includes(kept))selectedFindings.add(kept);
        const a=ids.indexOf(selectionAnchor);ids.slice(Math.min(a,next),Math.max(a,next)+1).forEach(x=>selectedFindings.add(x));
        selectFinding(id,false,true);
    }else if(ctrl){findingKeyboardRange=null;selectionAnchor=id;}
    else handleFindingSelection(id,{});
    const list=$('finding-list'),row=[...list.querySelectorAll('.finding-row')].find(r=>r.dataset.findingId===id);
    if(row){
        row.focus({preventScroll:true});
        const bounds=row.getBoundingClientRect(),viewport=list.getBoundingClientRect();
        if(bounds.top<viewport.top)list.scrollTop+=bounds.top-viewport.top;
        else if(bounds.bottom>viewport.bottom)list.scrollTop+=bounds.bottom-viewport.bottom;
    }
}
$('finding-list').addEventListener('keydown',e=>{
    if(e.altKey)return;
    if(['ArrowUp','ArrowDown'].includes(e.key)){e.preventDefault();e.stopPropagation();stepFinding(e.key==='ArrowDown'?1:-1,e);}
    else if(e.key===' '){
        e.preventDefault();const id=e.target.closest('.finding-row')?.dataset.findingId||chosenFinding;
        if(id)handleFindingSelection(id,{ctrlKey:true},false);
    }else if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='a'){
        e.preventDefault();selectAllFindings();
    }else if(e.key==='Escape'){e.preventDefault();clearFindingSelection();}
});
$('finding-list').addEventListener('keyup',e=>{if(e.key==='Shift')findingKeyboardRange=null;});
$('finding-zoom').onclick=()=>{const f=findingById.get(chosenFinding);if(f)focusFinding(f);};
$('finding-clear').onclick=clearFindingSelection;
$('finding-previous').onchange=()=>updateLayers();
board.addEventListener('dblclick',e=>{const marker=e.target.closest('[data-finding-marker]');if(marker){e.preventDefault();e.stopImmediatePropagation();selectFinding(marker.dataset.findingMarker,true);}},true);
board.addEventListener('click',e=>{const marker=e.target.closest('[data-finding-marker]');if(marker)handleFindingSelection(marker.dataset.findingMarker,e);});
renderFindingList();

function ownerLabel(owner){return owner==='ai'?'Assigned to AI':owner==='user'?'Assigned to me':'Unassigned';}
function updateAssignmentPanel(message){
    const targets=[...selectedFindings].map(id=>findingById.get(id)),count=targets.length,enabled=assignmentReady&&!assignmentBusy&&count>0&&targets.every(f=>f.status!=='resolved');
    for(const id of ['assign-user','assign-ai','assign-clear'])$(id).disabled=!enabled;
    $('assign-user').textContent=count>1?`Assign ${count} to me`:'Assign to me';$('assign-ai').textContent=count>1?`Assign ${count} to AI`:'Assign to AI';$('assign-clear').textContent=count>1?`Unassign ${count}`:'Unassign';
    const editable=dispositionReady&&enabled;
    $('ignore-findings').disabled=!editable||targets.every(f=>isIgnored(f.id));
    $('restore-findings').disabled=!editable||targets.every(f=>!isIgnored(f.id));
    $('edit-ignore-message').disabled=!editable||targets.some(f=>!isIgnored(f.id));
    $('ignore-findings').textContent=count>1?`Ignore selected (${count})`:'Ignore selected';
    $('restore-findings').textContent=count>1?`Restore selected (${count})`:'Restore selected';
    $('finding-owner').disabled=!assignmentReady;$('export-tasks').disabled=!assignmentReady;
    const owners=new Set([...selectedFindings].map(id=>assignedTasks.get(id)?.owner||'unassigned'));
    $('assignment-state').textContent=message||(assignmentBusy?'Saving selected assignments…':!assignmentReady?'Open the hosted review to use shared assignments.':!count?'Select findings to assign them.':!enabled?'Corrected history cannot be assigned.':count+' selected · '+(owners.size===1?ownerLabel([...owners][0]):'Mixed owners'));
}
async function loadAssignments(){
    if(location.protocol!=='http:'||!FINDING_REVIEW.review_id){updateAssignmentPanel();return;}
    try{
        const response=await fetch('/api/tasks?review='+encodeURIComponent(FINDING_REVIEW.review_id),{cache:'no-store'});
        if(!response.ok)throw Error('Shared assignments unavailable');const data=await response.json();
        if(data.review_id!==FINDING_REVIEW.review_id||data.board_sha256!==FINDING_REVIEW.board_sha256)throw Error('Assignment source differs');
        dispositionReady=data.disposition_api_version===2;assignmentToken=data.csrf_token;const before=JSON.stringify([...assignedTasks.values()]);assignedTasks.clear();data.tasks.forEach(t=>assignedTasks.set(t.id,t));assignmentReady=true;renderReviewHistory(data.previous_review_choices);
        if(before!==JSON.stringify(data.tasks))renderFindingList();updateAssignmentPanel();
    }catch(error){assignmentReady=false;dispositionReady=false;updateAssignmentPanel(error.message);}
}
async function assignFinding(owner){
    const ids=[...selectedFindings];if(!assignmentReady||assignmentBusy||!ids.length)return;
    assignmentBusy=true;updateAssignmentPanel();
    try{
        const response=await fetch('/api/tasks/assign',{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':assignmentToken},body:JSON.stringify({review_id:FINDING_REVIEW.review_id,assignments:ids.map(id=>({finding_id:id,expected_revision:assignedTasks.get(id)?.revision||0})),owner})});
        const data=await response.json();if(!response.ok){await loadAssignments();throw Error(data.error||'Could not save assignments');}
        await loadAssignments();assignmentBusy=false;updateAssignmentPanel('Saved '+data.assignments.length+' assignments on server: '+ownerLabel(owner));
    }catch(error){assignmentBusy=false;updateAssignmentPanel(error.message);}
}
async function setFindingDisposition(disposition,request=null){
    const ids=request?request.items.map(i=>i.finding_id):[...selectedFindings];if(!assignmentReady||!dispositionReady||assignmentBusy||!ids.length)return;
    assignmentBusy=true;updateAssignmentPanel(disposition==='ignored'?'Ignoring selected findings…':'Restoring selected findings…');
    try{
        const response=await fetch('/api/tasks/disposition',{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':assignmentToken},body:JSON.stringify({review_id:FINDING_REVIEW.review_id,items:request?.items||ids.map(id=>({finding_id:id,expected_revision:assignedTasks.get(id)?.disposition_revision||0})),disposition,...(disposition==='ignored'?{message:request?.message}:{})})});
        const data=await response.json();if(!response.ok){await loadAssignments();throw Error(data.error||'Could not save finding state');}
        await loadAssignments();assignmentBusy=false;updateAssignmentPanel((disposition==='ignored'?'Saved ignore message for ':'Restored ')+data.dispositions.length+' findings.');return true;
    }catch(error){assignmentBusy=false;updateAssignmentPanel(error.message);if(request)$('ignore-error').textContent=error.message+' Your message is retained. Close and reopen the modal if another reviewer changed these findings.';return false;}
}
function openIgnoreModal(edit=false){
    if(!assignmentReady||!dispositionReady||assignmentBusy)return;
    const ids=[...selectedFindings];if(!ids.length||ids.some(id=>findingById.get(id)?.status==='resolved'))return;
    pendingIgnore={items:ids.map(id=>({finding_id:id,expected_revision:assignedTasks.get(id)?.disposition_revision||0}))};
    $('ignore-title').textContent=edit?'Edit ignore message':'Ignore selected findings';
    $('ignore-warning').hidden=ids.length<2;
    $('ignore-warning').textContent=ids.length>1?`You selected ${ids.length} findings. Saving applies the same message to ALL items listed below, replacing any previous ignore messages.`:'';
    $('ignore-items').replaceChildren();
    for(const id of ids){const f=findingById.get(id),li=document.createElement('li');li.textContent=`${findingNumbers.get(id)} · ${f.title} — ${findingLabels[f.kind]} · ${findingFace(f)}`;li.dataset.ignoreFindingId=id;$('ignore-items').append(li);}
    const messages=[...new Set(ids.map(id=>assignedTasks.get(id)?.ignore_message||''))];
    $('ignore-message').value=messages.length===1?messages[0]:'';
    $('ignore-message-hint').textContent=messages.length>1?'These findings have different messages. Enter one message to apply to this selection.':'You can edit this message before saving. Maximum 2,000 characters.';
    $('ignore-confirm').textContent=edit?`Save message for ${ids.length} ${ids.length===1?'finding':'findings'}`:`Ignore ${ids.length} ${ids.length===1?'finding':'findings'}`;
    $('ignore-error').textContent='';$('ignore-message').setCustomValidity('');$('ignore-dialog').showModal();$('ignore-message').focus();
}
$('ignore-form').onsubmit=async event=>{
    event.preventDefault();if(!pendingIgnore||assignmentBusy)return;
    const field=$('ignore-message');field.setCustomValidity(field.value.trim()?'':'Enter a review message.');if(!field.reportValidity())return;
    const request={items:pendingIgnore.items.map(i=>({...i})),message:field.value.trim()};
    $('ignore-confirm').disabled=true;$('ignore-cancel').disabled=true;field.disabled=true;
    try{if(await setFindingDisposition('ignored',request))$('ignore-dialog').close();}
    finally{$('ignore-confirm').disabled=false;$('ignore-cancel').disabled=false;field.disabled=false;}
};
$('ignore-message').oninput=()=>$('ignore-message').setCustomValidity('');
$('ignore-cancel').onclick=()=>$('ignore-dialog').close();
$('ignore-dialog').addEventListener('cancel',event=>{if(assignmentBusy)event.preventDefault();});
$('ignore-dialog').addEventListener('close',()=>{pendingIgnore=null;});
$('ignore-findings').onclick=()=>openIgnoreModal(false);$('edit-ignore-message').onclick=()=>openIgnoreModal(true);$('restore-findings').onclick=()=>setFindingDisposition('active');
$('assign-user').onclick=()=>assignFinding('user');$('assign-ai').onclick=()=>assignFinding('ai');$('assign-clear').onclick=()=>assignFinding('unassigned');
$('export-tasks').onclick=()=>{const data={review_id:FINDING_REVIEW.review_id,board_sha256:FINDING_REVIEW.board_sha256,tasks:[...assignedTasks.values()],exported_at:new Date().toISOString(),automatic_execution:false,manufacturing_approved:false};const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'})),a=document.createElement('a');a.href=url;a.download='board-review-tasks-'+FINDING_REVIEW.review_id.slice(0,12)+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
loadAssignments();setInterval(()=>{if(!document.hidden&&!assignmentBusy)loadAssignments();},10000);

// A changed CAD source does not silently inherit assignments or approvals.
function renderReviewHistory(previous){
 if(!previous)return;
 let history=$('review-choice-history');if(!history){history=document.createElement('details');history.id='review-choice-history';$('assignment-panel').append(history);}
 const open=history.open;history.replaceChildren();history.open=open;
 const heading=document.createElement('summary');heading.textContent='Previous review choices and carried assignments';history.append(heading);
 const note=document.createElement('p');note.textContent='Owners follow matched findings. Ignore decisions carry only when the finding evidence is unchanged. Other decisions remain recorded here.';history.append(note);
 const list=document.createElement('ul');for(const task of previous.tasks){const li=document.createElement('li');li.textContent=task.title+' — '+ownerLabel(task.owner)+' — '+task.current_status+(task.disposition==='ignored'?' — Previous ignore message: '+(task.ignore_message||'No message recorded'):'');list.append(li);}history.append(list);
}
renderReviewHistory(FINDING_REVIEW.previous_assignments);

/* Adopted from the sibling review implementation (same page platform, same DOM
   id contract); source and deltas are recorded in vendor/PROVENANCE.md. */
/* Board-linked findings; extends the established artwork viewer without changing CAD. */
'use strict';
// A preparation binding no findings report carries FINDING_REVIEW=null; the
// panel stays inert (a null deref here kills every asset loaded after this
// file -- measured 2026-11-01 on a findings-free preparation).
const findingRows = FINDING_REVIEW ? FINDING_REVIEW.findings : [];
const FINDINGS_BOUND = !!FINDING_REVIEW;
// Stable within this source report: filters never renumber a finding.
const numberedFindings=[...findingRows.filter(f=>f.status!=='resolved'),...findingRows.filter(f=>f.status==='resolved')];
const findingNumbers=new Map(numberedFindings.map((f,i)=>[f.id,i+1]));
let pendingIgnore=null;
let findingKeyboardRange=null;
let initialFindingSelection=true;
let chosenFinding = null,selectionAnchor=null;const selectedFindings=new Set();
let assignmentReady=false,assignmentBusy=false,assignmentToken=null,dispositionReady=false,instructionsReady=false;const assignedTasks=new Map();
const findingById = new Map(findingRows.map(f => [f.id, f]));
// A finding may carry a generic `location` produced by any findings producer:
// `bounds` = [x0,y0,x1,y1] in the DATA frame (board mm minus DATA.origin, file
// y-down), `side` ('top'|'bottom'), optional `both_faces`, optional `markers`
// [{x,y,label,r}] = the problem positions themselves.  Normalized once here
// into the geometry the artwork machinery already consumes -- bounds drive
// the numbered markers, the caption anchor, plain-click centring and
// Zoom-to-finding; markers become ring+dot overlays.  A producer's own
// `bodies` svg always takes precedence over the generic rings.
const markerPalette=['#67e5d1','#ffd17b','#9baaff'];
for(const f of findingRows){
    if(!f.location)continue;
    f.side=f.location.side||f.side||'top';
    f.both_faces=!!f.location.both_faces;
    if(f.location.bounds)f.bounds=f.location.bounds;
    if(f.location.markers&&!f.bodies)f.bodies=f.location.markers.map((m,i)=>{
        const color=markerPalette[i%markerPalette.length],r=m.r??0.95;
        return {reference:'marker-'+(m.label??i),
            svg:'<circle cx="'+m.x+'" cy="'+m.y+'" r="'+r+'" fill="none" stroke="'+color+'" stroke-width="0.18"/>'
               +'<circle cx="'+m.x+'" cy="'+m.y+'" r="0.16" fill="'+color+'"/>',
            label:m.label};
    });
}
const findingLabels = {native_erc:'Schematic electrical rules',native_drc:'PCB design rules',silkscreen_preexisting:'Silkscreen clearances',silk_text_overlap:'Silkscreen text overlap',silk_text_spacing:'Silkscreen text spacing',silk_body_outline:'Orientation body silkscreen',generic_net_name:'Generic net name',body_overlap:'Body overlap',envelope_overlap:'Uncertain outline',body_land_overlap:'Body / solder land',body_proximity:'Tight gap',body_model_review:'Model / outline review',missing_outline:'Missing outline',crowding:'Crowding suggestion',routing_detour:'Routing detour',wire_stub:'Loose track end',missed_pad:'Possible missed pad',pad_anchor:'Pad-centre contact',junction_contact:'Implicit junction',native_stub:'KiCad dangling track',native_open:'KiCad open',native_thermal:'KiCad starved thermal',redundant_loop:'Redundant copper loop'};
const onFindingFace=(f,face)=>f.net_name?f.net_name.board_location:f.kind==='routing_detour'||!!f.connection||f.side===face||f.both_faces===true;
const connectionMeasure=f=>f.connection.air_wire_mm!==undefined?(f.connection.air_wire_mm===null?'Open connection':fmt(f.connection.air_wire_mm)+' mm air-wire (straight line, not a route)'):f.connection.native?'Source-matched KiCad10 evidence':f.connection.offset_mm!==undefined?(f.connection.offset_mm*1000).toFixed(3)+' µm centre offset':fmt(f.connection.segment_length_mm||0)+' mm loose segment';
const circuitConstrained=f=>Boolean(f.kind==='crowding'&&f.circuit_context?.move_requires_circuit_review);
const findingType=f=>f.native_drc?'KiCad: '+String(f.native_drc.type).replaceAll('_',' '):circuitConstrained(f)?'Circuit placement review':findingLabels[f.kind]||f.kind;
for(const type of [...new Set(findingRows.filter(f=>f.native_drc).map(f=>f.native_drc.type))].sort())$('finding-filter').add(new Option('KiCad: '+String(type).replaceAll('_',' '),'native_drc:'+type));
// Copper layers read by board face: Top (F.Cu), Bottom (B.Cu); inner layers keep their name.
const layerLabel=l=>({'F.Cu':'Top (F.Cu)','B.Cu':'Bottom (B.Cu)'})[l]||l;
const findingFace=f=>f.native_drc?.layers.length?'Layers '+f.native_drc.layers.map(layerLabel).join(' / '):f.kind==='native_erc'?'Schematic':(f.both_faces===true||f.location?.both_faces===true)?'Both faces':f.net_name?(f.net_name.board_location?'PCB + schematic':'Schematic only'):f.connection?'Layer '+(f.connection.layers||[f.connection.layer]).map(layerLabel).join(' / '):f.kind==='routing_detour'?'Layers '+f.routing.layers.map(layerLabel).join(' / '):(f.side==='top'?'Top':f.side==='bottom'?'Bottom':'Location not recorded');
const fmt = n => Number(n).toFixed(3);
const counts = FINDINGS_BOUND ? (FINDING_REVIEW.counts||{}) : {};
const FINDINGS_AVAILABLE=FINDINGS_BOUND&&(findingRows.length>0||counts.native_drc_violations!==undefined);
$('finding-summary').textContent = !FINDINGS_BOUND
    ? 'No findings report is bound to this preparation; the checks carry the evidence.'
    : $('finding-summary').textContent = `${counts.body_overlaps} body overlaps · ${counts.uncertain_overlaps} uncertain overlaps · ${counts.body_land_overlaps||0} additional body/land findings · ${counts.proximity} tight gaps · ${counts.model_reviews||0} model/outline reviews · ${counts.resolved} corrected · ${counts.crowding||0} crowding reviews (${counts.circuit_crowding||0} circuit constrained) · ${counts.routing_detours||0} routing detours · ${counts.connection_findings||0} source connection reviews · ${counts.native_connection_findings||0} KiCad connection findings · ${counts.generic_net_names||0} generic net names · ${counts.silk_body_outlines||0} body-silkscreen findings · ${counts.silk_text_overlaps||0} text overlaps · ${counts.silk_text_spacing||0} text spacing findings`;
$('finding-source').textContent = !FINDINGS_BOUND
    ? 'No findings source.'
    : (FINDING_REVIEW.total_parts!==undefined
    ? `Nominal outlines: ${FINDING_REVIEW.covered_parts}/${FINDING_REVIEW.total_parts}. No 3D/tolerance approval. Source ${FINDING_REVIEW.board_sha256.slice(0,12)}.`
    : `Source ${FINDING_REVIEW.board_sha256.slice(0,12)}. Findings are review aids, not DRC verdicts.`);
if(counts.native_drc_violations!==undefined){
 const capped=(FINDING_REVIEW.native_drc_coverage||[]).some(c=>!c.counts_reliable);
 $('finding-summary').textContent=`KiCad DRC: ${counts.native_drc_violations} violations (${counts.native_drc_items} reported items) · ${counts.native_drc_unconnected} unconnected · ${counts.native_drc_parity} schematic parity findings.`+(capped?' Report may be truncated; displayed counts are lower bounds.':'')+' Full report is available in Downloads.';
}else if(!FINDINGS_AVAILABLE)$('finding-summary').textContent='No detailed findings were supplied to this panel. This is not a clean-board verdict; see the gate checks.';
const isIgnored=id=>assignedTasks.get(id)?.disposition==='ignored';
function matchingFindings() {
    const query=$('finding-search').value.trim().toLowerCase(), kind=$('finding-filter').value, face=$('finding-side').value,owner=$('finding-owner').value;
    const state=kind==='ignored'?'ignored':$('finding-state').value;
    return findingRows.filter(f => (state==='all'||isIgnored(f.id)===(state==='ignored')) && (owner==='all'||(assignedTasks.get(f.id)?.owner||'unassigned')===owner) && (face==='all'||onFindingFace(f,face)) && [f.title,f.description,f.kind,f.side,f.references.join(' '),detourSearchText(f),assignedTasks.get(f.id)?.ignore_message||'',assignedTasks.get(f.id)?.instruction_message||''].join(' ').toLowerCase().includes(query) &&
        (kind==='resolved'?f.status==='resolved':f.status!=='resolved'&&(kind==='all'||kind==='ignored'||kind==='native_drc:'+f.native_drc?.type||kind==='overlaps'&&['body_overlap','envelope_overlap'].includes(f.kind)||kind===f.kind||kind==='circuit_crowding'&&circuitConstrained(f)||kind==='body_land_overlap'&&f.land_intersections?.length)));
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
    $('finding-count').textContent=FINDINGS_AVAILABLE?`${rows.length} of ${total} ${history?'corrected':'current'} findings${hidden?' · '+hidden+' hidden by filters':''}`:'No findings data supplied';
    const ignored=findingRows.filter(f=>f.status!=='resolved'&&isIgnored(f.id)).length;
    $('finding-filter').querySelector('[value=ignored]').textContent='Ignored findings ('+ignored+')';
    if(ignored)$('finding-count').textContent+=' · '+ignored+' ignored';
    $('finding-reset-filters').disabled=$('finding-filter').value==='all'&&$('finding-side').value==='all'&&$('finding-owner').value==='all'&&$('finding-state').value==='active'&&!$('finding-search').value;

    for(const [rowIndex,f] of rows.entries()){
        const button=document.createElement('button');button.type='button';button.className='finding-row '+f.severity;button.dataset.findingId=f.id;button.setAttribute('role','option');button.setAttribute('aria-selected',String(selectedFindings.has(f.id)));button.setAttribute('aria-pressed',String(selectedFindings.has(f.id)));
        const title=document.createElement('strong');title.textContent=findingNumbers.get(f.id)+' · '+f.title;
        const meta=document.createElement('span');meta.textContent=`${isIgnored(f.id)?'Ignored · ':''}${findingFace(f)} · ${f.status==='resolved'?'Corrected':findingType(f)}`;
        const measure=document.createElement('small');measure.textContent=f.kind==='native_open'&&!f.connection?'Zone island · the engine reports no position':f.native_count!==undefined?`${f.native_count} native DRC findings`:f.kind==='native_erc'?'Native schematic ERC evidence':f.silkscreen_text?(f.overlap_mm2>0?`${fmt(f.overlap_mm2)} mm² text-envelope overlap`:`${fmt(f.gap_mm)} mm text-envelope gap`):f.model_assignment_issue?f.model_assignment_issue.replaceAll('_',' '):f.model_assignment_missing?'No 3D model linked':f.silkscreen?`${(100*(f.silkscreen.visible_fraction||0)).toFixed(0)}% body contour visible`:f.net_name?`${f.net_name.contacts.length} PCB pads · ${f.net_name.sheets.map(s=>'sheet '+s.number).join(', ')||'no schematic location'}`:f.connection?connectionMeasure(f):f.kind==='routing_detour'?`${fmt(f.routing.length_mm)} mm · ${f.routing.detour_ratio===null?'loop':f.routing.detour_ratio.toFixed(2)+'× reference'} · ${f.routing.via_count} vias`:f.kind==='crowding'?`${circuitConstrained(f)?'Circuit review · geometric score':'Score'} ${Number(f.score).toFixed(1)} / 100 · optional`:f.overlap_mm2>0?`${fmt(f.overlap_mm2)} mm² overlap`:f.gap_mm!==null?`${fmt(f.gap_mm)} mm ${f.gap_basis==='manufacturer_maximum_body'?'calculated body gap':'outline gap'}`:'Outline needs verification';
        if(f.native_drc)measure.textContent=f.native_drc.position_scope==='reported_item_positions'?'Native DRC · markers locate reported items':'Native DRC · location not verified';
        const assignment=document.createElement('small');assignment.className='assignment-badge';assignment.textContent=assignmentReady?ownerLabel(assignedTasks.get(f.id)?.owner||'unassigned'):'Assignment unavailable';button.append(title,meta,measure);appendDetourSummary(button,f);button.append(assignment);button.addEventListener('click',e=>handleFindingSelection(f.id,e));
        button.addEventListener('dblclick',e=>{e.preventDefault();selectFinding(f.id,true,true);});
        button.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();selectFinding(f.id,true,true);}});
        if(isIgnored(f.id)){const note=document.createElement('small');note.className='ignore-note';note.textContent='Review message: '+(assignedTasks.get(f.id)?.ignore_message||'Not recorded in the older review');button.append(note);}
        const instruction=assignedTasks.get(f.id);if(instruction?.instruction_message){const note=document.createElement('small');note.className='instruction-preview'+(instruction.instruction_needs_review?' instruction-review-needed':'');note.textContent=(instruction.instruction_needs_review?'AI instructions need review: ':'AI instructions: ')+instruction.instruction_message.slice(0,160)+(instruction.instruction_message.length>160?'…':'');button.append(note);}
        $('finding-list').append(button);
    }
    if(!rows.length){const p=document.createElement('p');p.className='finding-empty';p.textContent=FINDINGS_AVAILABLE?'No findings match this filter.':'Detailed findings are unavailable. Check the gate results; this panel cannot establish that the board is clean.';$('finding-list').append(p);}
    if(hadFocus){const replacement=[...list.querySelectorAll('.finding-row')].find(row=>row.dataset.findingId===focusedId);(replacement||list).focus({preventScroll:true});}
    $('finding-list').scrollTop=scroll;if(chosenFinding)showFindingDetails(findingById.get(chosenFinding));paintSelection();updateLayers();
}
function showFindingDetails(f) {
    const detail=$('finding-detail');detail.replaceChildren();
    const title=document.createElement('strong');title.textContent=f.title+' · '+(f.status==='resolved'?'Corrected':findingType(f));
    const text=document.createElement('p');text.textContent=f.description;
    const numbers=document.createElement('p');numbers.textContent=f.silkscreen_text?(f.overlap_mm2>0?`Conservative text-envelope intersection: ${fmt(f.overlap_mm2)} mm².`:`Text-envelope gap: ${fmt(f.gap_mm)} mm; required review gap 0.18 mm.`):f.model_assignment_issue?f.description:f.model_assignment_missing?'The current CAD has no assigned 3D model. The highlighted 2D body is still used for clearance checks.':f.silkscreen?'Printed outline coverage needs review; see the highlighted body and silkscreen layer.':f.net_name?`${f.net_name.contacts.length} PCB pads. ${f.net_name.board_location?'Highlighted copper and pads belong to this net.':'No PCB geometry exists for this schematic net.'}`:f.connection?connectionMeasure(f)+(f.connection.air_wire_mm!==undefined?'. Pads and their components are outlined in blue.':'; automatic deletion is disabled.'):f.kind==='routing_detour'?`Current explicit path ${fmt(f.routing.length_mm)} mm; obstacle-free 45° reference ${fmt(f.routing.reference_length_mm)} mm; excess ${fmt(f.routing.excess_mm)} mm. ${f.routing.via_count} vias, ${f.routing.corners} corners. ${f.routing.policy==='ordinary_digital'?'Digital control path':'Specialist constraints required'}. Reference ignores obstacles; it is not a verified shortening.`:f.kind==='crowding'?`Opportunity score ${Number(f.score).toFixed(1)} / 100. Current land/mask gap ${fmt(f.metrics.current_min_gap_mm)} mm; sampled gap up to ${fmt(f.metrics.sampled_gap_mm)} mm. Nearby unoccupied component area ${(100*f.metrics.nearby_free_fraction).toFixed(0)}%; ${f.metrics.feasible_samples}/${f.metrics.samples_tested} space samples fit. Optional review, not a required move.`:f.overlap_mm2>0?`Overlap area: ${fmt(f.overlap_mm2)} mm².`:f.gap_mm!==null?`${f.gap_basis==='manufacturer_maximum_body'?'Calculated body clearance':'Source-outline clearance'}: ${fmt(f.gap_mm)} mm.`:'Body geometry unavailable.';
    if(circuitConstrained(f))numbers.textContent=`Geometric score ${Number(f.score).toFixed(1)} / 100; body/land-mask envelope gap ${fmt(f.metrics.current_min_gap_mm)} mm. The independent move sample is withheld because the circuit association must be reviewed. No clearance or assembly requirement is waived.`;
    const legend=document.createElement('p');legend.className='finding-legend';
    if(f.location?.markers)legend.textContent='Rings: the problem positions the finding is anchored to (producer-measured, board coordinates). Review overlays are not printed.';
    else{f.references.forEach((ref,i)=>{const chip=document.createElement('span');chip.textContent=ref+(i<f.references.length-1?' · ':'');chip.style.color=['#67e5d1','#ffd17b','#9baaff'][i%3];legend.append(chip);});legend.append(' — body outlines. Magenta: overlapping area. Review overlays are not printed.');}
    if(f.native_drc){numbers.textContent='Native KiCad DRC · '+findingType(f);legend.textContent=f.native_drc.position_scope==='reported_item_positions'?'Rings locate items reported by KiCad, not inferred clearance conflict points. Full engine evidence is available in Downloads.':'Location not verified. Zone anchors and unsupported coordinate units are not plotted as conflict locations.';}
    if(f.silkscreen_text)legend.textContent='Coloured boxes: printed text envelopes. Magenta: their intersection. Highlights are review-only; check the underlying text in the final CAM legend.';
    if(f.gap_basis==='manufacturer_maximum_body')legend.textContent='Coloured bodies: reviewed manufacturer maximum IC/diode dimensions and the source outline of the other component. CAD positions and copper are unchanged. Capacitor MPN/tolerance and actual Fusion model attachment remain unverified.';
    if(f.kind==='routing_detour')legend.textContent='Coloured lines: current copper by native layer. Green/white dots: inspected path ends. No replacement route is implied. Native connectivity, pours and DRC must validate a repair.';
    if(f.net_name)legend.textContent='Amber: the actual net copper and pads, when present. Review the schematic function before choosing a name; no automatic renaming.';
    if(f.connection&&f.connection.air_wire_mm!==undefined)legend.textContent='Gold dashed: air-wire between the two unconnected ends (a straight line, not a route to apply). Red: the ends. Blue: the pads and their components. Native connectivity and DRC must validate any repair.';
    else if(f.connection)legend.textContent='Red: inspected copper/endpoints. Gold: diagnostic connection between points, not a route to apply. Blue: candidate pad. A nearby pad does not prove intended attachment.';
    detail.append(title);appendDetourComponents(detail,f);detail.append(text,numbers,legend);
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
    const instruction=assignedTasks.get(f.id);if(instruction?.instruction_message){const note=document.createElement('p');note.className='ai-instruction-text';note.textContent=(instruction.instruction_needs_review?'AI instructions — review after changed evidence: ':'AI instructions: ')+instruction.instruction_message;detail.append(note);}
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
    // Apply once on selection, not on redraw: reviewers can still adjust layers.
    // The selected route is an independent overlay; hide other copper and pours.
    if(f.kind==='routing_detour'){
        const contextLayers=new Set(['outline','mask','bodies','holes']);
        for(const layer of visible.keys())visible.set(layer,contextLayers.has(layer));
        selectedPours.clear();
    }
    if(!preserve||!selectedFindings.has(id)){selectedFindings.clear();selectedFindings.add(id);selectionAnchor=id;}
    chosenFinding=id;selected=null;$('finding-previous').checked=false;
    showFindingDetails(f);paintSelection();
    // Modifier selection/assignment stays put. Plain clicks centre separately;
    // explicit double-click/Enter/Zoom actions also fit the finding bounds.
    if(focus)focusFinding(f);
    else{highlight();updateLayers();}
}
function focusFinding(f, zoomToFit=true) {
    if(window.boardView?.mode()==='3d'&&f.bounds)window.boardView.set('2d');
    // Explicit inspection reveals the relevant print layer; plain selection and
    // later redraws preserve the reviewer's manual layer choices.
    if(zoomToFit&&['silk_body_outline','silk_text_overlap','silk_text_spacing'].includes(f.kind))visible.set('silk',true);
    // Keep the current zoom/aspect for a plain click, including across faces.
    if(!f.bounds){highlight();updateLayers();return;}
    const width=view[2],height=view[3];
    if(f.kind!=='routing_detour'&&!f.connection&&!f.net_name&&side!==f.side)show(f.side,true);
    const b=f.bounds,span=Math.max(b[2]-b[0],b[3]-b[1],3)+3;
    const w=zoomToFit?span:width,h=zoomToFit?span:height;
    let x=(b[0]+b[2])/2;if(side==='bottom')x=DATA.width-x;
    view=[x-w/2,(b[1]+b[3])/2-h/2,w,h];updateView();updateLayers();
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
        if(f.kind==='routing_detour')appendDetourHighlights(detail,f);
        for(const item of geometry.bodies){const g=document.createElementNS(svgNS,'g');g.dataset.findingBody=item.reference;g.innerHTML=item.svg;detail.append(g);}
        for(const land of geometry.lands||[]){const g=document.createElementNS(svgNS,'g');g.dataset.findingLand=land.reference+'.'+land.pad;g.innerHTML=land.svg;detail.append(g);}
        if(!old&&f.land_overlap_svg&&f.kind!=='body_land_overlap'){const area=document.createElementNS(svgNS,'g');area.classList.add('finding-land-overlap-area');area.innerHTML=f.land_overlap_svg;detail.append(area);}
        if(geometry.overlap_svg){const area=document.createElementNS(svgNS,'g');area.classList.add('finding-overlap-area');if(id===chosenFinding)area.id='finding-overlap-area';area.innerHTML=geometry.overlap_svg;detail.append(area);}
        group.append(detail);if(old)$('finding-history-badge').hidden=false;
    }
}
const originalLayerUpdate=updateLayers;
updateLayers=function(){drawFindingOverlay();originalLayerUpdate();};
const historyBadge=document.createElement('div');historyBadge.id='finding-history-badge';historyBadge.hidden=true;historyBadge.textContent='Historical placement overlay — current board underneath';document.querySelector('.stage').append(historyBadge);
for(const [id,event] of [['finding-search','input'],['finding-filter','change'],['finding-side','change'],['finding-owner','change'],['finding-state','change']])$(id).addEventListener(event,()=>{
    if(id==='finding-filter'&&$('finding-filter').value==='ignored')$('finding-state').value='ignored';
    if(id==='finding-state'&&$('finding-state').value!=='ignored'&&$('finding-filter').value==='ignored')$('finding-filter').value='all';
    clearFindingSelection();renderFindingList();
});
function findingTable(rows){
    const cells=[['Finding','Type','Side','References','Status','Assigned to','Score / 100','Gap (mm)','Overlap (mm2)','Description','Route length (mm)','Reference (mm)','Vias','Layers','Connection centre offset (mm)','Ignore message','AI instructions','Instructions need review','Schematic circuit context','Net component pads','Pads touching highlighted section','Start pads','End pads']];
    for(const f of rows)cells.push([f.title,findingType(f),findingFace(f),detourReferences(f).join(', '),f.status==='resolved'?'Corrected':isIgnored(f.id)?'Ignored':'Current',assignmentReady?ownerLabel(assignedTasks.get(f.id)?.owner||'unassigned'):'Unavailable',f.score??'',f.gap_mm??'',f.overlap_mm2??'',f.description,f.routing?.length_mm??'',f.routing?.reference_length_mm??'',f.routing?.via_count??'',f.routing?.layers.map(layerLabel).join(', ')??f.connection?.layers?.map(layerLabel).join(', ')??(f.connection?.layer?layerLabel(f.connection.layer):''),f.connection?.offset_mm??'',assignedTasks.get(f.id)?.ignore_message||'',assignedTasks.get(f.id)?.instruction_message||'',assignedTasks.get(f.id)?.instruction_needs_review?'Yes':'',f.circuit_context?.summary||'',routeComponentContext(f)?.net_contacts.map(p=>p.label).join(', ')||'',routeComponentContext(f)?.section_contacts.join(', ')||'',routeComponentContext(f)?.endpoints[0].pads.join(', ')||'',routeComponentContext(f)?.endpoints[1].pads.join(', ')||'']);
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
let lastHoverContext=null,componentUnderPointer=false,lastCopyTargetKey='';
function componentCopyContext(){
    if(window.boardView?.mode()==='3d'){
        const refs=window.board3D?.selectedRefs||[];
        const component=refs.length===1&&DATA.components.find(c=>c.reference===refs[0]);
        return component?{reference:component.reference,text:info(component),source:'selection'}:null;
    }
    return lastHoverContext;
}
function refreshComponentCopyContext(){
    const context=componentCopyContext(),is3D=window.boardView?.mode()==='3d';
    const key=(is3D?'3d:':'2d:')+(context?.reference||'');
    $('copy-hover-details').disabled=!context;
    $('copy-hover-details').textContent=context?'Copy '+context.reference+' details':'Copy component details';
    $('hover-copy-context').textContent=context?(is3D?'Selected in 3D: ':'Last hovered: ')+context.reference+(is3D?' — Ctrl/Cmd+C copies component information.':' — Ctrl+C also copies while hovering.'):(is3D?'Select one component in 3D, then copy here or press Ctrl/Cmd+C.':'Hover a component, then copy here or press Ctrl+C while hovering.');
    if(key!==lastCopyTargetKey)$('hover-copy-status').textContent='';lastCopyTargetKey=key;
}
board.addEventListener('pointermove',e=>{
    componentUnderPointer=false;if(drag)return;
    const hit=e.target.closest('[data-ref]'),component=hit&&DATA.components.find(c=>c.reference===hit.dataset.ref);
    if(!component)return;componentUnderPointer=true;
    if(lastHoverContext?.reference===component.reference)return;
    lastHoverContext={reference:component.reference,text:info(component),source:'hover'};
    refreshComponentCopyContext();
});
board.addEventListener('pointerleave',()=>{componentUnderPointer=false;});
window.addEventListener('board3d-selection-changed',refreshComponentCopyContext);
window.addEventListener('board-view-mode-changed',()=>{componentUnderPointer=false;refreshComponentCopyContext();});
async function copyHoverDetails(){
    const context=componentCopyContext();if(!context)return;
    try{await writeReviewClipboard(context.text);if(componentCopyContext()?.reference===context.reference)$('hover-copy-status').textContent='Copied '+context.reference+(context.source==='hover'?' hover details.':' component details.');}
    catch(error){$('hover-copy-status').textContent='Copy failed: clipboard access was blocked.';}
}
$('copy-hover-details').onclick=copyHoverDetails;
document.addEventListener('keydown',e=>{
    if(e.defaultPrevented||e.altKey||!(e.ctrlKey||e.metaKey)||e.key.toLowerCase()!=='c')return;
    if(window.boardView?.mode()!=='3d'&&!componentUnderPointer)return;
    const target=e.target;
    if(target?.closest?.('input,textarea,select,[role="textbox"]')||target?.isContentEditable||document.activeElement?.isContentEditable||document.querySelector('dialog[open]')||window.getSelection()?.toString())return;
    if(!componentCopyContext())return;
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
    $('assign-user').textContent=count>1?`Assign ${count} to me (M)`:'Assign to me (M)';$('assign-ai').textContent=count>1?`Assign ${count} to AI (A)`:'Assign to AI (A)';$('assign-clear').textContent=count>1?`Unassign ${count} (U)`:'Unassign (U)';
    $('assign-ai').disabled=!enabled||!instructionsReady;
    $('edit-ai-instructions').disabled=!enabled||!instructionsReady||targets.some(f=>assignedTasks.get(f.id)?.owner!=='ai');
    const editable=dispositionReady&&enabled;
    $('ignore-findings').disabled=!editable||targets.every(f=>isIgnored(f.id));
    $('restore-findings').disabled=!editable||targets.every(f=>!isIgnored(f.id));
    $('edit-ignore-message').disabled=!editable||targets.some(f=>!isIgnored(f.id));
    $('ignore-findings').textContent=count>1?`Ignore selected (${count}) (I)`:'Ignore selected (I)';
    $('restore-findings').textContent=count>1?`Restore selected (${count})`:'Restore selected';
    $('finding-owner').disabled=!assignmentReady;$('export-tasks').disabled=!assignmentReady;
    const owners=new Set([...selectedFindings].map(id=>assignedTasks.get(id)?.owner||'unassigned'));
    $('assignment-state').textContent=message||(assignmentBusy?'Saving selected assignments…':!assignmentReady?'Open the hosted review to use shared assignments.':!count?'Select findings to assign them.':!enabled?'Corrected history cannot be assigned.':count+' selected · '+(owners.size===1?ownerLabel([...owners][0]):'Mixed owners'));
}
async function loadAssignments(){
    if(location.protocol!=='http:'||!FINDING_REVIEW||!FINDING_REVIEW.review_id){updateAssignmentPanel();return;}
    try{
        const response=await fetch('/api/tasks?review='+encodeURIComponent(FINDING_REVIEW.review_id),{cache:'no-store'});
        if(!response.ok)throw Error('Shared assignments unavailable');const data=await response.json();
        if(data.review_id!==FINDING_REVIEW.review_id||data.board_sha256!==FINDING_REVIEW.board_sha256)throw Error('Assignment source differs');
        dispositionReady=data.disposition_api_version===2;instructionsReady=data.instructions_api_version===1;assignmentToken=data.csrf_token;const before=JSON.stringify([...assignedTasks.values()]);assignedTasks.clear();data.tasks.forEach(t=>assignedTasks.set(t.id,t));assignmentReady=true;renderReviewHistory(data.previous_review_choices);
        if(before!==JSON.stringify(data.tasks))renderFindingList();updateAssignmentPanel();
    }catch(error){assignmentReady=false;dispositionReady=false;instructionsReady=false;updateAssignmentPanel(error.message);}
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
        await loadAssignments();assignmentBusy=false;updateAssignmentPanel((disposition==='ignored'?'Assigned to Me and saved ignore message for ':'Restored ')+data.dispositions.length+' findings.');return true;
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
const findingInstructionDialog=createReviewInstructionDialog('finding-instructions','findings');
function openFindingInstructions(editOnly=false){
 if(!assignmentReady||!instructionsReady||assignmentBusy||!selectedFindings.size)return;
 const ids=[...selectedFindings];if(ids.some(id=>findingById.get(id).status==='resolved')||(editOnly&&ids.some(id=>assignedTasks.get(id)?.owner!=='ai')))return;
 findingInstructionDialog.open({editOnly,items:ids.map(id=>{const f=findingById.get(id),t=assignedTasks.get(id);return {finding_id:id,label:findingNumbers.get(id)+' · '+f.title+' — '+findingType(f)+' · '+findingFace(f),expected_revision:t?.revision||0,expected_instruction_revision:t?.instruction_revision||0,message:t?.instruction_message||'',needs_review:t?.instruction_needs_review,ignored:isIgnored(id)}}),onSave:saveFindingInstructions});
}
async function saveFindingInstructions(request){
 assignmentBusy=true;updateAssignmentPanel('Saving AI assignment and instructions…');
 try{const response=await fetch('/api/tasks/instructions',{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':assignmentToken},body:JSON.stringify({review_id:FINDING_REVIEW.review_id,...request})});const result=await response.json();if(!response.ok)throw Error(result.error||'Could not save AI instructions');await loadAssignments();updateAssignmentPanel('Saved AI instructions for '+result.instructions.length+' findings.');return true;}
 catch(error){await loadAssignments();throw error;}finally{assignmentBusy=false;updateAssignmentPanel();}
}
$('edit-ai-instructions').onclick=()=>openFindingInstructions(true);
$('assign-user').onclick=()=>assignFinding('user');$('assign-ai').onclick=()=>openFindingInstructions(false);$('assign-clear').onclick=()=>assignFinding('unassigned');
// Reuse enabled review-action buttons so keyboard and mouse share all checks.
document.addEventListener('keydown',event=>{
    if(document.documentElement.dataset.reviewTaskContext==='components'||event.defaultPrevented||event.repeat||event.isComposing||event.ctrlKey||event.metaKey||event.altKey)return;
    const key=event.key.toLowerCase();if(!['m','a','i','u'].includes(key))return;
    const action={m:'assign-user',a:'assign-ai',i:'ignore-findings',u:'assign-clear'}[key];
    const target=event.target;
    if(target?.closest?.('input,textarea,select,[role="textbox"]')||target?.isContentEditable||document.activeElement?.isContentEditable||document.querySelector('dialog[open]'))return;
    const button=$(action);if(button.disabled)return;
    event.preventDefault();button.click();
});

if(!FINDING_REVIEW){$('export-tasks').disabled=true;}else{$('export-tasks').onclick=()=>{const data={review_id:FINDING_REVIEW.review_id,board_sha256:FINDING_REVIEW.board_sha256,tasks:[...assignedTasks.values()],exported_at:new Date().toISOString(),automatic_execution:false,manufacturing_approved:false};const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'})),a=document.createElement('a');a.href=url;a.download='board-review-tasks-'+FINDING_REVIEW.review_id.slice(0,12)+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};}
loadAssignments();setInterval(()=>{if(!document.hidden&&!assignmentBusy)loadAssignments();},10000);

// A changed CAD source does not silently inherit assignments or approvals.
function renderReviewHistory(previous){
 if(!previous)return;
 let history=$('review-choice-history');if(!history){history=document.createElement('details');history.id='review-choice-history';$('assignment-panel').append(history);}
 const open=history.open;history.replaceChildren();history.open=open;
 const heading=document.createElement('summary');heading.textContent='Previous review choices and carried assignments';history.append(heading);
 const note=document.createElement('p');note.textContent='Owners follow matched findings. Ignore decisions carry only when the finding evidence is unchanged. Other decisions remain recorded here.';history.append(note);
 const list=document.createElement('ul');for(const task of previous.tasks){const li=document.createElement('li');li.textContent=task.title+' — '+ownerLabel(task.owner)+' — '+task.current_status+(task.disposition==='ignored'?' — Previous ignore message: '+(task.ignore_message||'No message recorded'):'');if(task.instruction_message)li.textContent+=' — AI instructions: '+task.instruction_message;list.append(li);}history.append(list);
}
renderReviewHistory(FINDING_REVIEW?FINDING_REVIEW.previous_assignments:null);

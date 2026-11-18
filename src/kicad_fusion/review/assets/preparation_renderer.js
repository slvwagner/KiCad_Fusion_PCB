/* Adopted from the sibling review implementation; the working review page
   is the same platform (same DOM id contract, same DATA/FINDING_REVIEW blobs).
   Source and deltas are recorded in vendor/PROVENANCE.md. */
(()=>{
'use strict';
const DATA=JSON.parse(document.getElementById("preparation-data").textContent);
const root=document.getElementById("release-checklist"),prefix=s=>s.replace(/#([\w-]+)/g,"#prep-$1"),all=s=>root.querySelectorAll(prefix(s));const $=s=>root.querySelector(prefix(s)),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const key='d24-preparation:'+DATA.context.fingerprint;let saved={};try{saved=JSON.parse(localStorage.getItem(key)||(DATA.legacy_checklist_fingerprint?localStorage.getItem('d24-preparation:'+DATA.legacy_checklist_fingerprint):null)||'{}')}catch{}
$('#identity').textContent=DATA.context.id;
if(DATA.context.source_scope){$('#source-note').textContent=DATA.context.source_scope;$('#source-note').hidden=false;}
$('#summary').innerHTML=`<span class="pill">${DATA.summary.references} physical references</span><span class="pill">${DATA.summary.sizing_screen_references} limited sizing screens</span><span class="pill blocked">${DATA.summary.remaining_joins===null?'Routing verification pending':DATA.summary.remaining_joins+' routing joins remain'}</span><span class="pill blocked">${DATA.summary.population_conflicts.length} population conflicts</span>${DATA.summary.board_findings?`<span class="pill blocked">${DATA.summary.board_findings.body_overlaps} body overlaps · ${DATA.summary.board_findings.uncertain_overlaps} uncertain outlines</span>`:''}`;
$('#silkscreen').innerHTML=DATA.silkscreen?`<p>CAD inventory: <strong>${DATA.silkscreen.name_entries} reference-name entries</strong>, <strong>${DATA.silkscreen.value_entries} value entries</strong>, and <strong>${DATA.silkscreen.package_ink_definitions.length} package definitions with placement ink</strong>.</p><p>Keep connection/setup labels, polarity and pin-1 marks, logo and release identity. Remove routine printable component NAME/VALUE graphics at the source while preserving component metadata. Deliberate customer information may use these layers.</p><p>${DATA.silkscreen.cleanup_applied?'Cleanup is applied in the matching board and library. The all-print-layer preflight passes, including names/values25–28. Underlying component data and copper are preserved.':'No cleanup was applied. Separate names/values on25–28 depend on CAM selection; custom-offset mask preview coverage remains limited.'}</p>`:'<p>Follow the documented operator-silkscreen policy and recheck the current library.</p>';
const titles=Object.fromEntries(DATA.workflow.gates.map(g=>[g.id,g.title]));
// Product-ledger rows (source 'product_ledger') are summarised on the card and
// listed on the gate's own subpage (#gate/<id>, rendered at the end of this file).
$('#gates').innerHTML=Object.entries(titles).map(([g,title])=>{const own=DATA.checks.filter(c=>c.gate===g&&c.source!=='product_ledger'),unbuilt=DATA.checks.filter(c=>c.gate===g&&c.source==='product_ledger').length;return `<article class="card"><h3><a href="#gate/${encodeURIComponent(g)}">${g} · ${title}</a></h3>${own.map(c=>`<details><summary><span class="${c.status}">${c.status.toUpperCase()}</span> · ${esc(c.title)}</summary><p>${esc(c.finding)}</p></details>`).join('')}${unbuilt?`<p class="gate-ledger-note"><span class="not_verified">NOT_VERIFIED</span> · ${unbuilt} required feature${unbuilt===1?'':'s'} not built in this toolchain</p>`:''}<p><a class="gate-open" href="#gate/${encodeURIComponent(g)}">Open the ${esc(g)} gate page</a></p></article>`}).join('');
// Component review is maintained once in component_review.js.
$('#assembly').innerHTML=`<p>${DATA.assembly.plain_holes.length} plain holes; ${DATA.assembly.declared_feature_components.length} declared mounting/fiducial components detected. Geometry and supplier acceptance remain open.</p><ul>${DATA.assembly.required.map(s=>'<li>'+esc(s)+'</li>').join('')}</ul><p class="sub">${esc(DATA.assembly.scope)}</p>`;
$('#exports').innerHTML=DATA.exports.map(r=>`<div class="export-row"><b>${esc(r.required_file)}</b> · ${esc(r.status)}<br>${esc(r.instruction)}</div>`).join('');
const steps=['Review component power, tolerance and package work queue','Review exact parts, consolidation and dated sourcing requirements','Review remaining routing, DRC and population conflicts','Review orientation, logo/QR, models, fiducials and mounting exclusions','Review the Fusion validation and same-version export loop','Review purchasing/JLCPCB Excel, software binding and prototype test requirements'];
$('#steps').innerHTML=steps.map((s,i)=>`<label class="step"><input type="checkbox" data-step="${i}" ${saved.checks?.[i]?'checked':''}>${esc(s)}</label>`).join('');$('#reviewer').value=saved.reviewer||'';$('#notes').value=saved.notes||'';
function values(){return {checks:[...all('[data-step]')].map(c=>c.checked),reviewer:$('#reviewer').value,notes:$('#notes').value}}function persist(){try{localStorage.setItem(key,JSON.stringify(values()))}catch{}}
all('[data-step],#reviewer,#notes').forEach(n=>n.addEventListener('change',persist));
function protocol(){const v=values();if(!v.reviewer.trim())throw Error('Enter the reviewer name before downloading.');return {schema_version:1,kind:'release_preparation_protocol',purpose:'preparation_only',context:DATA.context,reviewer:v.reviewer,notes:v.notes,checks:steps.map((s,i)=>({id:'prep-'+(i+1),title:s,checked:v.checks[i]})),complete:v.checks.every(Boolean),exported_at:new Date().toISOString(),manufacturing_approved:false,release_built:false}}
function download(data,type,name){const u=URL.createObjectURL(new Blob([data],{type})),a=document.createElement('a');a.href=u;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),2000)}
$('#save-json').onclick=()=>{try{download(JSON.stringify(protocol(),null,2),'application/json',DATA.context.id+'-protocol.json');$('#message').textContent='Preparation protocol downloaded; final release approval remains separate.'}catch(e){$('#message').textContent=e.message}};
$('#save-html').onclick=()=>{try{const r=protocol();download('<!doctype html><html><meta charset="utf-8"><title>Preparation review</title><body style="font:16px system-ui;background:#101920;color:#e6eef2;padding:30px"><h1>'+esc(DATA.context.id)+'</h1><p>Preparation review only. Manufacturing approved: false.</p><p>'+esc(r.reviewer)+' · '+esc(r.exported_at)+'</p><ul>'+r.checks.map(c=>'<li>'+(c.checked?'Checked':'Pending')+' — '+esc(c.title)+'</li>').join('')+'</ul><pre style="white-space:pre-wrap">'+esc(r.notes)+'</pre><h2>Source context</h2><pre style="white-space:pre-wrap">'+esc(JSON.stringify(r.context,null,2))+'</pre></body></html>','text/html',DATA.context.id+'-protocol.html');$('#message').textContent='Readable preparation protocol downloaded.'}catch(e){$('#message').textContent=e.message}};
const RWFLOW=document.getElementById('release-workflow');if(RWFLOW)RWFLOW.innerHTML='<p><strong>'+esc(DATA.workflow.phase)+'</strong> · '+esc(DATA.workflow.next_gate||'All recorded checks passed')+' is the first open gate.</p><p>'+esc(DATA.context.source_scope||'')+'</p><p>'+DATA.workflow.gates.map(g=>'<a class="pill '+g.status+'" href="#gate/'+encodeURIComponent(g.id)+'">'+g.id+' '+g.status.toUpperCase()+'</a>').join('')+'</p>';})();
/* Gate subpages (docs/plan.md, Phase 9): one view per gate at #gate/<id>, inside
   this same file so the page still opens from file://.  Everything shown comes
   from the bound preparation data -- the gate's checks, the product-ledger
   features it carries and links into panels that already exist.  No existing
   control moves: the cards and pills link here, and "All gates" goes back. */
(()=>{
'use strict';
const DATA=JSON.parse(document.getElementById('preparation-data').textContent);
const FULL=typeof D!=='undefined'?D:null,LEDGER=FULL&&FULL.workflow&&FULL.workflow.ledger||null;
const root=document.getElementById('release-checklist');if(!root)return;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
// Panels a gate's work lives in, by ledger gate; a link is drawn only when its
// target exists on this page -- never a dead shortcut.
const PANELS={G0:[['downloads','Downloads and source files'],['kicad-review-panel','Native project']],
  G1:[['prep-component-review','Component review']],
  G2:[['board-view','Board view and findings'],['prep-assembly','Assembly preparation']],
  G3:[['prep-steps','Preparation checklist'],['work-update','Work update']],
  G4:[['prep-exports','Exports needed for the release'],['downloads','Downloads']],
  G5:[['downloads','Downloads']],G6:[],platform:[]};
const page=document.createElement('section');page.id='gate-page';page.className='gate-page';page.hidden=true;page.setAttribute('aria-live','polite');root.prepend(page);
const unmapped=LEDGER?LEDGER.unmapped||[]:[];
if(unmapped.length){const grid=document.getElementById('prep-gates');if(grid){const n=unmapped.reduce((a,g)=>a+g.features.length,0);grid.insertAdjacentHTML('beforeend',`<article class="card gate-unmapped"><h3><a href="#gate/unmapped">Not mapped to a gate of this review</a></h3><p>${unmapped.map(g=>esc(g.id)).join(', ')} · ${n} specified feature${n===1?'':'s'}</p></article>`);}}
const featureTable=rows=>rows.length?`<table class="gate-features"><thead><tr><th>ID</th><th>Requirement</th><th>Priority</th><th>Toolchain status</th></tr></thead><tbody>${[...rows].sort((a,b)=>(a.priority==='MUST'?0:1)-(b.priority==='MUST'?0:1)).map(r=>`<tr class="${r.status}"><td>${esc(r.id)}</td><td>${esc(r.statement)}</td><td>${esc(r.priority)}</td><td>${esc(r.status_text)}</td></tr>`).join('')}</tbody></table>`:'<p class="sub">No product-ledger feature is mapped to this gate.</p>';
const links=gates=>{const seen=new Set(),out=[];gates.forEach(g=>(PANELS[g]||[]).forEach(([id,label])=>{if(!seen.has(id)&&document.getElementById(id)){seen.add(id);out.push(`<a class="pill" href="#${id}">${esc(label)}</a>`)}}));return out.length?out.join(' '):'<span class="sub">No panel on this page carries this gate’s work.</span>'};
function render(id){
  if(id==='unmapped'){page.innerHTML=`<p><a href="#prep-gates">← All gates</a></p><h2>Specified features not mapped to a gate of this review</h2><p class="sub">The review policy maps none of these ledger gates; they are listed so nothing specified is silently dropped.</p>${unmapped.map(g=>`<h3>${esc(g.id)} · ${esc(g.title)}</h3>${featureTable(g.features)}`).join('')}`;return true}
  const gate=DATA.workflow.gates.find(g=>g.id===id);if(!gate)return false;
  const own=DATA.checks.filter(c=>c.gate===id&&c.source!=='product_ledger'),unbuilt=DATA.checks.filter(c=>c.gate===id&&c.source==='product_ledger');
  const ledgerGates=gate.ledger_gates||[],features=gate.features||[];
  const panelGates=ledgerGates.length?ledgerGates:(PANELS[id]?[id]:[]);
  page.innerHTML=`<p><a href="#prep-gates">← All gates</a></p>
<h2>${esc(gate.id)} · ${esc(gate.title)} <span class="pill ${esc(gate.status)}">${esc(String(gate.status).toUpperCase())}</span></h2>
<p class="sub">${LEDGER?`Judged against the product ledger in this preparation (<code>${esc(LEDGER.file)}</code>, sha256 <code>${esc(String(LEDGER.sha256).slice(0,12))}…</code>)${ledgerGates.length?'; ledger gate'+(ledgerGates.length>1?'s ':' ')+esc(ledgerGates.join(', ')):'; no ledger gate mapped'}.`:'No product ledger is bound to this review; only its own checks are shown.'}</p>
<h3>Checks for this snapshot</h3>${own.length?own.map(c=>`<details><summary><span class="${esc(c.status)}">${esc(String(c.status).toUpperCase())}</span> · ${esc(c.title)}</summary><p>${esc(c.finding)}</p></details>`).join(''):'<p class="sub">The policy declares no check for this gate.</p>'}
${unbuilt.length?`<p class="gate-ledger-note"><span class="not_verified">NOT_VERIFIED</span> · ${unbuilt.length} required feature${unbuilt.length===1?'':'s'} of this gate not built in this toolchain; the gate stays open until they are.</p>`:''}
<h3>What this gate requires</h3>${featureTable(features)}
<h3>Where the work is</h3><p>${links(panelGates)}</p>`;
  return true}
function route(){const m=location.hash.match(/^#gate\/(.+)$/);if(!m||!render(decodeURIComponent(m[1]))){page.hidden=true;return}page.hidden=false;page.scrollIntoView({block:'start'})}
window.addEventListener('hashchange',route);route();
})();
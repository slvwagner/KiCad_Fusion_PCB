/* Adopted from the sibling review implementation (same page platform, same DOM
   id contract); source and deltas are recorded in vendor/PROVENANCE.md. */
/* Conservative presentation grouping; task identities remain per reference. */
((root)=>{
 const instanceFields=new Set(['reference','side','x','y','rotation','nets','review_notes']);
 const natural=(a,b)=>String(a).localeCompare(String(b),undefined,{numeric:true});
 const issueList=row=>[...new Set((row.open_items||[row.review_notes||'']).map(s=>String(s).trim()).filter(Boolean))].sort();
 function key(row,task={}){
  const spec=Object.fromEntries(Object.keys(row).sort().filter(k=>!instanceFields.has(k)).map(k=>[k,k==='open_items'?issueList(row):row[k]]));
  if(!row.open_items)spec.open_items=issueList(row);
  return JSON.stringify([String(row.reference).replace(/[0-9].*$/,''),spec,task.owner||'unassigned',task.disposition||'active',task.ignore_message||'']);
 }
 function group(rows,taskFor=()=>({})){
  const bins=new Map();
  for(const row of rows){const id=key(row,taskFor('component-'+row.reference));if(!bins.has(id))bins.set(id,[]);bins.get(id).push(row);}
  return [...bins.values()].map(members=>{
   members.sort((a,b)=>natural(a.reference,b.reference));const first=members[0];
   return {...first,id:'component-group-'+first.reference,members,ids:members.map(r=>'component-'+r.reference),references:members.map(r=>r.reference),side:[...new Set(members.map(r=>r.side))].sort().join(' / '),review_notes:issueList(first).join('; ')};
  }).sort((a,b)=>natural(a.reference,b.reference));
 }
 const api={key,group,issueList};root.ComponentReviewGroups=api;if(typeof module!=='undefined')module.exports=api;
})(globalThis);

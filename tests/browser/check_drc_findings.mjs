// Native evidence, filters, locations, and optional actions on a disposable task store.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';

export async function checkDrcFindings({send,ev,url,folder,taskActions=false}){
 const until=async expression=>{for(let i=0;i<100;i++){if(await ev(expression))return;await new Promise(r=>setTimeout(r,100));}throw Error('Not ready: '+expression);};
 const report=await ev(`FINDING_REVIEW`),rows=(report?.findings||[]).filter(f=>f.native_drc);
 if(!rows.length)return null;
 const downloads=await ev(`[...document.querySelectorAll('a[download]')].filter(a=>/native-drc-[0-9a-f]+\\.json$/.test(a.getAttribute('href'))).map(a=>({href:a.href,sha256:a.dataset.sha256}))`);
 assert.ok(downloads.length,'native reports available');const reports=[];
 for(const download of downloads){const bytes=Buffer.from(await(await fetch(download.href)).arrayBuffer());assert.equal(createHash('sha256').update(bytes).digest('hex'),download.sha256,'actual downloadable DRC bytes');reports.push(JSON.parse(bytes));}
 const stable=x=>JSON.stringify(x,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
 const expected=reports.flatMap(raw=>['violations','unconnected_items','schematic_parity'].flatMap(k=>(raw[k]||[]).map(r=>stable([k,r])))).sort();
 assert.deepEqual(rows.map(r=>stable([r.native_drc.category,r.native_drc.record])).sort(),expected,'engine record multisets');
 assert.ok((await ev(`document.getElementById('finding-summary').textContent`)).includes(reports.reduce((n,r)=>n+(r.violations||[]).length,0)+' violations'));
 const types=[...new Set(rows.map(f=>f.native_drc.type))];
 for(const type of types){
  await ev(`document.getElementById('finding-filter').value=${JSON.stringify('native_drc:'+type)};document.getElementById('finding-filter').dispatchEvent(new Event('change'))`);
  assert.equal(await ev(`document.querySelectorAll('.finding-row').length`),rows.filter(f=>f.native_drc.type===type).length,'filter '+type);
 }
 const target=rows.find(f=>f.bounds)||rows[0],id=JSON.stringify(target.id);
 const choose=()=>ev(`document.getElementById('finding-filter').value='all';document.getElementById('finding-filter').dispatchEvent(new Event('change'));document.querySelector('[data-finding-id='+${id}+']').click()`);
 await choose();await ev(`document.getElementById('finding-zoom').click()`);
 const b=target.bounds;
 if(b){
 assert.ok(await ev(`(()=>{const x=side==='bottom'?DATA.width-${(b[0]+b[2])/2}:${(b[0]+b[2])/2},y=${(b[1]+b[3])/2};return x>=view[0]&&x<=view[0]+view[2]&&y>=view[1]&&y<=view[1]+view[3];})()`),'zoom reaches source item bounds');
 assert.ok(await ev(`document.querySelectorAll('#finding-highlight circle').length>0`),'located finding draws rings');
 }else assert.equal(await ev(`document.getElementById('finding-zoom').disabled`),true);
 const unlocated=rows.find(f=>!f.bounds);
 if(unlocated){await ev(`document.querySelector('[data-finding-id="${unlocated.id}"]').click()`);assert.equal(await ev(`document.getElementById('finding-zoom').disabled`),true);}
 if(taskActions){
  await choose();await until(`!document.getElementById('assign-user').disabled`);
  const state=()=>ev(`fetch('/api/tasks?review='+FINDING_REVIEW.review_id).then(r=>r.json()).then(s=>s.tasks.find(t=>t.id===${id}))`);
  assert.equal((await state()).owner,'unassigned','isolated database required');
  await ev(`document.getElementById('assign-user').click()`);await until(`assignedTasks.get(${id})?.owner==='user'`);
  assert.equal((await state()).owner,'user');
  await ev(`document.getElementById('ignore-findings').click();document.getElementById('ignore-message').value='Isolated browser verification';document.getElementById('ignore-confirm').click()`);
  await until(`!document.getElementById('ignore-dialog').open`);assert.equal((await state()).ignore_message,'Isolated browser verification');
  await ev(`document.documentElement.dataset.reloadPending='yes'`);await send('Page.reload');
  await until(`document.documentElement?.dataset.reloadPending!=='yes'&&document.readyState==='complete'&&typeof assignmentReady!=='undefined'&&assignmentReady`);
  await ev(`document.getElementById('finding-state').value='ignored';document.getElementById('finding-state').dispatchEvent(new Event('change'));document.querySelector('[data-finding-id='+${id}+']').click()`);
  assert.ok((await ev(`document.getElementById('finding-detail').textContent`)).includes('Isolated browser verification'));
  await ev(`document.getElementById('restore-findings').click()`);await until(`assignedTasks.get(${id})?.disposition==='active'`);
  await ev(`document.getElementById('finding-state').value='active';document.getElementById('finding-state').dispatchEvent(new Event('change'))`);await choose();
  await ev(`document.getElementById('assign-clear').click()`);await until(`assignedTasks.get(${id})?.owner==='unassigned'`);
 }
 await choose();await ev(`document.getElementById('finding-zoom').click();document.getElementById('board').scrollIntoView({block:'center'})`);
 const shot=await send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(folder,'drc-findings.png'),Buffer.from(shot.data,'base64'));
 const result={page_sha256:createHash('sha256').update(await(await fetch(url)).text()).digest('hex'),review_id:report.review_id,board_sha256:report.board_sha256,records:rows.length,types,engine_record_multisets_equal:true,download_sha256:downloads.map(d=>d.sha256),taskActions,located_navigation:!!b,unlocated_navigation_disabled:!!unlocated};
 fs.writeFileSync(path.join(folder,'drc-findings-check.json'),JSON.stringify(result,null,2));return result;
}

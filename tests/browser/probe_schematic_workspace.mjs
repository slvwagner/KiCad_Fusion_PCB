// Workspace-specific checks, called by probe_schematic_review.mjs.
// --task-actions is ONLY for a server with an isolated, disposable task database.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

export async function probeWorkspace({ev,until,reload,send,folder,taskActions}){
 const checks=[];
 await until(`!document.getElementById('sw-export').disabled`);
 assert.equal(await ev(`document.querySelectorAll('#sw-findings [aria-selected=true]').length`),0,'workspace startup selects no findings');
 await ev(`new Promise(resolve=>requestAnimationFrame(()=>{window.scrollTo(0,0);requestAnimationFrame(resolve);})).then(()=>true)`);
 const geometry=await ev(`(()=>{const rect=id=>{const r=document.getElementById(id).getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,right:r.right};};return {left:rect('display-sidebar'),canvas:rect('board-column'),right:rect('findings-sidebar')};})()`);
 assert.ok(geometry.left.right<geometry.canvas.x&&geometry.canvas.right<geometry.right.x,'three separate columns');
 assert.ok(Math.abs(geometry.left.y-geometry.canvas.y)<2&&Math.abs(geometry.right.y-geometry.canvas.y)<2,'panels align: '+JSON.stringify(geometry));
 assert.ok(geometry.canvas.width>=320);
 const width=geometry.left.width;
 await ev(`document.getElementById('review-resize-left').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}))`);
 assert.equal(await ev(`document.getElementById('display-sidebar').getBoundingClientRect().width`),width+10);
 await reload();
 assert.equal(await ev(`document.getElementById('display-sidebar').getBoundingClientRect().width`),width+10);
 await ev(`document.getElementById('review-resize-left').dispatchEvent(new MouseEvent('dblclick'))`);
 await ev(`document.getElementById('sw-display-toggle').click()`);
 assert.equal(await ev(`document.getElementById('display-sidebar').hidden`),true);
 await ev(`document.getElementById('sw-display-toggle').click()`);
 checks.push('three aligned panels','sidebar resize and persistence','display panel toggle');
 const findings=await ev(`SCHEMATIC_WORKSPACE.report.findings`);
 assert.equal(await ev(`document.querySelectorAll('#sw-findings button').length`),findings.length);
 await ev(`document.getElementById('sw-severity').value='error';document.getElementById('sw-severity').dispatchEvent(new Event('change'))`);
 assert.equal(await ev(`document.querySelectorAll('#sw-findings button').length`),findings.filter(f=>f.severity==='error').length);
 await ev(`document.getElementById('sw-select-all').click()`);
 assert.equal(await ev(`document.querySelectorAll('#sw-findings [aria-selected=true]').length`),findings.filter(f=>f.severity==='error').length);
 await reload();await until(`!document.getElementById('sw-export').disabled`);
 assert.equal(await ev(`document.querySelectorAll('#sw-findings [aria-selected=true]').length`),0,'workspace reload after Select all starts empty');
 await ev(`document.getElementById('sw-clear').click();document.getElementById('sw-reset').click()`);
 if(findings.length>=3){
  await ev(`(()=>{document.querySelectorAll('#sw-findings button')[0].click();document.querySelectorAll('#sw-findings button')[2].dispatchEvent(new MouseEvent('click',{shiftKey:true,bubbles:true}));})()`);
  assert.equal(await ev(`document.querySelectorAll('#sw-findings [aria-selected=true]').length`),3);
  await ev(`document.querySelectorAll('#sw-findings button')[1].dispatchEvent(new MouseEvent('click',{ctrlKey:true,bubbles:true}))`);
  assert.equal(await ev(`document.querySelectorAll('#sw-findings [aria-selected=true]').length`),2);
  await ev(`document.getElementById('sw-clear').click()`);
  checks.push('Shift range and Ctrl selection');
 }
 const target=findings.find(f=>f.locations.length);assert.ok(target,'bound component locations');
 const choose=()=>ev(`document.querySelector('[data-finding-id="${target.id}"]').click()`);
 await choose();
 assert.equal(await ev(`schematicView.sheet()`),target.locations[0].sheet);
 assert.ok((await ev(`document.getElementById('sw-detail').textContent`)).includes('component anchor'));
 assert.equal(await ev(`document.querySelectorAll('[data-issue-markers] circle').length`),target.locations.length);
 await ev(`document.getElementById('sw-issues').click()`);
 assert.equal(await ev(`getComputedStyle(document.querySelector('[data-issue-markers]')).display`),'none');
 await ev(`document.getElementById('sw-issues').click()`);
 checks.push('empty finding selection on startup and reload','severity filter and multiselect','ERC component navigation','finding marker visibility');
 if(taskActions){
  const task=()=>ev(`fetch('/api/tasks?review='+SCHEMATIC_WORKSPACE.report.review_id).then(r=>r.json()).then(s=>s.tasks.find(t=>t.id==='${target.id}'))`);
  const saved=()=>until(`document.getElementById('sw-task-status').textContent==='Saved to review history.'&&!document.getElementById('sw-export').disabled`);
  assert.equal((await task()).owner,'unassigned','test requires fresh isolated task store');
  await ev(`document.getElementById('sw-assign-user').click()`);await saved();assert.equal((await task()).owner,'user');
  await ev(`document.getElementById('sw-assign-ai').click();document.getElementById('sw-ai-message').value='Check this component against the source';document.getElementById('sw-ai-message').dispatchEvent(new Event('input'));document.getElementById('sw-ai-save').click()`);
  await saved();await until(`!document.getElementById('sw-ai-dialog').open`);assert.equal((await task()).owner,'ai');
  assert.equal((await task()).instruction_message,'Check this component against the source');
  await ev(`document.getElementById('sw-ignore').click();document.getElementById('sw-ignore-message').value='Browser verification only';document.getElementById('sw-ignore-save').click()`);
  await saved();await until(`!document.getElementById('sw-ignore-dialog').open`);assert.equal((await task()).disposition,'ignored');
  await reload();await until(`!document.getElementById('sw-export').disabled`);
  await ev(`document.getElementById('sw-state').value='ignored';document.getElementById('sw-state').dispatchEvent(new Event('change'))`);await choose();
  assert.ok((await ev(`document.getElementById('sw-detail').textContent`)).includes('Browser verification only'));
  await ev(`document.getElementById('sw-restore').click()`);await saved();assert.equal((await task()).disposition,'active');
  await ev(`document.getElementById('sw-reset').click()`);await choose();
  await ev(`document.getElementById('sw-unassign').click()`);await saved();assert.equal((await task()).owner,'unassigned');
  await ev(`document.getElementById('sw-export').click()`);
  const id=await ev(`SCHEMATIC_WORKSPACE.report.review_id`),file=path.join(folder,'schematic-tasks-'+id.slice(0,12)+'.json');
  for(let n=0;n<100&&!fs.existsSync(file);n++)await new Promise(r=>setTimeout(r,50));
  const exported=JSON.parse(fs.readFileSync(file,'utf8'));assert.equal(exported.review_id,id);assert.ok(!('csrf_token' in exported));
  checks.push('assignment and AI instructions saved','Ignore reason persists across reload','Restore and Unassign saved','task export identity');
 }
 await ev(`document.getElementById('sw-reset').click();document.getElementById('sw-clear').click();document.getElementById('sch-fit').click();window.scrollTo(0,0)`);
 const shot=await send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(folder,'workspace-layout.png'),Buffer.from(shot.data,'base64'));
 await send('Emulation.setDeviceMetricsOverride',{width:900,height:900,deviceScaleFactor:1,mobile:false});
 assert.equal(await ev(`getComputedStyle(document.getElementById('sch-workspace')).display`),'block');
 assert.equal(await ev(`getComputedStyle(document.getElementById('review-resize-left')).display`),'none');
 await send('Emulation.clearDeviceMetricsOverride');checks.push('narrow-screen stacked panels');
 fs.writeFileSync(path.join(folder,'workspace-check.json'),JSON.stringify({status:'passed',taskActions,geometry,checks},null,2));
}

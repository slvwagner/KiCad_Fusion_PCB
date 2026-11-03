/* Submitted review communication is durable; viewing preferences and cancelled drafts are not. */
(()=>{'use strict';
const cfg=window.REVIEW_CHECKLIST_CONFIG,root=document.getElementById('release-checklist');
if(!cfg||!root)return;
const checks=[...root.querySelectorAll('[data-step]')],reviewer=root.querySelector('#prep-reviewer'),notes=root.querySelector('#prep-notes');
if(!checks.length||!reviewer||!notes)throw Error('Checklist controls changed; update synchronization coverage');
const localKey='d24-preparation:'+cfg.fingerprint,baseKey='review-checklist-base:'+cfg.key;
const values=()=>({checks:checks.map(c=>c.checked),reviewer:reviewer.value,notes:notes.value});
const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b),blank={checks:checks.map(()=>false),reviewer:'',notes:''};
const readLocal=k=>{try{return JSON.parse(localStorage.getItem(k)||'null')}catch{return null}};
const writeLocal=(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v))}catch{}};
const status=document.createElement('p');status.id='review-checklist-status';status.role='status';status.setAttribute('aria-live','polite');
const controls=document.createElement('div');controls.className='toolbar';controls.append(status);
const button=(text,action)=>{const b=document.createElement('button');b.type='button';b.textContent=text;b.addEventListener('click',action);controls.append(b);return b};
let base=null,token=null,busy=false,blocked=false,timer,editedLocally=false;
const say=text=>{status.textContent=text};
const stash=()=>writeLocal(localKey,values());
const render=v=>{checks.forEach((c,i)=>c.checked=v.checks[i]);reviewer.value=v.reviewer;notes.value=v.notes;stash()};
const remember=r=>{base=r;writeLocal(baseKey,{revision:r.revision,value:r.value})};
const changed=(a,b)=>Object.fromEntries(Object.keys(a).filter(k=>!equal(a[k],b[k])).map(k=>[k,a[k]]));
// Three-way merge independent edits; conflicting text remains a local draft.
function merge(old,local,remote){const next={};for(const key of ['reviewer','notes','checks']){
 if(key==='checks'){next.checks=[];for(let i=0;i<local.checks.length;i++){const a=old.checks[i],b=local.checks[i],c=remote.checks[i];if(b!==a&&c!==a&&b!==c)return null;next.checks.push(b!==a?b:c)}}
 else{if(local[key]!==old[key]&&remote[key]!==old[key]&&local[key]!==remote[key])return null;next[key]=local[key]!==old[key]?local[key]:remote[key]}
}return next}
function conflict(remote){base=remote;blocked=true;useSaved.hidden=useMine.hidden=false;say('Another saved review differs. Your draft is kept here. Choose which version to keep.');}
const retry=button('Retry saving',()=>{blocked=false;initialize()});retry.hidden=true;
const useSaved=button('Use saved review',()=>{render(base.value);remember(base);blocked=false;useSaved.hidden=useMine.hidden=true;say('Saved review loaded.');});useSaved.hidden=true;
const useMine=button('Save my draft',()=>{blocked=false;useSaved.hidden=useMine.hidden=true;save()});useMine.hidden=true;
notes.after(controls);
async function initialize(){if(busy)return;busy=true;retry.hidden=true;say('Loading saved review…');
 try{const response=await fetch('/api/review-checklist',{cache:'no-store'});if(!response.ok)throw Error('Review service unavailable');const remote=await response.json();
 if(remote.key!==cfg.key)throw Error('CAD or checklist changed. Reload the current review; your local draft is retained.');
 token=remote.csrf_token;const local=values(),prior=readLocal(baseKey);
 if(equal(local,remote.value)||(!prior&&!readLocal(localKey)&&equal(local,blank))||(prior&&equal(local,prior.value))){render(remote.value);remember(remote);blocked=false}
 else if(remote.revision===0){remember(remote);blocked=false}
 else if(prior){const combined=merge(prior.value,local,remote.value);if(combined){render(combined);remember(remote);blocked=false}else conflict(remote)}
 else conflict(remote);
 }catch(e){blocked=true;say('Not saved to server: '+e.message);retry.hidden=false}
 finally{busy=false}if(!blocked)save();}
async function save(){clearTimeout(timer);stash();if(busy||blocked||!base)return;const sent=values(),patch=changed(sent,base.value);
 if(!Object.keys(patch).length){say('Saved to review history.');return}busy=true;say('Saving review changes…');
 try{const response=await fetch('/api/review-checklist',{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':token},body:JSON.stringify({key:cfg.key,expected_revision:base.revision,changes:patch})});
 const result=await response.json();if(response.status===409){const combined=merge(base.value,values(),result.current.value);if(combined){render(combined);remember(result.current)}else conflict(result.current)}
 else if(!response.ok)throw Error(result.error||'Review service unavailable');
 else{remember(result);retry.hidden=true;say('Saved to review history.');}
 }catch(e){blocked=true;say('Not saved to server; local draft retained: '+e.message);retry.hidden=false}
 finally{busy=false}if(!blocked&&!equal(values(),base.value))save();}
const edited=()=>{editedLocally=true;stash();if(!blocked)say('Changes pending…');clearTimeout(timer);timer=setTimeout(save,450)};
for(const c of checks)c.addEventListener('change',edited);reviewer.addEventListener('input',edited);notes.addEventListener('input',edited);
window.addEventListener('beforeunload',event=>{if(base?!equal(values(),base.value):editedLocally){event.preventDefault();event.returnValue='Review changes have not been saved yet.'}});
// Display history on demand; do not replace or mutate reviewer choices.
const history=document.createElement('details');history.id='review-activity';const summary=document.createElement('summary');summary.textContent='Saved review activity';history.append(summary);
const refresh=document.createElement('button');refresh.type='button';refresh.textContent='Refresh activity';history.append(refresh);const list=document.createElement('ol');history.append(list);controls.after(history);
async function activity(){try{const response=await fetch('/api/review-activity',{cache:'no-store'});if(!response.ok)throw Error('Review service unavailable');const data=await response.json();list.replaceChildren();for(const e of [...data.events].reverse()){
 const item=document.createElement('li'),d=e.data;let detail=d.message??d.owner;
 if(d.payload)detail=JSON.stringify(d.payload.after||d.payload.data||d.payload);
 item.textContent=e.at+' · '+e.section+' · '+e.kind+' · '+(e.number?'#'+e.number+' ':'')+e.title+' · '+(detail||'');item.style.whiteSpace='pre-wrap';list.append(item);
 }if(!data.events.length){const item=document.createElement('li');item.textContent='No saved activity yet.';list.append(item)}}catch(e){list.textContent=e.message}}
refresh.addEventListener('click',activity);history.addEventListener('toggle',()=>{if(history.open)activity()});
if(location.protocol==='http:'||location.protocol==='https:')initialize();else{blocked=true;say('Local draft only. Open the hosted review to save communication for the agent.');}
})();

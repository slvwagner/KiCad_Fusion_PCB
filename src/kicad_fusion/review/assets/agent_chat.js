/* One provider selector, independent server-owned conversations. No HTML from chat:
   replies are drawn as DOM nodes with textContent (a small markdown subset), so markup
   in a reply stays the characters it was written as. */
(()=>{
 'use strict';
 const el=id=>document.getElementById(id),panel=el('wb-chat');if(!panel)return;
 const select=el('wb-chat-provider'),input=el('wb-chat-message'),send=el('wb-chat-send'),stop=el('wb-chat-stop'),fresh=el('wb-chat-new'),status=el('wb-chat-status'),history=el('wb-chat-history');
 const attach=el('wb-chat-attach'),fileInput=el('wb-chat-file'),selectionButton=el('wb-chat-selection'),attachments=el('wb-chat-attachments');
 const enqueue=el('wb-chat-enqueue'),queueBox=el('wb-chat-queue');
 const page=decodeURIComponent(location.pathname).replace(/^\//,'');
 let token='',pageHash='',providers=[],busy=false,stale=false,lastHistory='',requestPending=false,initialized=false;
 select.disabled=true;
 const drafts=new Map(),imageDrafts=new Map();let selected=select.value,uploading=0;
 const draftImages=provider=>imageDrafts.get(provider)||[];
 function controls(){const available=providers.some(p=>p.id===select.value);send.disabled=!available||stale||requestPending||uploading>0;
  // while the agent works a message can wait in its queue, or go now (the current turn stops first)
  send.textContent=busy?'Send now':'Send';send.title=busy?'Stop the current turn and send this message next':'';
  if(enqueue){enqueue.hidden=!busy;enqueue.disabled=send.disabled;}stop.disabled=!available||!busy||stale;fresh.disabled=!available||busy||stale||requestPending;input.disabled=!available||stale||requestPending;
  select.disabled=!initialized||requestPending||stale;
  if(attach)attach.disabled=!available||stale;if(selectionButton)selectionButton.disabled=!available||stale;}
 const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;};
 // Safe inline formatting: never insert model-provided HTML.
 function inline(target,text){
  const parts=String(text).split(/(`[^`]+`|\*\*[^*]+\*\*|\*[^*\n]+\*|\[[^\]\n]+\]\(https?:\/\/[^\s)]+\))/);
  for(const part of parts){
   if(!part)continue;
   if(part.length>2&&part.startsWith('`')&&part.endsWith('`'))target.append(node('code',part.slice(1,-1)));
   else if(part.length>4&&part.startsWith('**')&&part.endsWith('**'))target.append(node('b',part.slice(2,-2)));
   else if(part.startsWith('*')&&part.endsWith('*'))target.append(node('em',part.slice(1,-1)));
   else if(/^\[.*\]\(https?:\/\//.test(part)){const match=/^\[(.*)\]\((.*)\)$/.exec(part);const link=node('a',match[1]);link.href=match[2];link.target='_blank';link.rel='noopener noreferrer';target.append(link);}
   else target.append(document.createTextNode(part));
  }
 }
 function markdown(text){
  const box=node('div',null,'wb-chat-md'),lines=String(text).split('\n');let list=null,para=null;
  const close=()=>{list=null;para=null;};
  for(let i=0;i<lines.length;i++){
   const line=lines[i],fence=/^\s*(```|~~~)/.exec(line);
   if(fence){close();const code=[];i++;while(i<lines.length&&!lines[i].trim().startsWith(fence[1])){code.push(lines[i]);i++;}box.append(node('pre',code.join('\n')));continue;}
   const head=/^\s{0,3}(#{1,6})\s+(.*)$/.exec(line);
   if(head){close();const h=node('div',null,'wb-chat-h');inline(h,head[2]);box.append(h);continue;}
   const cells=s=>s.trim().replace(/^\||\|$/g,'').split('|').map(x=>x.trim());
   if(line.includes('|')&&i+1<lines.length&&/^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(lines[i+1])){
    close();const wrap=node('div',null,'wb-chat-table'),table=node('table'),header=node('tr');for(const value of cells(line)){const cell=node('th');inline(cell,value);header.append(cell);}table.append(header);i++;
    while(i+1<lines.length&&lines[i+1].includes('|')&&lines[i+1].trim()){const row=node('tr');for(const value of cells(lines[++i])){const cell=node('td');inline(cell,value);row.append(cell);}table.append(row);}wrap.append(table);box.append(wrap);continue;
   }
   if(/^>\s?/.test(line)){close();const quote=node('blockquote');inline(quote,line.replace(/^>\s?/,''));box.append(quote);continue;}
   const item=/^\s*(?:[-*]|\d+[.)])\s+(.*)$/.exec(line);
   if(item){para=null;const tag=/^\s*\d/.test(line)?'ol':'ul';if(!list||list.tagName.toLowerCase()!==tag){list=node(tag);box.append(list);}const li=node('li');inline(li,item[1]);list.append(li);continue;}
   if(!line.trim()){close();continue;}
   list=null;if(!para){para=node('p');box.append(para);}else para.append(document.createElement('br'));inline(para,line);
  }
  return box;
 }
 function permissionCard(request){
  const card=node('div',null,'wb-chat-permission');card.setAttribute('role','alert');
  card.append(node('strong','Permission requested'),node('div',request.summary||request.tool_name,'wb-chat-perm-what'));
  if(request.reason)card.append(node('div',request.reason,'wb-chat-perm-why'));
  const row=node('div',null,'wb-chat-actions');
  const answer=(decision,suggestion)=>action('permission',{request_id:request.request_id,decision,...(suggestion==null?{}:{suggestion})});
  const allow=node('button','Allow once');allow.type='button';allow.onclick=()=>answer('allow_once');
  const deny=node('button','Deny');deny.type='button';deny.onclick=()=>answer('deny');
  row.append(allow);
  if((request.always||[]).length){const b=node('button','Always allow in this project');b.type='button';b.title='Keeps '+request.always.join(', ')+' in the project; not asked again';b.onclick=()=>answer('allow_project');row.append(b);
   card.append(node('div','Always allow keeps: '+request.always.join(', '),'wb-chat-perm-why'));}
  row.append(deny);
  card.append(row);return card;
 }
 function render(conversation){
  busy=conversation.state==='working';controls();
  const waiting=(conversation.pending||[]).length;
  status.textContent=conversation.error||`${conversation.title}: ${waiting?'waiting for your permission':conversation.state} · ${conversation.sandbox}`;
  const modeLabel=el('wb-chat-mode-label'),modeSelect=el('wb-chat-mode'),modes=conversation.modes||{};
  if(modeLabel&&modeSelect){modeLabel.hidden=!Object.keys(modes).length;
   const want=Object.entries(modes).map(([k,v])=>k+'='+v).join('|');
   if(modeSelect.dataset.options!==want){modeSelect.replaceChildren(...Object.entries(modes).map(([k,v])=>new Option(v,k)));modeSelect.dataset.options=want;}
   if(document.activeElement!==modeSelect&&conversation.mode)modeSelect.value=conversation.mode;}
  drawQueue(conversation);
  const signature=JSON.stringify([conversation.messages,conversation.partial,conversation.pending]);
  if(signature===lastHistory)return;lastHistory=signature;
  const pinned=history.scrollHeight-history.scrollTop-history.clientHeight<60;
  const fragment=document.createDocumentFragment();
  for(const message of conversation.messages){
   const row=node('div',null,'wb-chat-message');row.dataset.role=message.role;
   row.append(node('strong',message.role==='user'?'You':message.role==='assistant'?conversation.title:'Activity'));
   row.append(message.role==='assistant'?markdown(message.text):node('div',message.text));
   for(const image of message.images||[])row.append(node('div','Screenshot: '+image.path.split(/[\\/]/).pop(),'wb-chat-attached'));
   fragment.append(row);
  }
  if(conversation.partial){const row=node('div',null,'wb-chat-message wb-chat-streaming');row.dataset.role='assistant';row.append(node('strong',conversation.title+' (writing…)'),markdown(conversation.partial));fragment.append(row);}
  for(const request of conversation.pending||[])fragment.append(permissionCard(request));
  history.replaceChildren(fragment);if(pinned||waiting)history.scrollTop=history.scrollHeight;
 }
 async function read(){
  const provider=select.value;
  try{
   const response=await fetch('/api/agent-chat?'+new URLSearchParams(initialized?{page,provider}:{page}));
   if(!response.ok)throw Error(response.status===409?'Review changed. Reload before sending.':'Chat service unavailable ('+response.status+')');
   const data=await response.json();if(select.value!==provider)return;
   if(pageHash&&pageHash!==data.page_sha256){stale=true;throw Error('Review changed. Reload before sending.');}
   token=data.csrf_token;pageHash=data.page_sha256;providers=data.providers;
   for(const p of providers){let option=[...select.options].find(o=>o.value===p.id);if(!option){option=new Option(p.title,p.id);select.add(option);}option.disabled=false;option.textContent=p.title;}
   for(const option of select.options){if(!providers.some(p=>p.id===option.value)){option.disabled=true;option.textContent=option.dataset.title+' (not connected)';}}
   if(!initialized&&providers.length){
    initialized=true;select.disabled=false;
    select.value=providers.some(p=>p.id===data.selected_provider)?data.selected_provider:providers[0].id;
    selected=select.value;return read();
   }
   if(data.conversation)render(data.conversation);else{status.textContent=data.reason||'This provider is not connected';controls();}
  }catch(error){if(select.value===provider){status.textContent=error.message;send.disabled=true;stop.disabled=true;fresh.disabled=true;}}
 }
 async function post(kind,data){
  const response=await fetch('/api/agent-chat/'+kind,{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':token},body:JSON.stringify(data)});
  const text=await response.text();let result;try{result=JSON.parse(text);}catch{result={error:text};}
  if(!response.ok)throw Error(result.error||'Chat request failed');
  return result;
 }
 async function action(kind,extra,delivery){
  const provider=select.value;requestPending=true;controls();
  try{
   const data={provider,page,page_sha256:pageHash};
   if(kind==='send'){data.message=extra;data.images=draftImages(provider).map(({path,sha256})=>({path,sha256}));if(delivery)data.delivery=delivery;}else if(extra&&typeof extra==='object')Object.assign(data,extra);
   const result=await post(kind,data);
   if(kind==='send'){drafts.set(provider,'');for(const image of draftImages(provider))URL.revokeObjectURL(image.preview);imageDrafts.delete(provider);if(select.value===provider){input.value='';drawAttachments();}}
   if(select.value===provider)render(result);
  }catch(error){status.textContent=error.message;}
  finally{requestPending=false;controls();}
 }
 function drawQueue(conversation){
  if(!queueBox)return;const items=conversation.queue||[];
  const signature=JSON.stringify([items,conversation.queue_paused]);if(queueBox.dataset.signature===signature)return;queueBox.dataset.signature=signature;
  queueBox.hidden=!items.length;queueBox.replaceChildren();if(!items.length)return;
  const head=node('div',null,'wb-chat-queue-head');
  head.append(node('strong',items.length+' queued'+(conversation.queue_paused?' · paused after Stop':' · sent when the current turn ends')));
  if(conversation.queue_paused){const run=node('button','Run queue');run.type='button';run.onclick=()=>action('queue-run');head.append(run);}
  queueBox.append(head);
  items.forEach((item,index)=>{const row=node('div',null,'wb-chat-queued');
   row.append(node('span',(index+1)+'. '+(item.first?'next: ':'')+item.text.slice(0,240)+(item.text.length>240?'…':''),'wb-chat-queued-text'));
   if((item.images||[]).length)row.append(node('span',' ('+item.images.length+' screenshot'+(item.images.length>1?'s':'')+')'));
   const remove=node('button','Remove');remove.type='button';remove.title='Take this message out of the queue';remove.onclick=()=>action('queue-remove',{id:item.id});
   row.append(remove);queueBox.append(row);});
 }
 function drawAttachments(){
  if(!attachments)return;attachments.replaceChildren();
  for(const image of draftImages(select.value)){const card=node('div',null,'wb-chat-image');const preview=node('img');preview.src=image.preview;preview.alt=image.name;const remove=node('button','Remove '+image.name);remove.type='button';remove.onclick=()=>{imageDrafts.set(select.value,draftImages(select.value).filter(x=>x!==image));URL.revokeObjectURL(image.preview);drawAttachments();};card.append(preview,remove);attachments.append(card);}
 }
 // Keep drafts scoped to the provider captured before asynchronous upload starts.
 async function upload(files){
  const provider=select.value;if(input.disabled||stale||!token)return;
  uploading++;controls();
  try{
  for(const file of files){
   if(file.type.startsWith('image/')&&draftImages(provider).length>=4){status.textContent='Attach at most four screenshots per message';continue;}
   if(file.size>8*1024*1024){status.textContent=file.name+': larger than 8 MB, not sent';continue;}
   status.textContent='Saving '+file.name+'…';
   try{
    const bytes=new Uint8Array(await file.arrayBuffer());let binary='';
    for(let i=0;i<bytes.length;i+=0x8000)binary+=String.fromCharCode.apply(null,bytes.subarray(i,i+0x8000));
    const result=await post('upload',{provider,page,page_sha256:pageHash,name:file.name,data:btoa(binary)});
    if(result.mime){
     if(draftImages(provider).length>=4){status.textContent='Attach at most four screenshots per message';continue;}
     imageDrafts.set(provider,[...draftImages(provider),{...result,name:file.name,preview:URL.createObjectURL(file)}]);
     if(select.value===provider)drawAttachments();
    }else{
     const line=`Attached: ${result.path} (sha256 ${result.sha256}, ${result.size} bytes)`;
     const text=select.value===provider?input.value:(drafts.get(provider)||'');drafts.set(provider,(text.trim()?text.replace(/\s+$/,'')+'\n':'')+line);
     if(select.value===provider)input.value=drafts.get(provider);
    }
    status.textContent=file.name+' saved in the project inbox';
   }catch(error){status.textContent=file.name+': '+error.message;}
  }
  }finally{uploading--;controls();}
 }
 if(attach&&fileInput){attach.onclick=()=>fileInput.click();fileInput.onchange=()=>{upload([...fileInput.files]);fileInput.value='';};}
 panel.addEventListener('paste',event=>{const files=[...(event.clipboardData?.items||[])].filter(item=>item.kind==='file'&&item.type.startsWith('image/')).map(item=>item.getAsFile()).filter(Boolean);if(files.length){event.preventDefault();upload(files);}});
 for(const target of [history,input]){
  target.addEventListener('dragover',e=>{if(e.dataTransfer?.types?.includes('Files')){e.preventDefault();panel.classList.add('wb-chat-drop');}});
  target.addEventListener('dragleave',()=>panel.classList.remove('wb-chat-drop'));
  target.addEventListener('drop',e=>{panel.classList.remove('wb-chat-drop');if(e.dataTransfer?.files?.length){e.preventDefault();upload([...e.dataTransfer.files]);}});
 }
 // Send selection: the item selected on the page, as a compact reference.
 function selectionText(){
  const parts=[];const chip=el('wb-selected-chip');
  if(chip&&!chip.hidden&&chip.textContent.trim())parts.push(chip.textContent.trim());
  try{const refs=window.reviewComponentSelection?.references?.();if(refs&&refs.length)parts.push('components '+[...refs].join(', '));}catch{}
  const title=el('wb-inspector-selection')?.querySelector('.wb-inspector-title');
  if(title&&!parts.length)parts.push(title.textContent.trim());
  return parts.join(' · ');
 }
 if(selectionButton)selectionButton.onclick=()=>{const text=selectionText();if(!text){status.textContent='Nothing is selected on the page';return;}
  input.value=(input.value.trim()?input.value.replace(/\s+$/,'')+'\n':'')+'[Selected on the page: '+text+']';input.focus();};
 const hasDraft=()=>input.value.trim()||draftImages(select.value).length;
 // Send: at once when the agent is idle; while it works, "Send now" stops the turn and sends next
 el('wb-chat-form').onsubmit=event=>{event.preventDefault();if(hasDraft()&&!send.disabled)action('send',input.value,busy?'now':null);};
 if(enqueue)enqueue.onclick=()=>{if(hasDraft()&&!enqueue.disabled)action('send',input.value,'queue');};
 // Ctrl/Cmd+Enter sends when idle and queues while the agent works
 input.onkeydown=event=>{if(event.key==='Enter'&&(event.ctrlKey||event.metaKey)){event.preventDefault();if(busy&&enqueue)enqueue.click();else el('wb-chat-form').requestSubmit();}};
 select.onchange=()=>{drafts.set(selected,input.value);selected=select.value;input.value=drafts.get(selected)||'';drawAttachments();lastHistory='';history.replaceChildren();busy=false;status.textContent='Connecting…';controls();action('select');};
 const modeSelect=el('wb-chat-mode');if(modeSelect)modeSelect.onchange=()=>action('mode',{mode:modeSelect.value});
 stop.onclick=()=>action('stop');fresh.onclick=()=>action('new');
 el('wb-chat-toggle').onclick=()=>{const app=panel.closest('.wb-app')||document.body,open=app.dataset.chatOpen!=='true';app.dataset.chatOpen=String(open);el('wb-chat-toggle').textContent=open?'Close chat':'Chat';el('wb-chat-toggle').setAttribute('aria-expanded',String(open));};
 // faster while a turn runs, so text and permission requests appear promptly
 let timer=null;const schedule=()=>{clearTimeout(timer);timer=setTimeout(async()=>{if(!requestPending&&!stale)await read();schedule();},busy?600:1500);};
 read();schedule();
})();

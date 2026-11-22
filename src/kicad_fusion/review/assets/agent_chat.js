/* One provider selector, independent server-owned conversations. No HTML from chat:
   replies are drawn as DOM nodes with textContent (a small markdown subset), so markup
   in a reply stays the characters it was written as. */
(()=>{
 'use strict';
 const el=id=>document.getElementById(id),panel=el('wb-chat');if(!panel)return;
 const select=el('wb-chat-provider'),input=el('wb-chat-message'),send=el('wb-chat-send'),stop=el('wb-chat-stop'),fresh=el('wb-chat-new'),status=el('wb-chat-status'),history=el('wb-chat-history');
 const attach=el('wb-chat-attach'),fileInput=el('wb-chat-file'),selectionButton=el('wb-chat-selection'),attachments=el('wb-chat-attachments');
 const page=decodeURIComponent(location.pathname).replace(/^\//,'');
 let token='',pageHash='',providers=[],busy=false,stale=false,lastHistory='',requestPending=false;
 const drafts=new Map();let selected=select.value;
 function controls(){const available=providers.some(p=>p.id===select.value);send.disabled=!available||busy||stale||requestPending;stop.disabled=!available||!busy||stale;fresh.disabled=!available||busy||stale||requestPending;input.disabled=!available||stale;
  if(attach)attach.disabled=!available||stale;if(selectionButton)selectionButton.disabled=!available||stale;}
 const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;};
 // inline: `code` and **bold**; everything else is text
 function inline(target,text){
  const parts=String(text).split(/(`[^`]+`|\*\*[^*]+\*\*)/);
  for(const part of parts){
   if(!part)continue;
   if(part.length>2&&part.startsWith('`')&&part.endsWith('`'))target.append(node('code',part.slice(1,-1)));
   else if(part.length>4&&part.startsWith('**')&&part.endsWith('**'))target.append(node('b',part.slice(2,-2)));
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
   const item=/^\s*(?:[-*]|\d+[.)])\s+(.*)$/.exec(line);
   if(item){para=null;if(!list){list=node(/^\s*\d/.test(line)?'ol':'ul');box.append(list);}const li=node('li');inline(li,item[1]);list.append(li);continue;}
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
  row.append(allow,deny);
  (request.suggestions||[]).forEach((s,index)=>{const b=node('button',s.label+(s.where?' · '+s.where:''));b.type='button';b.onclick=()=>answer('allow_always',index);row.append(b);});
  card.append(row);return card;
 }
 function render(conversation){
  busy=conversation.state==='working';controls();
  const waiting=(conversation.pending||[]).length;
  status.textContent=conversation.error||`${conversation.title}: ${waiting?'waiting for your permission':conversation.state} · ${conversation.sandbox}`;
  const signature=JSON.stringify([conversation.messages,conversation.partial,conversation.pending]);
  if(signature===lastHistory)return;lastHistory=signature;
  const pinned=history.scrollHeight-history.scrollTop-history.clientHeight<60;
  const fragment=document.createDocumentFragment();
  for(const message of conversation.messages){
   const row=node('div',null,'wb-chat-message');row.dataset.role=message.role;
   row.append(node('strong',message.role==='user'?'You':message.role==='assistant'?conversation.title:'Activity'));
   row.append(message.role==='assistant'?markdown(message.text):node('div',message.text));fragment.append(row);
  }
  if(conversation.partial){const row=node('div',null,'wb-chat-message wb-chat-streaming');row.dataset.role='assistant';row.append(node('strong',conversation.title+' (writing…)'),markdown(conversation.partial));fragment.append(row);}
  for(const request of conversation.pending||[])fragment.append(permissionCard(request));
  history.replaceChildren(fragment);if(pinned||waiting)history.scrollTop=history.scrollHeight;
 }
 async function read(){
  const provider=select.value;
  try{
   const response=await fetch('/api/agent-chat?'+new URLSearchParams({page,provider}));
   if(!response.ok)throw Error(response.status===409?'Review changed. Reload before sending.':'Chat service unavailable ('+response.status+')');
   const data=await response.json();if(select.value!==provider)return;
   if(pageHash&&pageHash!==data.page_sha256){stale=true;throw Error('Review changed. Reload before sending.');}
   token=data.csrf_token;pageHash=data.page_sha256;providers=data.providers;
   for(const p of providers){let option=[...select.options].find(o=>o.value===p.id);if(!option){option=new Option(p.title,p.id);select.add(option);}option.disabled=false;option.textContent=p.title;}
   for(const option of select.options){if(!providers.some(p=>p.id===option.value)){option.disabled=true;option.textContent=option.dataset.title+' (not connected)';}}
   if(data.conversation)render(data.conversation);else{status.textContent=data.reason||'This provider is not connected';controls();}
  }catch(error){if(select.value===provider){status.textContent=error.message;send.disabled=true;stop.disabled=true;fresh.disabled=true;}}
 }
 async function post(kind,data){
  const response=await fetch('/api/agent-chat/'+kind,{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':token},body:JSON.stringify(data)});
  const text=await response.text();let result;try{result=JSON.parse(text);}catch{result={error:text};}
  if(!response.ok)throw Error(result.error||'Chat request failed');
  return result;
 }
 async function action(kind,extra){
  const provider=select.value;requestPending=true;controls();
  try{
   const data={provider,page,page_sha256:pageHash};
   if(kind==='send')data.message=extra;else if(extra&&typeof extra==='object')Object.assign(data,extra);
   const result=await post(kind,data);
   if(kind==='send'){drafts.set(provider,'');if(select.value===provider){input.value='';attachments&&attachments.replaceChildren();}}
   if(select.value===provider)render(result);
  }catch(error){status.textContent=error.message;}
  finally{requestPending=false;controls();}
 }
 // Files: dropped or chosen files are saved by the server into the project's chat inbox;
 // the message then names each saved path and its sha256.
 async function upload(files){
  for(const file of files){
   if(file.size>8*1024*1024){status.textContent=file.name+': larger than 8 MB, not sent';continue;}
   status.textContent='Saving '+file.name+'…';
   try{
    const bytes=new Uint8Array(await file.arrayBuffer());let binary='';
    for(let i=0;i<bytes.length;i+=0x8000)binary+=String.fromCharCode.apply(null,bytes.subarray(i,i+0x8000));
    const result=await post('upload',{provider:select.value,page,page_sha256:pageHash,name:file.name,data:btoa(binary)});
    const line=`Attached: ${result.path} (sha256 ${result.sha256}, ${result.size} bytes)`;
    input.value=(input.value.trim()?input.value.replace(/\s+$/,'')+'\n':'')+line;
    attachments&&attachments.append(node('div',file.name+' saved','wb-chat-attached'));
    status.textContent=file.name+' saved in the project inbox';
   }catch(error){status.textContent=file.name+': '+error.message;}
  }
 }
 if(attach&&fileInput){attach.onclick=()=>fileInput.click();fileInput.onchange=()=>{upload([...fileInput.files]);fileInput.value='';};}
 for(const target of [history,input]){
  target.addEventListener('dragover',e=>{if(e.dataTransfer?.types?.includes('Files')){e.preventDefault();panel.classList.add('wb-chat-drop');}});
  target.addEventListener('dragleave',()=>panel.classList.remove('wb-chat-drop'));
  target.addEventListener('drop',e=>{panel.classList.remove('wb-chat-drop');if(e.dataTransfer?.files?.length){e.preventDefault();upload([...e.dataTransfer.files]);}});
 }
 // Send selection: the item selected on the page, as a compact reference.
 function selectionText(){
  const parts=[];const chip=el('wb-selected-chip');
  if(chip&&!chip.hidden&&chip.textContent.trim())parts.push(chip.textContent.trim());
  try{const refs=window.reviewComponentSelection?.get?.();if(refs&&refs.length)parts.push('components '+[...refs].join(', '));}catch{}
  const title=el('wb-inspector-selection')?.querySelector('.wb-inspector-title');
  if(title&&!parts.length)parts.push(title.textContent.trim());
  return parts.join(' · ');
 }
 if(selectionButton)selectionButton.onclick=()=>{const text=selectionText();if(!text){status.textContent='Nothing is selected on the page';return;}
  input.value=(input.value.trim()?input.value.replace(/\s+$/,'')+'\n':'')+'[Selected on the page: '+text+']';input.focus();};
 el('wb-chat-form').onsubmit=event=>{event.preventDefault();if(input.value.trim()&&!send.disabled)action('send',input.value);};
 input.onkeydown=event=>{if(event.key==='Enter'&&(event.ctrlKey||event.metaKey)){event.preventDefault();el('wb-chat-form').requestSubmit();}};
 select.onchange=()=>{drafts.set(selected,input.value);selected=select.value;input.value=drafts.get(selected)||'';lastHistory='';history.replaceChildren();busy=false;status.textContent='Connecting…';controls();read();};
 stop.onclick=()=>action('stop');fresh.onclick=()=>action('new');
 el('wb-chat-toggle').onclick=()=>{const app=panel.closest('.wb-app'),open=app.dataset.chatOpen!=='true';app.dataset.chatOpen=String(open);el('wb-chat-toggle').textContent=open?'Close chat':'Chat';el('wb-chat-toggle').setAttribute('aria-expanded',String(open));};
 // faster while a turn runs, so text and permission requests appear promptly
 let timer=null;const schedule=()=>{clearTimeout(timer);timer=setTimeout(async()=>{if(!requestPending&&!stale)await read();schedule();},busy?600:1500);};
 read();schedule();
})();

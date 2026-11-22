/* One provider selector, independent server-owned conversations. No HTML from chat. */
(()=>{
 'use strict';
 const el=id=>document.getElementById(id),panel=el('wb-chat');if(!panel)return;
 const select=el('wb-chat-provider'),input=el('wb-chat-message'),send=el('wb-chat-send'),stop=el('wb-chat-stop'),fresh=el('wb-chat-new'),status=el('wb-chat-status'),history=el('wb-chat-history');
 const page=decodeURIComponent(location.pathname).replace(/^\//,'');
 let token='',pageHash='',providers=[],busy=false,stale=false,lastHistory='',requestPending=false;
 const drafts=new Map();let selected=select.value;
 function controls(){const available=providers.some(p=>p.id===select.value);send.disabled=!available||busy||stale||requestPending;stop.disabled=!available||!busy||stale;fresh.disabled=!available||busy||stale||requestPending;input.disabled=!available||stale;}
 function render(conversation){
  busy=conversation.state==='working';controls();
  status.textContent=conversation.error||`${conversation.title}: ${conversation.state} · ${conversation.sandbox}`;
  const signature=JSON.stringify(conversation.messages);
  if(signature===lastHistory)return;lastHistory=signature;
  const pinned=history.scrollHeight-history.scrollTop-history.clientHeight<60;
  const fragment=document.createDocumentFragment();
  for(const message of conversation.messages){
   const row=document.createElement('div');row.className='wb-chat-message';row.dataset.role=message.role;
   const who=document.createElement('strong');who.textContent=message.role==='user'?'You':message.role==='assistant'?conversation.title:'Activity';
   const body=document.createElement('div');body.textContent=message.text;row.append(who,body);fragment.append(row);
  }
  history.replaceChildren(fragment);if(pinned)history.scrollTop=history.scrollHeight;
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
 async function action(kind,message){
  const provider=select.value;requestPending=true;controls();
  try{
   const data={provider,page,page_sha256:pageHash};if(kind==='send')data.message=message;
   const response=await fetch('/api/agent-chat/'+kind,{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':token},body:JSON.stringify(data)});
   const text=await response.text();let result;try{result=JSON.parse(text);}catch{result={error:text};}
   if(!response.ok)throw Error(result.error||'Chat request failed');
   if(kind==='send'){drafts.set(provider,'');if(select.value===provider)input.value='';}
   if(select.value===provider)render(result);
  }catch(error){status.textContent=error.message;}
  finally{requestPending=false;controls();}
 }
 el('wb-chat-form').onsubmit=event=>{event.preventDefault();if(input.value.trim()&&!send.disabled)action('send',input.value);};
 input.onkeydown=event=>{if(event.key==='Enter'&&(event.ctrlKey||event.metaKey)){event.preventDefault();el('wb-chat-form').requestSubmit();}};
 select.onchange=()=>{drafts.set(selected,input.value);selected=select.value;input.value=drafts.get(selected)||'';lastHistory='';history.replaceChildren();busy=false;status.textContent='Connecting…';controls();read();};
 stop.onclick=()=>action('stop');fresh.onclick=()=>action('new');
 el('wb-chat-toggle').onclick=()=>{const app=panel.closest('.wb-app'),open=app.dataset.chatOpen!=='true';app.dataset.chatOpen=String(open);el('wb-chat-toggle').textContent=open?'Close chat':'Chat';el('wb-chat-toggle').setAttribute('aria-expanded',String(open));};
 read();setInterval(()=>{if(!requestPending&&!stale)read();},1500);
})();

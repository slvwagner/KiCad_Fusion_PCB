// Exercise the real chat assets against a fake backend: Markdown safety, clipboard
// screenshots, native-image request metadata, and provider-isolated image drafts.
// Run: node tests/browser/probe_agent_chat.mjs (CHROME_PATH may override Chrome).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import http from 'node:http';
import {spawn} from 'node:child_process';
const assets='src/kicad_fusion/review/assets/';
const panel=fs.readFileSync(assets+'agent_chat.html','utf8').match(/<aside class="wb-chat"[\s\S]*?<\/aside>/)[0];
const script=fs.readFileSync(assets+'agent_chat.js','utf8');
const css=fs.readFileSync(assets+'agent_chat.css','utf8');
const markdown='# Heading\n\n**Bold** and *italic* and `code` [safe](https://example.com)\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\n> Quote\n\n```\n<img src=x onerror="window.pwned=true">\n```\n\n<script>window.pwned=true</script>';
const setup=`window.sent=[];window.uploads=[];
window.conversation=p=>({provider:p,title:p,state:'idle',sandbox:'requested: workspace-write',messages:[{role:'assistant',text:${JSON.stringify(markdown).replace(/</g, '\\u003c')}}]});
window.fetch=async(url,options)=>{if(!options)return {ok:true,json:async()=>({csrf_token:'test',page_sha256:'hash',selected_provider:localStorage.getItem('fakeAgent')||'codex',providers:[{id:'codex',title:'Codex'},{id:'claude',title:'Claude'}],conversation:conversation(new URL(url,location.href).searchParams.get('provider'))})};const data=JSON.parse(options.body);let value;
if(url.endsWith('/select')){localStorage.setItem('fakeAgent',data.provider);value=conversation(data.provider);}else if(url.endsWith('/upload')){uploads.push(data);if(window.holdUpload)await new Promise(r=>window.releaseUpload=r);value={path:'/project/inbox/chat/screen.png',sha256:'abc',size:10,mime:'image/png'};}else{sent.push(data);value=conversation(data.provider);}return {ok:true,text:async()=>JSON.stringify(value)};};`;
const server=http.createServer((req,res)=>{res.setHeader('Content-Type','text/html');res.end('<!doctype html><style>'+css+'</style><div class="wb-app" data-wb-layout="ultra">'+panel+'</div><script>'+setup+'</script><script>'+script+'</script>');});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const profile=fs.mkdtempSync(path.join(os.tmpdir(),'chat-ui-probe-'));
const chrome=spawn(process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',['--headless=new','--no-first-run','--remote-debugging-port=0',`--user-data-dir=${profile}`,'about:blank'],{stdio:'ignore'});
const sleep=ms=>new Promise(r=>setTimeout(r,ms));let socket;
try{
 let port;for(let i=0;i<100&&!port;i++){try{port=fs.readFileSync(path.join(profile,'DevToolsActivePort'),'utf8').split('\n')[0];}catch{await sleep(100);}}
 assert.ok(port,'Chrome started');const pages=await(await fetch(`http://127.0.0.1:${port}/json/list`)).json();socket=new WebSocket(pages[0].webSocketDebuggerUrl);await new Promise(r=>socket.onopen=r);
 let id=0;const pending=new Map();socket.onmessage=e=>{const m=JSON.parse(e.data);if(pending.has(m.id)){pending.get(m.id)(m.result);pending.delete(m.id);}};
 const call=(method,params={})=>new Promise(r=>{const key=++id;pending.set(key,r);socket.send(JSON.stringify({id:key,method,params}));});
 const ev=async expression=>{const out=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(out.exceptionDetails)throw Error(JSON.stringify(out.exceptionDetails));return out.result.value;};
 const until=async expression=>{for(let i=0;i<100;i++){if(await ev(expression))return;await sleep(50);}throw Error('Timed out: '+expression);};
 await call('Page.navigate',{url:`http://127.0.0.1:${server.address().port}/review.html`});
 await until('document.querySelector("#wb-chat-send") && !document.querySelector("#wb-chat-send").disabled');
 // The review sidebar has no EPDP selection chip: use the public shared API.
 await ev(`window.reviewComponentSelection={references:()=>['R1','C2']};document.querySelector('#wb-chat-message').value='Please inspect';document.querySelector('#wb-chat-selection').click()`);
 assert.equal(await ev(`document.querySelector('#wb-chat-message').value`),'Please inspect\n[Selected on the page: components R1, C2]');
 assert.equal(await ev('window.sent.length'),0,'Send selection only edits the draft');
 await ev(`window.reviewComponentSelection={references:()=>[]};document.querySelector('#wb-chat-message').value='Keep this draft';document.querySelector('#wb-chat-selection').click()`);
 assert.equal(await ev(`document.querySelector('#wb-chat-message').value`),'Keep this draft');
 assert.equal(await ev(`document.querySelector('#wb-chat-status').textContent`),'Nothing is selected on the page');
 await ev(`document.querySelector('#wb-chat-message').value=''`);
 assert.deepEqual(await ev(`['.wb-chat-md b','.wb-chat-md em','.wb-chat-md code','.wb-chat-md table','.wb-chat-md blockquote','.wb-chat-md a'].map(s=>!!document.querySelector(s))`),[true,true,true,true,true,true]);
 assert.equal(await ev('!!window.pwned'),false);
 if(process.argv[2]){const shot=await call('Page.captureScreenshot',{format:'png'});fs.writeFileSync(process.argv[2],Buffer.from(shot.data,'base64'));}
 const paste=`(()=>{const data=new DataTransfer();data.items.add(new File([new Uint8Array([137,80,78,71,13,10,26,10])],'screen.png',{type:'image/png'}));document.querySelector('#wb-chat-message').dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));})()`;
 await ev(paste);await until('document.querySelectorAll(".wb-chat-image img").length===1 && !document.querySelector("#wb-chat-send").disabled');
 await ev('document.querySelector("#wb-chat-form").requestSubmit()');await until('window.sent.length===1');
 assert.deepEqual(await ev('sent[0].images'),[{path:'/project/inbox/chat/screen.png',sha256:'abc'}]);
 await until('document.querySelectorAll(".wb-chat-image").length===0');
 await ev('window.holdUpload=true');await ev(paste);await until('!!window.releaseUpload');
 await ev(`document.querySelector('#wb-chat-provider').value='claude';document.querySelector('#wb-chat-provider').dispatchEvent(new Event('change'));window.releaseUpload()`);
 await sleep(200);assert.equal(await ev('document.querySelectorAll(".wb-chat-image").length'),0);
 await ev(`document.querySelector('#wb-chat-provider').value='codex';document.querySelector('#wb-chat-provider').dispatchEvent(new Event('change'))`);
 await until('document.querySelectorAll(".wb-chat-image").length===1');
 await ev('document.querySelector(".wb-chat-image button").click()');assert.equal(await ev('document.querySelectorAll(".wb-chat-image").length'),0);
 await ev(`document.querySelector('#wb-chat-provider').value='claude';document.querySelector('#wb-chat-provider').dispatchEvent(new Event('change'))`);
 await until(`localStorage.getItem('fakeAgent')==='claude' && !document.querySelector('#wb-chat-send').disabled`);
 await call('Page.reload');await sleep(150);
 await until(`document.querySelector('#wb-chat-provider')?.value==='claude' && !document.querySelector('#wb-chat-send').disabled`);
 console.log('PASS: selected components in draft, Markdown, screenshots, provider isolation, selected agent restored on reload');
}finally{socket?.close();chrome.kill();await new Promise(r=>server.close(r));}

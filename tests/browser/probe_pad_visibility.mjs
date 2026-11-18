// Check actual screenshot pixels at pad centres on both X-ray faces.
// node tests/browser/probe_pad_visibility.mjs <loopback-url> <out-dir> <reference> [...references]
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';

const [url,out,...references]=process.argv.slice(2);
assert.ok(url?.startsWith('http://127.0.0.1:')&&out&&references.length);
const folder=path.resolve(out);fs.mkdirSync(folder,{recursive:true});
const profile=fs.mkdtempSync(path.join(folder,'profile-'));
const chrome=spawn(process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',
 ['--headless=new','--disable-gpu','--no-first-run','--window-size=1600,1100',
  '--remote-debugging-port=0',`--user-data-dir=${profile}`,'about:blank'],{windowsHide:true,stdio:'ignore'});
const sleep=ms=>new Promise(r=>setTimeout(r,ms));let socket;
try{
 const active=path.join(profile,'DevToolsActivePort');for(let i=0;i<200&&!fs.existsSync(active);i++)await sleep(50);
 const port=fs.readFileSync(active,'utf8').split('\n')[0];
 const pages=await(await fetch(`http://127.0.0.1:${port}/json/list`)).json();
 socket=new WebSocket(pages.find(p=>p.type==='page').webSocketDebuggerUrl);
 await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});
 let seq=0;const pending=new Map(),errors=[];
 const send=(method,params={})=>new Promise((resolve,reject)=>{const id=++seq,t=setTimeout(()=>reject(Error(method+' timeout')),15000);pending.set(id,{resolve,reject,t});socket.send(JSON.stringify({id,method,params}));});
 socket.onmessage=event=>{const m=JSON.parse(event.data);if(m.id){const p=pending.get(m.id);if(p){clearTimeout(p.t);pending.delete(m.id);m.error?p.reject(m.error):p.resolve(m.result);}}else if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails);};
 const ev=async expression=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;};
 await send('Runtime.enable');await send('Page.enable');
 await send('Emulation.setDeviceMetricsOverride',{width:1600,height:1100,deviceScaleFactor:1,mobile:false});
 await send('Page.navigate',{url});
 let loaded=false;for(let i=0;i<200;i++){if(await ev(`document.readyState==='complete'&&typeof DATA!=='undefined'&&!!document.querySelector('#projection [data-face]')`)){loaded=true;break;}await sleep(50);}assert.ok(loaded);
 const {checkBoardControls}=await import('./check_board_controls.mjs');
 const controls=await checkBoardControls({send,ev});
 // Review overlays are independently tested; remove them before sampling pads.
 await ev(`document.getElementById('finding-clear')?.click()`);
 const membership=await ev(`['top','bottom'].map(face=>({face,expected:DATA.components.filter(c=>c.side===face).map(c=>c.reference).sort(),actual:[...projection.querySelectorAll('[data-face="'+face+'"] .hit[data-ref]')].map(g=>g.dataset.ref).sort()}))`);
 for(const row of membership)assert.deepEqual(row.actual,row.expected,'face membership: '+row.face);
 const samples=[];
 const layer=(name,on)=>ev(`(()=>{const input=document.querySelector('#layers input[data-layer="'+${JSON.stringify(name)}+'"]');input.checked=${on};input.dispatchEvent(new Event('change',{bubbles:true}));})()`);
 const pixels=async(shot,points)=>ev(`(async()=>{const bytes=Uint8Array.from(atob(${JSON.stringify(shot.data)}),c=>c.charCodeAt(0)),bitmap=await createImageBitmap(new Blob([bytes],{type:'image/png'})),canvas=new OffscreenCanvas(bitmap.width,bitmap.height),ctx=canvas.getContext('2d');ctx.drawImage(bitmap,0,0);return ${JSON.stringify(points)}.map(p=>Array.from(ctx.getImageData(p.x,p.y,1,1).data).slice(0,3));})()`);
 await layer('bodies',true);await layer('mask',true);
 await ev(`document.getElementById('xray').checked=true;document.getElementById('xray').dispatchEvent(new Event('change'))`);
 for(let index=0;index<references.length;index++){
  const reference=references[index];await ev(`choose(${JSON.stringify(reference)});document.getElementById('board').scrollIntoView({block:'center'})`);
  for(const face of ['top','bottom']){
   await ev(`show(${JSON.stringify(face)},true)`);await sleep(50);
   const points=await ev(`(()=>{const c=DATA.components.find(c=>c.reference===${JSON.stringify(reference)}),matrix=projection.getScreenCTM();return c.lands.filter(([s,f])=>f===c.side&&['rect','stadium','circle'].includes(s[0])).map(([s])=>{const p=new DOMPoint(s[1],s[2]).matrixTransform(matrix);return {x:Math.round(p.x),y:Math.round(p.y)};});})()`);
   assert.ok(points.length,'pad centres available');assert.ok(points.every(p=>p.x>0&&p.x<1600&&p.y>0&&p.y<1100),'pad centres are on screen');
   const on=await send('Page.captureScreenshot',{format:'png'});
   fs.writeFileSync(path.join(folder,`component-${index+1}-${face}.png`),Buffer.from(on.data,'base64'));
   await layer('mask',false);const off=await send('Page.captureScreenshot',{format:'png'});
   const a=await pixels(on,points),b=await pixels(off,points);
   const differences=a.map((rgb,i)=>Math.max(...rgb.map((v,j)=>Math.abs(v-b[i][j]))));
   assert.ok(differences.every(delta=>delta>8),reference+' pads visible through X-ray bodies on '+face+': '+JSON.stringify(differences));
   samples.push({reference,face,pads:points.length,minimumPixelDifference:Math.min(...differences)});
   await layer('mask',true);
  }
 }
 assert.deepEqual(errors,[]);
 const html=await(await fetch(url)).text();
 const report={status:'passed',page_sha256:createHash('sha256').update(html).digest('hex'),board_sha256:await ev(`DATA.board_sha256`),controls,membership,samples,errors};
 fs.writeFileSync(path.join(folder,'pad-visibility.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
}finally{socket?.close();chrome.kill('SIGKILL');}

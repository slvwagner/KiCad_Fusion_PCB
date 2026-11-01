/* Source-bound shared GLB download; one fetch with low priority, shared by
   prefetch and the viewer (sibling review implementation, provenance in
   vendor/PROVENANCE.md). */
/* One source-bound GLB download per page, shared by prefetch and the 3D viewer.
   One instance per URL: later createBoard3DLoader(url) calls join the existing
   download and additionally receive its state changes (a second fetch of the
   same model would waste the very budget the low-priority fetch saved). */
(function(root){
 const instances=new Map();                   // absolute URL -> loader records
 root.createBoard3DLoader=function(url,{onState=()=>{},fetcher=(...args)=>fetch(...args),timeoutMs=60000}={}){
  const key=new URL(url,root.location? root.location.href:'').href;
  let entry=instances.get(key);
  if(entry){entry.observers.push(onState);return entry.api;}
  entry={observers:[onState],api:null};
  let pending=null,buffer=null,consumed=false,current={phase:'idle',loaded:0,total:0};
  const set=values=>{current=Object.freeze({...current,...values});entry.observers.forEach(o=>{try{o(current)}catch(_e){}});};
  entry.api={state:()=>current,release:()=>{buffer=null;pending=null;consumed=true;set({phase:'ready'});}};
  entry.api.load=function(){                                  // eslint-disable-line object-shorthand
   if(buffer)return Promise.resolve(buffer);
   if(pending)return pending;
   if(consumed)return Promise.reject(new Error('3D scene already built'));
   const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),timeoutMs);
   set({phase:'loading',loaded:0,total:0,error:null});
   pending=(async()=>{
    try{
     const response=await fetcher(url,{signal:abort.signal,priority:'low'});
     if(!response.ok)throw new Error('HTTP '+response.status);
     const size=Number(response.headers.get('content-length'))||0;set({total:size});
     if(response.body?.getReader){
      const reader=response.body.getReader(),chunks=[];let bytes=0;
      for(;;){const {value,done}=await reader.read();if(done)break;chunks.push(value);bytes+=value.byteLength;set({loaded:bytes});}
      const joined=new Uint8Array(bytes);let offset=0;for(const chunk of chunks){joined.set(chunk,offset);offset+=chunk.byteLength;}buffer=joined.buffer;
     }else buffer=await response.arrayBuffer();
     const header=new DataView(buffer);
     if(buffer.byteLength<12||header.getUint32(0,true)!==0x46546c67||header.getUint32(8,true)!==buffer.byteLength)throw new Error('Invalid GLB download');
     set({phase:'downloaded',loaded:buffer.byteLength,total:buffer.byteLength});return buffer;
    }catch(error){buffer=null;set({phase:'error',error:error.name==='AbortError'?'Download timed out':error.message});throw error;}
    finally{clearTimeout(timer);}
   })().finally(()=>{pending=null;});return pending;
  };
  instances.set(key,entry);
  return entry.api;
 };
})(globalThis);
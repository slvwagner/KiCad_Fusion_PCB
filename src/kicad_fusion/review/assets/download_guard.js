/* Check the currently served review before downloading immutable artifacts.
   Ported from the predecessor repository's download guard (vendor/PROVENANCE.md);
   the service name is injected by the page (window.REVIEW_SERVICE) instead of
   being a fixed project string. */
(()=>{
 if(!/^https?:$/.test(location.protocol))return;
 const notice=document.createElement('aside');notice.id='review-download-status';notice.hidden=true;notice.setAttribute('role','status');notice.setAttribute('aria-live','polite');
 const message=document.createElement('span'),latest=document.createElement('a');latest.id='open-current-review';latest.href='/';latest.textContent='Open current review';latest.target='_top';
 /* The recovery link must not reuse a cached answer for '/' itself: one stale
    entry (e.g. left by a plain file server that once served a 200 at '/')
    turns the recovery into a loop -- the click resolves locally, the guard
    re-evaluates the same address, claims superseded again.  A fresh query
    string is a distinct URL, so the navigation always reaches the server,
    and the server's 302 carries the browser to the published current review.
    Measured 2026-10-31 (probe_superseded.mjs). */
 const openCurrent=()=>{location.href='/?open='+(Date.now()&0x7fffffff);};
 latest.addEventListener('click',event=>{if(!event.defaultPrevented){event.preventDefault();openCurrent();}});
 notice.append(message,document.createTextNode(' '),latest);document.body.prepend(notice);
 let busy=false,allow=null;
 function show(text,state){notice.hidden=false;message.textContent=text;notice.dataset.state=state;}
 async function current(){
  try{
   const response=await fetch('/health',{cache:'no-store',signal:AbortSignal.timeout(4000)});
   if(!response.ok)throw Error('Server unavailable');const health=await response.json();
   if(window.REVIEW_SERVICE&&health.service!==window.REVIEW_SERVICE)throw Error('Server needs updating');
   if(health.download_contract_version!==1||!Array.isArray(health.review_pages))throw Error('Server needs updating');
   if(!health.review_pages.includes(decodeURIComponent(location.pathname).replace(/^\//,''))){show('A newer review is available. Downloads from this older page are disabled.','superseded');return false;}
   if(notice.dataset.state==='superseded'||notice.dataset.state==='offline')notice.hidden=true;
   return health;
  }catch{show('The download server is unavailable. Retry when it is running.','offline');return false;}
 }
 document.addEventListener('click',async event=>{
  const link=event.target.closest?.('a[download]');if(!link||link===allow)return;
  const url=new URL(link.href,location.href);if(url.origin!==location.origin||!/^https?:$/.test(url.protocol))return;
  event.preventDefault();if(busy)return;busy=true;
  try{
   const health=await current();if(!health)return;
   const response=await fetch(url,{method:'HEAD',cache:'no-store',signal:AbortSignal.timeout(10000)});
   const served=health.download_hashes?.[decodeURIComponent(url.pathname).replace(/^\//,'')];
   const expected=link.dataset.hashSource==='review-server'?served:link.dataset.sha256,actual=response.headers.get('X-Content-SHA256');
   if(!response.ok||!/^attachment;/i.test(response.headers.get('Content-Disposition')||'')||response.headers.get('Content-Type')!=='application/octet-stream'||!/^[a-f0-9]{64}$/.test(expected||'')||actual!==expected||expected!==served){
    show('This download is unavailable or does not match this review. Open the current review and try again.','invalid');return;
   }
   notice.hidden=true;allow=link;link.click();allow=null;
  }catch{show('The download could not be verified. Please retry; no replacement file was downloaded.','offline');}
  finally{allow=null;busy=false;}
 },true);
 window.addEventListener('focus',()=>current());document.addEventListener('visibilitychange',()=>{if(!document.hidden)current();});
 setInterval(()=>{if(!document.hidden)current();},5000);current();
})();

/* Adopted from the sibling review implementation (same page platform, same DOM
   id contract); source and deltas are recorded in vendor/PROVENANCE.md. */
/* User-sized board sidebars. Presentation preferences only; no review/CAD edits. */
(()=>{
 // getElementById, not the board viewer's $ helper: without a board that helper
 // is absent, and this script shares a block with the release renderer.
 const main=document.querySelector('main.board-review-layout'),left=document.getElementById('display-sidebar'),right=document.querySelector('.review-sidebar');
 if(!main||!left||!right)return;
 right.id='findings-sidebar';
 const key='d24-review-sidebar-widths-v1',small=matchMedia('(max-width:1050px)');
 const minimum={left:160,right:260},maximum={left:560,right:640},boardMinimum=320,gutter=12;
 let desired={},actual={},drag=null;
 try{const saved=JSON.parse(localStorage.getItem(key)||'{}');for(const face of ['left','right'])if(Number.isFinite(saved[face]))desired[face]=saved[face];}catch{}
 const clamp=(n,lo,hi)=>Math.max(lo,Math.min(hi,n));
 const defaults=()=>main.clientWidth<1220?{left:190,right:290}:{left:210,right:320};
 const handles={};
 for(const face of ['left','right']){
  const node=document.createElement('div');node.id='review-resize-'+face;node.className='review-resizer';node.tabIndex=0;
  node.setAttribute('role','separator');node.setAttribute('aria-orientation','vertical');
  node.setAttribute('aria-controls',face==='left'?left.id:right.id);
  node.setAttribute('aria-label',face==='left'?'Resize layers and pours sidebar':'Resize board findings sidebar');
  node.title='Drag to resize. Arrow keys: 10 px; Shift: 50 px. Double-click to reset.';
  if(face==='left')left.after(node);else right.before(node);handles[face]=node;
 }
 function save(){try{localStorage.setItem(key,JSON.stringify(desired))}catch{}}
 function fit(){
  if(small.matches)return;
  const hidden=left.hidden,base=defaults();
  let l=clamp(desired.left??base.left,minimum.left,maximum.left),r=clamp(desired.right??base.right,minimum.right,maximum.right);
  const budget=main.clientWidth-boardMinimum-gutter*(hidden?1:2),excess=(hidden?0:l)+r-budget;
  if(excess>0){
   const leftRoom=hidden?0:l-minimum.left,rightRoom=r-minimum.right,room=leftRoom+rightRoom;
   if(room>0){l-=Math.min(excess,room)*leftRoom/room;r-=Math.min(excess,room)*rightRoom/room;}
  }
  actual={left:l,right:r};
  main.style.setProperty('--review-left-width',l+'px');main.style.setProperty('--review-right-width',r+'px');
  for(const face of ['left','right']){
   const max=Math.max(minimum[face],Math.min(maximum[face],budget-(face==='left'?r:hidden?0:l)));
   const node=handles[face];node.setAttribute('aria-valuemin',minimum[face]);node.setAttribute('aria-valuemax',Math.round(max));node.setAttribute('aria-valuenow',Math.round(actual[face]));node.setAttribute('aria-valuetext',Math.round(actual[face])+' pixels');
  }
  updateView();
 }
 function setWidth(face,width){
  const node=handles[face],other=face==='left'?'right':'left';desired[other]=actual[other];desired[face]=clamp(width,minimum[face],Number(node.getAttribute('aria-valuemax')));fit();
 }
 function finish(event,cancelled=false){
  if(!drag||event.pointerId!==drag.id)return;
  const old=drag;drag=null;
  if(cancelled){desired=old.previous;fit();}else save();
  if(old.node.hasPointerCapture(old.id))old.node.releasePointerCapture(old.id);
  main.classList.remove('resizing-sidebar');
 }
 for(const face of ['left','right']){
  const node=handles[face],direction=face==='left'?1:-1;
  node.addEventListener('pointerdown',event=>{
   if(event.button!==0||small.matches)return;event.preventDefault();event.stopPropagation();node.focus({preventScroll:true});
   drag={face,node,id:event.pointerId,start:event.clientX,width:actual[face],previous:{...desired}};
   node.setPointerCapture(event.pointerId);main.classList.add('resizing-sidebar');
  });
  node.addEventListener('pointermove',event=>{if(drag?.node===node&&event.pointerId===drag.id){event.preventDefault();setWidth(face,drag.width+direction*(event.clientX-drag.start));}});
  node.addEventListener('pointerup',event=>finish(event));node.addEventListener('pointercancel',event=>finish(event,true));
  node.addEventListener('lostpointercapture',event=>{if(drag?.node===node)finish(event,true);});
  node.addEventListener('dblclick',()=>{delete desired[face];fit();save();});
  node.addEventListener('keydown',event=>{
   if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)||event.ctrlKey||event.metaKey||event.altKey)return;
   event.preventDefault();event.stopPropagation();
   const width=event.key==='Home'?minimum[face]:event.key==='End'?Number(node.getAttribute('aria-valuemax')):actual[face]+direction*(event.key==='ArrowRight'?1:-1)*(event.shiftKey?50:10);
   setWidth(face,width);save();
  });
 }
 new ResizeObserver(fit).observe(main);new MutationObserver(fit).observe(left,{attributes:true,attributeFilter:['hidden']});
 small.addEventListener('change',fit);fit();
})();

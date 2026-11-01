/* Reparent existing controls so their handlers and review state are retained. */
(()=>{
 const heading=document.querySelector('.page-heading'),nav=document.getElementById('review-navigation');
 const title=heading?.querySelector('h1'),theme=document.getElementById('theme-toggle'),notes=document.getElementById('artwork-notes');
 if(!heading||!title||!theme||!notes||!nav)return;
 const header=document.createElement('header');header.id='review-header';header.setAttribute('aria-label','Board and release review navigation');
 header.append(title,theme,notes,nav);heading.replaceWith(header);document.body.classList.add('review-header-ready');
 const measure=()=>document.documentElement.style.setProperty('--review-header-height',Math.ceil(header.getBoundingClientRect().height)+'px');
 new ResizeObserver(measure).observe(header);measure();
 document.addEventListener('pointerdown',event=>{if(notes.open&&!notes.contains(event.target))notes.open=false;});
 notes.addEventListener('keydown',event=>{if(event.key==='Escape'&&notes.open){event.preventDefault();notes.open=false;notes.querySelector('summary').focus({preventScroll:true});}});
})();

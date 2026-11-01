/* Adopted from the sibling review implementation; the working review page
   is the same platform (same DOM id contract, same DATA/FINDING_REVIEW blobs).
   Source and deltas are recorded in vendor/PROVENANCE.md. */
(()=>{document.querySelectorAll('[data-work-finding]').forEach(button=>button.addEventListener('click',()=>{if(typeof selectFinding!=='function')return;document.getElementById('finding-reset-filters')?.click();selectFinding(button.dataset.workFinding,true);document.getElementById('board').scrollIntoView({block:'start'});}));})();
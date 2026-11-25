/* Opening a native project is an explicit click, never a page-load side effect.
   Ported from the sibling's measured kicad_review.js onto this platform's
   theme tokens and server routes. */
'use strict';
(() => {
  if (!window.KICAD_REVIEW) return;
  // Keep the reference panel's launch button in place. The sticky shortcut
  // forwards to that same guarded action; it is not another launch path.
  const launchButton = document.getElementById('kicad-open');
  const header = document.getElementById('review-header');
  if (header && launchButton) {
    const shortcut = document.createElement('button');
    shortcut.id = 'kicad-open-header'; shortcut.type = 'button';
    shortcut.textContent = 'Open KiCad project'; shortcut.disabled = true;
    shortcut.setAttribute('aria-describedby', 'kicad-status');
    shortcut.onclick = () => { window.boardView?.set('kicad'); launchButton.click(); };
    header.insertBefore(shortcut, document.getElementById('review-navigation'));
    const sync = () => shortcut.disabled = launchButton.disabled;
    new MutationObserver(sync).observe(launchButton, {attributes: true, attributeFilter: ['disabled']});
    sync();
  }
  let token = null, busy = false;
  const status = () => document.getElementById('kicad-status');
  async function availability() {
    if (location.protocol === 'file:') {
      status().textContent = 'Download and extract the project ZIP, then open its .kicad_pro file. The launch button requires the local review server.';
      document.getElementById('kicad-open').disabled = true;
      return;
    }
    const response = await fetch('/api/kicad');
    if (!response.ok) throw Error('Reload the current review to open KiCad.');
    const data = await response.json();
    if (data.archive_sha256 !== KICAD_REVIEW.archive.sha256)
      throw Error('This KiCad package has been superseded; reload the review.');
    token = data.csrf_token;
    const button = document.getElementById('kicad-open');
    button.disabled = busy || !data.available;
    if (!data.available) {
      status().textContent = 'KiCad 10 was not found. Download and extract the complete project ZIP.';
      return;
    }
    if (!KICAD_REVIEW.identity.live_update_paths) {
      status().textContent = 'The live-update identity is unverified for this package: the project opens for viewing, but do not run F8 (update from schematic) — it may import duplicate footprints.';
    } else if (!KICAD_REVIEW.proofed) {
      status().textContent = 'Ready to open an editable copy in KiCad 10. The update-from-schematic path is identity-audited but not yet update-test-proved; treat F8 with ordinary review judgement.';
    } else {
      status().textContent = 'Ready to open an editable copy in KiCad 10.';
    }
  }
  window.addEventListener('board-view-mode-changed', () => {
    if (window.boardView && window.boardView.mode && window.boardView.mode() === 'kicad')
      availability().catch(e => status().textContent = e.message);
  });
  document.getElementById('kicad-open').onclick = async () => {
    if (busy) return; busy = true;
    const button = document.getElementById('kicad-open'); button.disabled = true;
    try {
      if (!token) await availability();
      if (!token) throw Error('Open this page through the local review server.');
      status().textContent = 'Opening KiCad…';
      const response = await fetch('/api/kicad/open', {
        method: 'POST', headers: {
          'Content-Type': 'application/json', 'X-Review-Token': token,
        }, body: JSON.stringify({archive_sha256: KICAD_REVIEW.archive.sha256})});
      const data = await response.json();
      if (!response.ok) throw Error(data.error || 'KiCad could not be opened.');
      status().textContent = !data.already_open
        ? 'KiCad opened. Your workspace edits will be retained.'
        : data.focused
          ? 'KiCad already has this project open; its window was brought to the front.'
          : 'KiCad already has this project open. Switch to it from the taskbar.';
      document.getElementById('kicad-workspace').textContent = data.project;
      window.dispatchEvent(new Event('kicad-workspace-opened'));
      if (data.page_outdated) {
        status().textContent = 'KiCad opened the current project. This page was older; reloading it.';
        setTimeout(() => location.reload(), 1500);
      }
    } catch (e) {
      status().textContent = e.message;
      status().scrollIntoView({block: 'center'});
    } finally {
      busy = false; button.disabled = false;
      availability().catch(() => {});
    }
  };
  if (document.getElementById('kicad-open'))
    availability().catch(e => {
      const s = status(); if (s) s.textContent = e.message;
    });
})();
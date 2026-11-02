/* Component review surface (row 1.9): the task API lives on the page's
   registered COMPONENT_REVIEW identity — assignments, AI instructions and
   Ignore decisions here never touch the geometric board-finding queue.
   Adapted from the sibling's component_review.js to the fields this
   platform's board actually carries; columns with no measured data render
   honestly empty, never invented. Selection is group-aware (presentation
   grouping only — task identities remain per reference). */
'use strict';
(() => {
  if (!window.COMPONENT_REVIEW) return;
  const esc = s => String(s).replace(/[&<>"]/g, c =>
    ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const root = document.getElementById('component-review');
  if (!root) return;
  const table = document.getElementById('component-table');
  const selection = new Set();
  const tasks = new Map();
  let rows = [], anchor = null, focus = null, ready = false, busy = false,
      token = null, instructionsReady = false;
  const idOf = r => 'component-' + r.reference;
  const taskOf = id => tasks.get(id) ||
    {owner: 'unassigned', revision: 0, disposition: 'active', disposition_revision: 0, ignore_message: ''};
  const taskFor = r => taskOf(idOf(r));
  const ownerLabel = o =>
    ({user: 'Assigned to me', ai: 'Assigned to AI', unassigned: 'Unassigned'}[o] || o);
  const field = r => ['owner', 'disposition'].includes(sort) ? taskFor(r)[sort] : r[sort];
  let sort = 'reference', ascending = true;

  function controls() {
    const count = selection.size, available = ready && !busy && count > 0;
    document.getElementById('component-selected').textContent =
      count + ' component' + (count === 1 ? '' : 's') + ' selected';
    for (const id of ['component-me', 'component-ai', 'component-unassign',
                      'component-ignore', 'component-restore'])
      document.getElementById(id).disabled = !available;
    document.getElementById('component-ai').disabled = !available || !instructionsReady;
    const ignored = [...selection].some(id => taskOf(id).disposition === 'ignored');
    document.getElementById('component-restore').disabled = !available || !ignored;
    for (const tr of table.tBodies[0].rows) {
      const ids = JSON.parse(tr.dataset.componentRefs);
      const hit = ids.filter(id => selection.has(id)).length;
      tr.setAttribute('aria-selected', String(hit > 0));
      tr.classList.toggle('component-partial', hit > 0 && hit < ids.length);
      tr.classList.toggle('component-focused', tr.dataset.componentId === focus);
    }
  }

  function render() {
    const q = document.getElementById('component-search').value.trim().toLowerCase();
    const owner = document.getElementById('component-owner').value;
    const state = document.getElementById('component-show').value;
    const all = (DATA.components || []);
    const filtered = all.filter(r => {
      const t = taskFor(r);
      return (owner === 'all' || t.owner === owner) &&
             (state === 'all' || t.disposition === state) &&
             (!q || [r.reference, r.value, r.package, r.mpn, r.side, r.population]
               .join(' ').toLowerCase().includes(q));
    });
    rows = window.ComponentReviewGroups ? window.ComponentReviewGroups.group(filtered, idOf)
      : filtered.map(r => ({...r, ids: [idOf(r)], references: [r.reference]}));
    rows.sort((a, b) => String(field(a)).localeCompare(String(field(b)),
      undefined, {numeric: true}) * (ascending ? 1 : -1));
    const visible = new Set(rows.flatMap(r => r.ids));
    for (const id of [...selection]) if (!visible.has(id)) selection.delete(id);
    table.tBodies[0].innerHTML = rows.map(r => {
      const t = taskFor({reference: r.references[0]});
      const refs = r.references, short = refs.slice(0, 6).join(', ') + (refs.length > 6 ? ' …' : '');
      const members = (r.members || [{reference: r.references[0], side: r.side,
        bounds: r.bounds}]).map(m =>
          '<div class="component-member"><strong>' + esc(m.reference) + '</strong> · ' +
          esc(m.side) + ' · footprint ' + esc(r.package) + '</div>').join('');
      return '<tr data-component-id="' + esc(r.id) + '" data-component-ids="' +
        esc(JSON.stringify(r.ids)) + '" tabindex="-1">' +
        '<td><span>' + esc(short) + '</span><small class="component-group-count">' +
        refs.length + ' component' + (refs.length === 1 ? '' : 's') + '</small></td>' +
        '<td>' + esc(r.value || '—') + '</td><td>' + esc(r.package || '—') + '</td>' +
        '<td>' + esc(r.mpn || 'Unspecified') + '</td><td>' + esc(r.side || '—') + '</td>' +
        '<td>' + esc(r.population || '—') + '</td>' +
        '<td>' + esc(ownerLabel(t.owner)) + (t.instruction_message ?
          '<small class="component-group-count">AI instructions saved</small>' : '') +
        '</td><td>' + (t.disposition === 'ignored' ? 'Ignored' : 'Active') +
        (t.ignore_message ? '<p>' + esc(t.ignore_message) + '</p>' : '') +
        '<details><summary>Members</summary>' + members + '</details></td></tr>';
    }).join('');
    const spec = document.getElementById('component-spec-note');
    if (spec) spec.hidden = false;  // shown once the table rendered: the honest-empty note
    document.getElementById('component-row-count').textContent =
      rows.length + ' review group' + (rows.length === 1 ? '' : 's') + ' · ' +
      filtered.length + ' / ' + all.length + ' components';
    controls();
  }

  async function call(operation, data) {
    return new Promise(async resolve => {
      const response = await fetch('/api/tasks/' + operation, {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-Review-Token': token},
        body: JSON.stringify({review_id: COMPONENT_REVIEW.review_id, ...data})});
      const result = await response.json();
      resolve(response.ok ? result : {error: result.error || 'Save failed.'});
    });
  }

  function applyTasks(list) {
    tasks.clear();
    for (const t of list) tasks.set(t.id, t);
    instructionsReady = true; ready = true;
    render();
  }

  async function refresh() {
    const response = await fetch('/api/tasks?review=' + COMPONENT_REVIEW.review_id,
                                 {cache: 'no-store'});
    if (!response.ok) {
      document.getElementById('component-task-status').textContent =
        'Open the current hosted review to save assignments.';
      return;
    }
    const data = await response.json();
    token = data.csrf_token;
    applyTasks(data.tasks);
    document.getElementById('component-task-status').textContent =
      data.tasks.length + ' saved component assignment' + (data.tasks.length === 1 ? '' : 's') +
      ' · history retained across review publications';
  }

  function act(operation, body) {
    if (busy) return; busy = true; controls();
    call(operation, body)
      .then(() => refresh())
      .catch(() => refresh())
      .finally(() => {busy = false; controls();});
  }

  function choose(op, owner) {
    const ids = [...selection];
    if (!ids.length) return;
    if (op === 'assign') {
      act('assign', {assignments: ids.map(id =>
        ({finding_id: id, expected_revision: taskOf(id).revision})), owner});
    } else if (op === 'ignore') {
      const message = (document.getElementById('component-ignore-message').value || '').trim();
      if (!message) return;
      act('disposition', {items: ids.map(id =>
        ({finding_id: id, expected_revision: taskOf(id).disposition_revision})),
        disposition: 'ignored', message});
      document.getElementById('component-ignore-dialog').close();
      document.getElementById('component-ignore-message').value = '';
    }
  }

  document.getElementById('component-me').onclick = () => choose('assign', 'user');
  document.getElementById('component-ai').onclick = () => choose('assign', 'ai');
  document.getElementById('component-unassign').onclick = () => choose('assign', 'unassigned');
  document.getElementById('component-ignore-open').onclick = () =>
    document.getElementById('component-ignore-dialog').showModal();
  document.getElementById('component-ignore-save').onclick = e => {e.preventDefault(); choose('ignore');};
  document.getElementById('component-ignore-cancel').onclick = e => {
    e.preventDefault(); document.getElementById('component-ignore-dialog').close();};
  document.getElementById('component-restore').onclick = () => {
    const ids = [...selection].filter(id => taskOf(id).disposition === 'ignored');
    if (!ids.length) return;
    act('disposition', {items: ids.map(id =>
      ({finding_id: id, expected_revision: taskOf(id).disposition_revision})),
      disposition: 'active'});
  };
  document.getElementById('component-search').oninput = render;
  document.getElementById('component-owner').onchange = render;
  document.getElementById('component-show').onchange = render;
  document.getElementById('component-all').onclick = () =>
    rows.forEach(r => r.ids.forEach(id => selection.add(id))) || controls();
  document.getElementById('component-none').onclick = () => {
    selection.clear(); controls();};
  table.addEventListener('click', event => {
    const tr = event.target.closest('tr[data-component-id]');
    if (!tr) return;
    const ids = JSON.parse(tr.dataset.componentIds);
    if (!event.ctrlKey && !event.metaKey && !event.shiftKey) selection.clear();
    if (event.shiftKey && anchor) {
      const list = rows.flatMap(r => r.ids), a = list.indexOf(anchor), b = list.indexOf(ids[0]);
      for (const id of list.slice(Math.min(a, b), Math.max(a, b) + 1)) selection.add(id);
    } else {
      const selected = ids.every(id => selection.has(id));
      ids.forEach(id => selected && !event.ctrlKey && !event.metaKey
        ? selection.delete(id) : selection.add(id));
    }
    anchor = ids[0];
    focus = tr.dataset.componentId;
    controls();
  });
  for (const th of table.tHead.rows[0].cells) {
    th.onclick = () => {
      const key = th.dataset.key;
      ascending = sort === key ? !ascending : true;
      sort = key;
      render();
    };
  }
  refresh();
})();
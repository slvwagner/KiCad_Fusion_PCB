"""Assemble the EPDP page (the product workbench) beside the combined review page.

EPDP, Electronic Product Development Process, is the name the page shows; the
module, the file ``workbench.html`` and the command keep the name they were
built under.  It is a second page of the SAME preparation: one fixed-height shell
(gates, what waits on the owner, specification, inspector, plan/findings/cost)
around the live viewers the review page already owns.  It forks no viewer code:
the board DOM is sliced out of the owned review template, the board, findings,
3D and schematic modules and their data blobs are the ones ``page.py`` emits,
and selection runs through the existing component-selection bus.  Same doctrine
as the review page: an owned template, whole-line markers each replaced by one
complete statement, loud failure on a lost or surviving marker, no iframe,
nothing computed in the browser.

What the shell adds is read at build time from ordinary declared inputs, each
named by a policy key (``ROLES`` below) and therefore hash-bound like every
other input: a changed file fails the next refresh until it is bound again.
The specification, the owner decision sheet, the engineering decision record,
the later owner statements, the model map and the model check result, and the
reports of the board checks (fiducials for assembly, holes).  The
links between them are the literal ones of ``requirement_links`` and
``spec_links`` and are labelled as such; the model status is the check tool's
own report (``model_status``) and a board check is its tool's own report
(``board_checks``), never computed here or in the browser.  Not
built here: recording a decision, a plan, a cost record, gate records --
the page states each as empty rather than drawing it.
The optional chat UI calls a separately configured local server service; chat
history and native provider state are project data, not frozen review artifacts.

python -m kicad_fusion.review.workbench bind --root <project>
    [--specification <file>] [--decision-sheet <file>] [--decisions <file>]
    [--statements <file>] [--model-map <file>] [--model-check <file>]
    [--fiducial-check <file>] [--holes-check <file>] [--gate-checks]
    [--source review-source.json]

``bind`` declares the named files as inputs with their sha256, opts the policy
in (``page.workbench``) and re-pins the policy record.  Binding a role again --
the same file after an edit, or another file, such as the next revision of the
specification -- replaces it, and the report says what was bound before
(``previous``) and whether the binding moved (``changed``).  Roles that are not
named keep their binding.  Exit 0, or 2 when a file is missing, outside the
root or unreadable, or when no specification is bound and none is given.

A bound board check report is *shown*.  ``--gate-checks`` also *registers*
each board check report named in the same command as a review check that
reuses the report as evidence (gate ``board_checks.GATE``, added when the
policy has none): from the next refresh its result is a row of
``kfr review status`` -- findings exit 5, an unverified clause exit 6 -- and
no longer only a panel on the page.  It is a separate, explicit option because
it changes what the review's status counts: that is a decision about the
project's policy, so the command never does it unasked, says what it added
(``checks_registered``), and never removes a check.  A report that does not
state its result in the review's vocabulary (``status``, ``finding``) is
refused: run the check again, then bind it.
"""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from . import (board_checks, decision_record, decision_sheet, model_status, owner_statements,
               page, project_spec, requirement_links, spec_links)

SPECIFICATION_ROLE = 'project_specification'
DECISION_SHEET_ROLE = 'decision_sheet'
DECISION_RECORD_ROLE = 'decision_record'
OWNER_STATEMENTS_ROLE = 'owner_statements'
MODEL_MAP_ROLE = 'model_map'
MODEL_CHECK_ROLE = 'model_check'
FIDUCIAL_CHECK_ROLE = 'fiducial_check'
HOLES_CHECK_ROLE = 'holes_check'
# board check role -> the report kind that belongs there
BOARD_CHECKS = {FIDUCIAL_CHECK_ROLE: board_checks.FIDUCIALS, HOLES_CHECK_ROLE: board_checks.HOLES}
# argument name -> (policy key under ``page``, input role)
ROLES = {'specification': ('specification_role', SPECIFICATION_ROLE),
         'decision_sheet': ('decision_sheet_role', DECISION_SHEET_ROLE),
         'decisions': ('decision_record_role', DECISION_RECORD_ROLE),
         'statements': ('owner_statements_role', OWNER_STATEMENTS_ROLE),
         'model_map': ('model_map_role', MODEL_MAP_ROLE),
         'model_check': ('model_check_role', MODEL_CHECK_ROLE),
         'fiducial_check': ('fiducial_check_role', FIDUCIAL_CHECK_ROLE),
         'holes_check': ('holes_check_role', HOLES_CHECK_ROLE),
         'verification': ('verification_role', 'requirement_verification')}
PAGE_NAME = 'workbench.html'

BASE_CSS_MARKER = '/*__WB_BASE_CSS_LINE__*/'
BOARD_CSS_MARKER = '/*__WB_BOARD_CSS_LINE__*/'
SHELL_CSS_MARKER = '/*__WB_SHELL_CSS_LINE__*/'
SCHEMATIC_MARKER = '/*__WB_SCHEMATIC_LINE__*/'
BOARD_MARKER = '/*__WB_BOARD_LINE__*/'
SCOPE_MARKER = '/*__WB_SCOPE_LINE__*/'
GUARD_MARKER = '/*__WB_GUARD_LINE__*/'
BLOBS_MARKER = '/*__WB_BLOBS_LINE__*/'
DATA_MARKER = '/*__WB_DATA_LINE__*/'
BOARD_ASSETS_MARKER = '/*__WB_BOARD_ASSETS_LINE__*/'
VIEWS3D_MARKER = '/*__WB_VIEWS3D_LINE__*/'
SELECTION_MARKER = '/*__WB_SELECTION_LINE__*/'
SCRIPT_MARKER = '/*__WB_SCRIPT_LINE__*/'
# the agent chat panel: one markup shared with the review page (assets/agent_chat.html)
CHAT_MARKER = '/*__WB_CHAT_LINE__*/'
MARKERS = (BASE_CSS_MARKER, BOARD_CSS_MARKER, SHELL_CSS_MARKER, SCHEMATIC_MARKER,
           SCOPE_MARKER, BOARD_MARKER, GUARD_MARKER, BLOBS_MARKER, DATA_MARKER, BOARD_ASSETS_MARKER,
           VIEWS3D_MARKER, SELECTION_MARKER, SCRIPT_MARKER, CHAT_MARKER)

NO_SCHEMATIC = '<p class="wb-empty">No schematic evidence is bound to this review.</p>'
NO_BOARD = '<p class="wb-empty">No board is bound to this review.</p>'


def _bound_text(rec):
    """The delivered copy's text, re-hashed against its pin before it is read."""
    data = Path(rec['path']).read_bytes()
    if hashlib.sha256(data).hexdigest() != rec['sha256']:
        raise ValueError('Workbench input no longer matches its pin: ' + Path(rec['path']).name)
    return data.decode('utf-8')


def _role(context_inputs, policy, key):
    role = policy.get('page', {}).get(key)
    if not role:
        return None
    rec = context_inputs.get(role)
    if rec is None:
        raise ValueError('Workbench role is not a declared input: ' + str(role))
    return dict(rec, role=role, name=Path(rec['path']).name)


def _bound_name(rec):
    """The bound file's own name: the delivered copy is ``<role>-<name>``."""
    prefix = rec['role'] + '-'
    return rec['name'][len(prefix):] if rec['name'].startswith(prefix) else rec['name']


def _packages(data):
    return {str(c.get('reference') or ''): str(c.get('package') or '')
            for c in (data.get('board') or {}).get('components') or []}


def _decisions(rec, spec):
    """The decision record with, per decision, the requirement rows that cite it."""
    record = decision_record.parse(_bound_text(rec), source=rec['name'])
    rows = spec['rows'] if spec else []
    links = spec_links.decision_links(rows, [item['id'] for item in record['decisions']])
    cited = spec_links.reverse(links)
    for row in rows:
        row['decisions'] = links[row['id']]
    for item in record['decisions']:
        item['rows'] = cited.get(item['id'], [])
    references = spec_links.document_refs(spec['references'], _bound_name(rec)) if spec else []
    return dict(record, name=rec['name'], sha256=rec['sha256'], reference_ids=references,
                record_rows=spec_links.record_links(rows, references),
                link_basis='cited in source.ref of the requirement')


def _statements(rec, spec):
    """The owner statements with, per statement, the requirement rows that name it."""
    record = owner_statements.parse(_bound_text(rec), source=rec['name'])
    rows = spec['rows'] if spec else []
    links = spec_links.statement_links(rows, [item['number'] for item in record['rows']])
    cited = spec_links.reverse(links)
    for row in rows:
        row['statements'] = links[row['id']]
    for item in record['rows']:
        item['rows'] = cited.get(item['number'], [])
    references = spec_links.document_refs(spec['references'], _bound_name(rec)) if spec else []
    return dict(record, name=rec['name'], sha256=rec['sha256'], reference_ids=references,
                record_rows=spec_links.record_links(rows, references),
                link_basis=spec_links.STATEMENT_BASIS)


def _models(map_rec, check_rec, data, hashes):
    """Model source and check status per reference of the bound board; see ``model_status``."""
    out = {'map': None, 'check': None, 'parts': {}, 'no_check': model_status.NO_CHECK}
    model_map = None
    if map_rec is not None:
        model_map = model_status.read_map(_bound_text(map_rec), source=map_rec['name'])
        out['map'] = {'name': map_rec['name'], 'sha256': map_rec['sha256'],
                      'note': model_map['note'], 'missing': model_map['missing'],
                      'entries': len(model_map['entries'])}
        hashes['model_map'] = map_rec['sha256']
    check = None
    if check_rec is not None:
        check = model_status.read_check(
            _bound_text(check_rec), source=check_rec['name'],
            board_sha256=hashes['board'] or None,
            map_sha256=map_rec['sha256'] if map_rec is not None else None)
        out['check'] = dict({key: check[key] for key in ('tool', 'scope', 'frame', 'exit_code',
                                                         'counts', 'board_checks', 'mismatches')},
                            name=check_rec['name'], sha256=check_rec['sha256'])
        hashes['model_check'] = check_rec['sha256']
    packages = _packages(data)
    references = list(packages)
    if check is not None:
        references += [name for name in list(check['parts']) + list(check['unmodelled'])
                       if name not in packages]
    for reference in references:
        part = {'source': None, 'check': None, 'unmodelled': None}
        if model_map is not None:
            part['source'] = model_status.map_source(model_map, reference, packages.get(reference, ''))
        if check is not None:
            part['check'] = check['parts'].get(reference)
            part['unmodelled'] = check['unmodelled'].get(reference)
        out['parts'][reference] = part
    return out


def _board_checks(context_inputs, policy, hashes):
    """One entry per board check, bound or not: the tool's report, or that there is none."""
    out = []
    for role, kind in BOARD_CHECKS.items():
        rec = _role(context_inputs, policy, role + '_role')
        if rec is None:
            out.append({'kind': kind, 'title': board_checks.KINDS[kind], 'bound': False,
                        'no_check': board_checks.NO_CHECK})
            continue
        report = board_checks.read(_bound_text(rec), source=rec['name'],
                                   board_sha256=hashes['board'] or None, kind=kind)
        out.append(dict(report, bound=True, name=rec['name'], sha256=rec['sha256']))
        hashes[role] = rec['sha256']
    return out


def _references(data):
    """Designators that exist in the bound design: board first, then schematic."""
    names = []
    for component in (data.get('board') or {}).get('components') or []:
        names.append(str(component.get('reference') or ''))
    for component in (data.get('component_selection') or {}).get('components') or []:
        names.append(str(component.get('reference') or ''))
    return [name for name in dict.fromkeys(names) if name and name not in ('None', '?')]


def _verification(text):
    """Read scoped requirement assessments prepared from delivered evidence."""
    record = json.loads(text)
    if not isinstance(record, dict) or record.get('schema_version') != 1:
        raise ValueError('Invalid requirement verification schema')
    rows = record.get('rows')
    if not isinstance(rows, dict) or not rows:
        raise ValueError('Requirement verification needs rows keyed by requirement ID')
    for row in rows.values():
        if (not isinstance(row, dict) or row.get('verdict') not in ('pass', 'fail', 'not_verified')
                or any(not isinstance(row.get(key), str) or not row[key].strip()
                       for key in ('summary', 'evidence_role', 'evidence_sha256'))):
            raise ValueError('Invalid requirement verification row')
    return record


def _assessment_evidence(evidence, inputs, board_sha256, specification_sha256):
    """An input pin alone is not verification: require a supported, current report."""
    if evidence.get('sha256') in (board_sha256, specification_sha256):
        raise ValueError('Requirement verification needs independent check evidence, not design/specification input')
    text = _bound_text(evidence)
    try:
        document = json.loads(text)
    except ValueError as error:
        raise ValueError('Requirement verification evidence is not a supported check report') from error
    if not isinstance(document, dict):
        raise ValueError('Requirement verification evidence is not a supported check report')
    if document.get('kind') in board_checks.KINDS:
        board_checks.read(text, source=Path(evidence['path']).name, board_sha256=board_sha256)
    elif (isinstance(document.get('parts'), list) and isinstance(document.get('model_map'), dict)
          and isinstance(document.get('board'), dict)):
        model_map = inputs.get(MODEL_MAP_ROLE)
        if not model_map:
            raise ValueError('Model assessment evidence requires a bound model map')
        _bound_text(model_map)
        if (document.get('model_map') or {}).get('sha256') != model_map['sha256']:
            raise ValueError('Model assessment evidence has no matching model-map hash')
        model_status.read_check(text, source=Path(evidence['path']).name,
                                board_sha256=board_sha256, map_sha256=model_map['sha256'])
    else:
        raise ValueError('Requirement verification evidence is not a supported check report')


def _apply_verification(spec, record, inputs, board_sha256, specification_sha256):
    if (not board_sha256 or record.get('board_sha256') != board_sha256
            or record.get('specification_sha256') != specification_sha256):
        raise ValueError('Requirement verification board or specification hash mismatch')
    standing = {row['id']: row for row in spec['rows'] if row['superseded'] is None}
    for ident, result in record['rows'].items():
        evidence = inputs.get(result['evidence_role']) or {}
        if ident not in standing or evidence.get('sha256') != result['evidence_sha256']:
            raise ValueError('Missing requirement or matching evidence for ' + ident)
        _assessment_evidence(evidence, inputs, board_sha256, specification_sha256)
        row = standing[ident]
        row['verdict'] = result['verdict']
        row['assessment'] = dict(result, evidence_name=Path(evidence['path']).name)
    spec['counts']['verdict'] = project_spec._count(list(standing.values()), 'verdict')


def model(context_inputs, policy, data):
    """The workbench blob, built only from delivered, hash-checked copies.

    ``specification``, ``questions``, ``decisions`` and ``statements`` are
    ``None`` when the policy names no role for them, and so are ``models.map``
    and ``models.check``; the page then says so.  A declared file that cannot
    be read raises ``ValueError`` like every other declared input -- no partial
    page.
    """
    inputs = (data.get('checklist_context') or {}).get('inputs') or {}
    source = data.get('source') or {}
    blob = {'schema_version': 2, 'title': data.get('title') or '',
            'review': {'review_id': source.get('review_id', ''),
                       'fingerprint': source.get('fingerprint', '')},
            'hashes': {'board': (inputs.get('board') or {}).get('sha256', ''),
                       'schematic': (inputs.get('schematic') or {}).get('sha256', ''),
                       'specification': '', 'decision_sheet': '', 'findings_review': '',
                       'decision_record': '', 'owner_statements': '', 'model_map': '',
                       'model_check': '', 'fiducial_check': '', 'holes_check': ''},
            'has_board': data.get('board') is not None,
            'has_schematic': bool(data.get('schematic_review')),
            'has_kicad': bool(data.get('kicad_review')),
            'specification': None, 'questions': None, 'decisions': None, 'statements': None,
            'models': None, 'board_checks': []}
    if data.get('findings_review'):
        blob['hashes']['findings_review'] = data['findings_review'].get('review_id', '')
    references = _references(data)
    rec = _role(context_inputs, policy, 'specification_role')
    verification = _role(context_inputs, policy, 'verification_role')
    if rec is not None:
        spec = project_spec.read(_bound_text(rec), source=rec['name'])
        if verification:
            _apply_verification(spec, _verification(_bound_text(verification)), context_inputs,
                                blob['hashes']['board'], rec['sha256'])
        named = requirement_links.named_elements(spec['rows'], references)
        for row in spec['rows']:
            row['named'] = named[row['id']]
            row['decisions'] = []
            row['statements'] = []
        # A superseded row is kept and shown, but it is no longer an open
        # requirement: the headline counts the rows that still stand.
        standing = [row for row in spec['rows'] if row['superseded'] is None]
        not_verified = sum(1 for row in standing if row['verdict'] == project_spec.VERDICT)
        blob['specification'] = dict(
            spec, name=rec['name'], sha256=rec['sha256'],
            reverse=requirement_links.reverse_index(named),
            headline={'not_verified': not_verified, 'total': len(standing),
                      'superseded': len(spec['rows']) - len(standing)},
            named_rows=sum(1 for row in spec['rows'] if row['named']),
            link_basis='named in the requirement text (not an approved allocation)')
        blob['hashes']['specification'] = rec['sha256']
    spec = blob['specification']
    rec = _role(context_inputs, policy, 'decision_sheet_role')
    if rec is not None:
        sheet = _bound_text(rec)
        blob['questions'] = {'name': rec['name'], 'sha256': rec['sha256'],
                             'rows': decision_sheet.first_questions(sheet, source=rec['name']),
                             'answered': decision_sheet.answered(sheet, source=rec['name'])}
        blob['hashes']['decision_sheet'] = rec['sha256']
    rec = _role(context_inputs, policy, 'decision_record_role')
    if rec is not None:
        blob['decisions'] = _decisions(rec, spec)
        blob['hashes']['decision_record'] = rec['sha256']
    rec = _role(context_inputs, policy, 'owner_statements_role')
    if rec is not None:
        blob['statements'] = _statements(rec, spec)
        blob['hashes']['owner_statements'] = rec['sha256']
    blob['models'] = _models(_role(context_inputs, policy, 'model_map_role'),
                             _role(context_inputs, policy, 'model_check_role'), data,
                             blob['hashes'])
    blob['board_checks'] = _board_checks(context_inputs, policy, blob['hashes'])
    return blob


def selection_payload(data):
    """The selection bus payload: the review page's own, or a board-only one.

    Without schematic evidence the board still takes a selection, so the
    requirement link works; the schematic pane then says no evidence is bound.
    """
    if data.get('component_selection'):
        return data['component_selection']
    board = data.get('board')
    if board is None:
        return None
    inputs = (data.get('checklist_context') or {}).get('inputs') or {}
    return {'schema_version': 1,
            'board_sha256': (inputs.get('board') or {}).get('sha256', ''),
            'schematic_sha256': (inputs.get('schematic') or {}).get('sha256', ''),
            'schematic_revision': '', 'components': [],
            'board_references': [c['reference'] for c in board.get('components', [])],
            'has_3d': bool((data.get('views3d') or {}).get('model'))}


def scope_html():
    """The board pane's ``Scope`` popover: the review page's own disclosure text."""
    title, note = page.scope_note()
    return ('<details class="wb-menu wb-scope" id="wb-scope"><summary class="wb-button" title="'
            + page._esc(title) + '">Scope</summary><div class="wb-menu-body"><strong>'
            + page._esc(title) + '</strong><p class="wb-scope-note">' + page._esc(note)
            + '</p></div></details>')


def write(root, prep, data, blob):
    """Write ``workbench.html`` into the preparation from the owned template."""
    from . import schematic
    from .schematic_workspace import selection_html
    template = page._load('workbench.html')
    for marker in MARKERS:
        if template.count(marker) != 1:
            raise ValueError('Workbench template lost or duplicated a whole-line marker: ' + marker)
    has_board = data.get('board') is not None
    base_css = page._load('release_review.html').split('<style>', 1)[1] \
        .split(page.BOARD_CSS_MARKER, 1)[0]
    board_css = '\n'.join(page._load(name) for name in page.BOARD_CSS_FILES) \
        + '\n' + page._load('review_theme.css')
    payload = selection_payload(data)
    encoded = json.dumps(blob, separators=(',', ':'), ensure_ascii=False).replace('</', '<\\/')
    replacements = {
        BASE_CSS_MARKER: base_css,
        BOARD_CSS_MARKER: board_css,
        SHELL_CSS_MARKER: page._load('workbench.css')+'\n'+page._load('agent_chat.css'),
        SCHEMATIC_MARKER: (schematic.render(data['schematic_review'])
                           if data.get('schematic_review') else NO_SCHEMATIC),
        SCOPE_MARKER: scope_html() if has_board else '',
        BOARD_MARKER: page.board_fragment() if has_board else NO_BOARD,
        GUARD_MARKER: page._load('download_guard.js'),
        BLOBS_MARKER: page.board_blob_lines(data),
        DATA_MARKER: '<script type="application/json" id="workbench-data">' + encoded + '</script>',
        BOARD_ASSETS_MARKER: ('\n'.join(page._load(name) for name in page.BOARD_ASSET_FILES)
                              if has_board else ''),
        VIEWS3D_MARKER: (page._views3d_html(data.get('views3d') or {}, data.get('board'))
                         if has_board else ''),
        SELECTION_MARKER: selection_html(payload) if payload else '',
        SCRIPT_MARKER: page._load('workbench.js')+'\n'+page._load('agent_chat.js'),
        CHAT_MARKER: page._load('agent_chat.html'),
    }
    # One pass over the template's own lines: a marker is a whole line of the
    # template, so text inside a substituted fragment is never read as one.
    lines = []
    seen = set()
    for line in template.split('\n'):
        marker = next((m for m in MARKERS if m in line), None)
        if marker is None:
            lines.append(line)
            continue
        seen.add(marker)
        lines.append(line.replace(marker, replacements[marker]))
    if seen != set(MARKERS):
        raise ValueError('A workbench template marker was not substituted')
    text = '\n'.join(lines)
    for marker in MARKERS:
        if marker in text:
            raise ValueError('A workbench template marker survived substitution: ' + marker)
    if '<iframe' in text.lower():
        raise ValueError('The workbench page must never embed another page')
    out = Path(prep) / PAGE_NAME
    out.write_text(text, encoding='utf-8')
    return out


def _check_file(name, path, contract):
    """Read one file the way the page will, before anything is written.

    Returns what the bind report says about it.  A file the page could not
    show is refused here rather than at the next refresh.
    """
    text = path.read_bytes().decode('utf-8')
    if name == 'specification':
        spec = project_spec.read(text, source=path.name)
        return {'requirements': len(spec['rows']), 'revision': spec['revision'],
                'open_rows': spec['open_rows'], 'superseded_rows': spec['superseded_rows'],
                'reader_notes': len(spec['notes'])}
    if name == 'verification':
        return {'requirements': len(_verification(text)['rows'])}
    if name == 'decision_sheet':
        return {'first_questions': len(decision_sheet.first_questions(text, source=path.name)),
                'answered': len(decision_sheet.answered(text, source=path.name)['rows'])}
    if name == 'decisions':
        record = decision_record.parse(text, source=path.name)
        return {'decisions': [item['id'] for item in record['decisions']],
                'not_decided': len((record['not_decided'] or {}).get('rows', []))}
    if name == 'statements':
        return {'statements': len(owner_statements.parse(text, source=path.name)['rows'])}
    if name == 'model_map':
        model_map = model_status.read_map(text, source=path.name)
        return {'entries': len(model_map['entries']), 'missing': model_map['missing']}
    board = contract['inputs'].get('board') or {}
    if name in ('fiducial_check', 'holes_check'):
        report = board_checks.read(text, source=path.name, board_sha256=board.get('sha256'),
                                   kind=BOARD_CHECKS[ROLES[name][1]])
        return {'verdict': report['verdict'], 'exit_code': report['exit_code'],
                'findings': len(report['findings']), 'not_verified': len(report['not_verified']),
                'summary': report['summary'], 'review_status': report['review_status']}
    check = model_status.read_check(text, source=path.name, board_sha256=board.get('sha256'))
    return {'parts': check['counts']['parts'], 'mismatch': check['counts']['mismatch'],
            'not_checked': check['counts']['not_checked'], 'pass': check['counts']['pass'],
            'mismatches': len(check['mismatches'])}


def _replace_both(files):
    """Write every ``(path, bytes)`` or none of them.

    Each file is written in full beside its target first; only when all are on
    disk is each moved over its target.  A full disk therefore fails while the
    targets still hold their previous bytes -- writing in place truncates the
    policy before it finds out there is no room for the new one (measured: a
    bind on a volume with no free space left a pinned policy of zero bytes).
    """
    staged = []
    try:
        for path, data in files:
            temporary = path.with_name(path.name + '.binding')
            staged.append((temporary, path))
            temporary.write_bytes(data)
            if temporary.read_bytes() != data:
                raise OSError('could not write ' + temporary.name + ' in full')
    except OSError:
        for temporary, _ in staged:
            try:
                temporary.unlink()
            except OSError:
                pass
        raise
    for temporary, path in staged:
        os.replace(temporary, path)


def _previous_revision(root, record):
    """The revision of the specification bound before, when that file still reads."""
    from .build import local
    try:
        path = local(root, record['path'])
        return project_spec.load(path)['revision']
    except (OSError, ValueError, KeyError):
        return None


def _register_checks(policy, names, report):
    """Add one reuse-evidence check per named board check report; see the module docstring.

    Returns what the bind report says: one row per named report with ``added``
    (``False`` when the policy already had a check for that role), and whether
    the gate had to be added.  Nothing is ever removed or rewritten.
    """
    gate = board_checks.GATE
    gate_added = not any(item.get('id') == gate['id'] for item in policy.get('gates', []))
    if gate_added:
        policy.setdefault('gates', []).append(dict(gate))
    checks = policy.setdefault('checks', [])
    rows = []
    for name in names:
        role = ROLES[name][1]
        existing = next((item for item in checks if item.get('mode') == 'reuse_evidence'
                         and item.get('role') == role), None)
        if existing is None:
            existing = {'id': board_checks.check_id(role), 'gate': gate['id'],
                        'mode': 'reuse_evidence', 'role': role,
                        'description': board_checks.KINDS[BOARD_CHECKS[role]]}
            if any(item.get('id') == existing['id'] for item in checks):
                raise ValueError('The policy already has another check called ' + existing['id'])
            checks.append(existing)
            added = True
        else:
            added = False
        rows.append({'id': existing['id'], 'gate': existing['gate'], 'role': role, 'added': added,
                     'status': report[name]['review_status']})
    return rows, gate_added


def bind(root, specification=None, sheet=None, source='review-source.json', decisions=None,
         statements=None, model_map=None, model_check=None, fiducial_check=None,
         holes_check=None, gate_checks=False, verification=None, clear_verification=False):
    """Declare the workbench's files as hash-pinned inputs; see the module docstring.

    Every named file is read once, the way the page will read it, before
    anything is written.  The result has one entry per role that was named:
    its record now, ``previous`` (the record it replaced, or ``None``) and
    ``changed``.  For the specification a switch of file or revision is said
    in so many words (``revision``, ``previous_revision``).  ``gate_checks``
    also registers the named board check reports as review checks
    (``checks_registered`` in the result).
    """
    from .build import local, record, sha
    root = Path(root).resolve()
    contract_path = local(root, source)
    contract = json.loads(contract_path.read_bytes())
    given = {'specification': specification, 'decision_sheet': sheet, 'decisions': decisions,
             'statements': statements, 'model_map': model_map, 'model_check': model_check,
             'fiducial_check': fiducial_check, 'holes_check': holes_check,
             'verification': verification}
    given = {name: value for name, value in given.items() if value}
    if verification and clear_verification:
        raise ValueError('Bind verification or clear it, not both')
    if not given and not clear_verification:
        raise ValueError('Nothing to bind: name at least one file')
    if 'specification' not in given and SPECIFICATION_ROLE not in contract.get('inputs', {}):
        raise ValueError('No project specification is bound yet: name one with --specification')
    paths = {name: local(root, value) for name, value in given.items()}
    gated = [name for name in ROLES if name in paths and ROLES[name][1] in BOARD_CHECKS]
    if gate_checks and not gated:
        raise ValueError('--gate-checks registers the board check reports named in the same '
                         'command: name one with --fiducial-check or --holes-check')
    report = {}
    # the model check is read against the map it will be shown with
    for name in ROLES:
        if name not in paths:
            continue
        report[name] = _check_file(name, paths[name], contract)
    if gate_checks:
        for name in gated:
            if report[name]['review_status'] is None:
                raise ValueError(paths[name].name + ' does not state its result as a review '
                                 'status: run the check again, then bind it with --gate-checks')
    if 'model_check' in paths:
        map_path = paths.get('model_map')
        if map_path is None and MODEL_MAP_ROLE in contract['inputs']:
            map_path = local(root, contract['inputs'][MODEL_MAP_ROLE]['path'])
        if map_path is not None:
            board = contract['inputs'].get('board') or {}
            model_status.read_check(paths['model_check'].read_bytes().decode('utf-8'),
                                    source=paths['model_check'].name,
                                    board_sha256=board.get('sha256'), map_sha256=sha(map_path))
    policy_record = contract['policy']
    policy_path = local(root, policy_record['path'])
    if sha(policy_path) != policy_record['sha256']:
        raise ValueError('Source hash mismatch: ' + policy_record['path'])
    policy = json.loads(policy_path.read_bytes())
    page_policy = policy.setdefault('page', {})
    page_policy['workbench'] = True
    for name, path in paths.items():
        key, role = ROLES[name]
        previous = contract['inputs'].get(role)
        current = record(root, path)
        entry = dict(report[name], role=role, path=current['path'], sha256=current['sha256'],
                     previous=previous, changed=previous != current)
        if name == 'specification' and previous is not None and previous != current:
            entry['previous_revision'] = _previous_revision(root, previous)
            entry['switched_file'] = previous['path'] != current['path']
        contract['inputs'][role] = current
        page_policy[key] = role
        # a role rebound after a board change no longer belongs among the missing inputs
        if contract.get('missing_inputs'):
            contract['missing_inputs'] = [m for m in contract['missing_inputs'] if not str(m).startswith(role + ': ')]
        report[name] = entry
    cleared_verification = None
    if clear_verification:
        role = page_policy.pop('verification_role', None)
        if role:
            cleared_verification = contract['inputs'].pop(role, None)
    if page_policy.get('verification_role'):
        candidate_inputs = {role: dict(entry, path=local(root, entry['path']))
                            for role, entry in contract['inputs'].items()}
        spec_rec = _role(candidate_inputs, policy, 'specification_role')
        spec = project_spec.read(_bound_text(spec_rec), source=spec_rec['name'])
        verification_rec = _role(candidate_inputs, policy, 'verification_role')
        _apply_verification(spec, _verification(_bound_text(verification_rec)),
                            candidate_inputs, candidate_inputs['board']['sha256'],
                            spec_rec['sha256'])
    registered = _register_checks(policy, gated, report) if gate_checks else None
    encode = lambda value: (json.dumps(value, indent=2, ensure_ascii=False) + '\n').encode('utf-8')
    policy_bytes = encode(policy)
    contract['policy'] = {'path': policy_record['path'],
                          'sha256': hashlib.sha256(policy_bytes).hexdigest()}
    # The page is built around its chat: a project without a chat configuration gets one from the
    # machine's template here, and the result says whether the chat can start
    from .codex_chat import readiness, write_from_template
    written = write_from_template(root)
    ready, problems, providers = readiness(root)
    _replace_both(((policy_path, policy_bytes), (contract_path, encode(contract))))
    result = {'bound': report, 'policy': contract['policy']}
    if clear_verification: result['cleared_verification'] = cleared_verification
    if registered is not None:
        result['checks_registered'], result['gate_added'] = registered
    # the keys the first version of this command reported, kept for its callers
    if 'specification' in report:
        result['specification'] = contract['inputs'][SPECIFICATION_ROLE]
        result['requirements'] = report['specification']['requirements']
    result['decision_sheet'] = (contract['inputs'][DECISION_SHEET_ROLE]
                                if 'decision_sheet' in report else None)
    result['first_questions'] = (report['decision_sheet']['first_questions']
                                 if 'decision_sheet' in report else None)
    result['chat'] = dict(written, ready=ready, providers=providers, problems=problems)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Bind the files the EPDP page (product workbench) shows to a review.')
    commands = parser.add_subparsers(dest='command', required=True)
    binding = commands.add_parser(
        'bind', help='declare the named files as hash-pinned inputs; naming a role again '
                     'replaces its binding and reports the previous one')
    binding.add_argument('--root', required=True, help='the review project root')
    binding.add_argument('--specification',
                         help='the project specification YAML, relative to the root')
    binding.add_argument('--decision-sheet', help='the owner decision sheet, relative to the root')
    binding.add_argument('--decisions',
                         help='the engineering decision record (Markdown), relative to the root')
    binding.add_argument('--statements',
                         help='the later owner statements (Markdown), relative to the root')
    binding.add_argument('--model-map', help='the 3D model map JSON, relative to the root')
    binding.add_argument('--model-check',
                         help='the model check result JSON, relative to the root')
    binding.add_argument('--fiducial-check',
                         help='the fiducial check report JSON (verify.fiducials), relative to '
                              'the root')
    binding.add_argument('--holes-check',
                         help='the holes check report JSON (verify.holes), relative to the root')
    assessments = binding.add_mutually_exclusive_group()
    assessments.add_argument('--verification', help='requirement assessment JSON, relative to the root')
    assessments.add_argument('--clear-verification', action='store_true',
                             help='unbind requirement assessments; rows return to not_verified')
    binding.add_argument('--gate-checks', action='store_true',
                         help='also register the board check reports named here as review '
                              'checks, so their result counts in kfr review status (changes '
                              'the check list of the policy; never done unasked)')
    binding.add_argument('--source', default='review-source.json',
                         help='the review source contract (default: review-source.json)')
    args = parser.parse_args(argv)
    try:
        result = bind(args.root, args.specification, args.decision_sheet, args.source,
                      decisions=args.decisions, statements=args.statements,
                      model_map=args.model_map, model_check=args.model_check,
                      fiducial_check=args.fiducial_check, holes_check=args.holes_check,
                      gate_checks=args.gate_checks, verification=args.verification,
                      clear_verification=args.clear_verification)
    except (OSError, ValueError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

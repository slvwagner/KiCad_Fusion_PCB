"""Assemble the product workbench page beside the combined review page.

The workbench is a second page of the SAME preparation: one fixed-height shell
(gates, what waits on the owner, specification, inspector, plan/findings/cost)
around the live viewers the review page already owns.  It forks no viewer code:
the board DOM is sliced out of the owned review template, the board, findings,
3D and schematic modules and their data blobs are the ones ``page.py`` emits,
and selection runs through the existing component-selection bus.  Same doctrine
as the review page: an owned template, whole-line markers each replaced by one
complete statement, loud failure on a lost or surviving marker, no iframe,
nothing computed in the browser.

What the shell adds is read at build time from two ordinary declared inputs,
named by the policy (``page.specification_role``, ``page.decision_sheet_role``)
and therefore hash-bound like every other input: a changed file fails the next
refresh until it is bound again.  The link between a requirement and the design
is the literal one of ``requirement_links`` and is labelled as such.  Not built
here: recording a decision, a plan, a cost record, chat, gate records -- the
page states each as empty rather than drawing it.

python -m kicad_fusion.review.workbench bind --root <project>
    --specification <file> [--decision-sheet <file>] [--source review-source.json]

``bind`` declares the files as inputs with their sha256, opts the policy in
(``page.workbench``) and re-pins the policy record.  Exit 0, or 2 when a file
is missing, outside the root or unreadable.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

from . import decision_sheet, page, project_spec, requirement_links

SPECIFICATION_ROLE = 'project_specification'
DECISION_SHEET_ROLE = 'decision_sheet'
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
MARKERS = (BASE_CSS_MARKER, BOARD_CSS_MARKER, SHELL_CSS_MARKER, SCHEMATIC_MARKER,
           SCOPE_MARKER, BOARD_MARKER, GUARD_MARKER, BLOBS_MARKER, DATA_MARKER, BOARD_ASSETS_MARKER,
           VIEWS3D_MARKER, SELECTION_MARKER, SCRIPT_MARKER)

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


def _references(data):
    """Designators that exist in the bound design: board first, then schematic."""
    names = []
    for component in (data.get('board') or {}).get('components') or []:
        names.append(str(component.get('reference') or ''))
    for component in (data.get('component_selection') or {}).get('components') or []:
        names.append(str(component.get('reference') or ''))
    return [name for name in dict.fromkeys(names) if name and name not in ('None', '?')]


def model(context_inputs, policy, data):
    """The workbench blob, built only from delivered, hash-checked copies.

    ``specification`` and ``questions`` are ``None`` when the policy names no
    role for them; the page then says so.  A declared file that cannot be read
    raises ``ValueError`` like every other declared input -- no partial page.
    """
    inputs = (data.get('checklist_context') or {}).get('inputs') or {}
    source = data.get('source') or {}
    blob = {'schema_version': 1, 'title': data.get('title') or '',
            'review': {'review_id': source.get('review_id', ''),
                       'fingerprint': source.get('fingerprint', '')},
            'hashes': {'board': (inputs.get('board') or {}).get('sha256', ''),
                       'schematic': (inputs.get('schematic') or {}).get('sha256', ''),
                       'specification': '', 'decision_sheet': '', 'findings_review': ''},
            'has_board': data.get('board') is not None,
            'has_schematic': bool(data.get('schematic_review')),
            'has_kicad': bool(data.get('kicad_review')),
            'specification': None, 'questions': None}
    if data.get('findings_review'):
        blob['hashes']['findings_review'] = data['findings_review'].get('review_id', '')
    references = _references(data)
    rec = _role(context_inputs, policy, 'specification_role')
    if rec is not None:
        spec = project_spec.read(_bound_text(rec), source=rec['name'])
        named = requirement_links.named_elements(spec['rows'], references)
        for row in spec['rows']:
            row['named'] = named[row['id']]
        total = len(spec['rows'])
        not_verified = sum(1 for row in spec['rows'] if row['verdict'] == project_spec.VERDICT)
        blob['specification'] = dict(
            spec, name=rec['name'], sha256=rec['sha256'],
            reverse=requirement_links.reverse_index(named),
            headline={'not_verified': not_verified, 'total': total},
            named_rows=sum(1 for row in spec['rows'] if row['named']),
            link_basis='named in the requirement text (not an approved allocation)')
        blob['hashes']['specification'] = rec['sha256']
    rec = _role(context_inputs, policy, 'decision_sheet_role')
    if rec is not None:
        blob['questions'] = {'name': rec['name'], 'sha256': rec['sha256'],
                             'rows': decision_sheet.first_questions(_bound_text(rec),
                                                                    source=rec['name'])}
        blob['hashes']['decision_sheet'] = rec['sha256']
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
        SHELL_CSS_MARKER: page._load('workbench.css'),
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
        SCRIPT_MARKER: page._load('workbench.js'),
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


def bind(root, specification, sheet=None, source='review-source.json'):
    """Declare the specification (and decision sheet) as hash-pinned inputs.

    Both files are read once before anything is written, so a file the page
    could not show is refused here rather than at the next refresh.
    """
    from .build import local, record, sha
    root = Path(root).resolve()
    contract_path = local(root, source)
    contract = json.loads(contract_path.read_bytes())
    spec_path = local(root, specification)
    spec = project_spec.load(spec_path)
    sheet_path = None
    questions = None
    if sheet:
        sheet_path = local(root, sheet)
        questions = decision_sheet.first_questions(
            sheet_path.read_bytes().decode('utf-8'), source=sheet_path.name)
    policy_record = contract['policy']
    policy_path = local(root, policy_record['path'])
    if sha(policy_path) != policy_record['sha256']:
        raise ValueError('Source hash mismatch: ' + policy_record['path'])
    policy = json.loads(policy_path.read_bytes())
    contract['inputs'][SPECIFICATION_ROLE] = record(root, spec_path)
    page_policy = policy.setdefault('page', {})
    page_policy['workbench'] = True
    page_policy['specification_role'] = SPECIFICATION_ROLE
    if sheet_path is not None:
        contract['inputs'][DECISION_SHEET_ROLE] = record(root, sheet_path)
        page_policy['decision_sheet_role'] = DECISION_SHEET_ROLE
    encode = lambda value: (json.dumps(value, indent=2, ensure_ascii=False) + '\n').encode('utf-8')
    policy_path.write_bytes(encode(policy))
    contract['policy'] = record(root, policy_path)
    contract_path.write_bytes(encode(contract))
    return {'specification': contract['inputs'][SPECIFICATION_ROLE],
            'requirements': len(spec['rows']),
            'decision_sheet': contract['inputs'].get(DECISION_SHEET_ROLE) if sheet_path else None,
            'first_questions': len(questions) if questions is not None else None,
            'policy': contract['policy']}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Bind a project specification to a review so the workbench page shows it.')
    commands = parser.add_subparsers(dest='command', required=True)
    binding = commands.add_parser('bind', help='declare the specification as a hash-pinned input')
    binding.add_argument('--root', required=True, help='the review project root')
    binding.add_argument('--specification', required=True,
                         help='the project specification YAML, relative to the root')
    binding.add_argument('--decision-sheet', help='the owner decision sheet, relative to the root')
    binding.add_argument('--source', default='review-source.json',
                         help='the review source contract (default: review-source.json)')
    args = parser.parse_args(argv)
    try:
        result = bind(args.root, args.specification, args.decision_sheet, args.source)
    except (OSError, ValueError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

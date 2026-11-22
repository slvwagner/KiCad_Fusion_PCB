"""Read a bound board check report for the EPDP page: fiducials for assembly, holes.

The page shows what a check tool reported and computes nothing: this module
reads the report of ``verify/fiducials.py`` or ``verify/holes.py`` the way the
page will show it, and refuses a report that cannot be trusted as the result
for the bound board (``ValueError``, which the build and ``bind`` turn into
exit 2):

- a report of a kind this page does not know;
- a report made for other board bytes than the bound board;
- a report whose own summary contradicts its content -- an exit code or a
  verdict that does not follow from its findings and ``not_verified`` rows.
  A result that says ``pass`` and lists a finding is not shown as either.

- a report whose ``status`` -- the word a review check reads when the report
  is registered as one (``workbench bind --gate-checks``) -- does not follow
  from its exit code.  The page and the review's status would otherwise say
  two different things about the same bytes.

The states are the tools': ``pass``, ``finding``, ``not_verified``, ``waived``
(an owner's exception, always shown with who and when) and ``not_required``.

``GATE`` is the review gate a registered board check belongs to, and
``check_id`` its id there.
"""

import json

from .. import readonly

__all__ = ['GATE', 'KINDS', 'NO_CHECK', 'check_id', 'read']

# the review gate of a board check that is registered as a review check
GATE = {'id': 'B0', 'title': 'Board checks'}

FIDUCIALS, HOLES = 'fiducials_check', 'holes_check'
KINDS = {FIDUCIALS: 'Fiducials for assembly', HOLES: 'Holes'}
NO_CHECK = 'not checked: no check result is bound to this review'
_EXIT = {'pass': 0, 'waived': 0, 'findings': 5, 'not_verified': 6}


def _fail(source, message):
    raise ValueError('%s: %s' % (source, message))


def _text(value):
    return value if isinstance(value, str) else ''


def check_id(role):
    """The id of the review check that reuses the report bound in ``role``."""
    return 'board_' + role.replace('_', '-')


def read(text, source='board check', board_sha256=None, kind=None):
    """The page model of one report; raises ``ValueError`` when it cannot be shown."""
    try:
        report = json.loads(text)
    except ValueError as error:
        _fail(source, 'not a readable check report (%s)' % error)
    if not isinstance(report, dict) or report.get('kind') not in KINDS:
        _fail(source, 'not a board check report this page knows (kind %r)'
              % (report.get('kind') if isinstance(report, dict) else None,))
    if kind is not None and report['kind'] != kind:
        _fail(source, 'is a %s report, bound where a %s report belongs' % (report['kind'], kind))
    if board_sha256 and report.get('board_sha256') != board_sha256:
        _fail(source, 'was made for another board (report %s, bound board %s); run the check '
                      'again on the bound board, then bind it again'
              % (str(report.get('board_sha256'))[:12], board_sha256[:12]))
    findings = report.get('findings')
    open_rows = report.get('not_verified')
    if not isinstance(findings, list) or not isinstance(open_rows, list):
        _fail(source, 'lists no findings and not_verified rows')
    verdict, code = report.get('verdict'), report.get('exit_code')
    expected = 'findings' if findings else 'not_verified' if open_rows else None
    if expected is None and verdict not in ('pass', 'waived'):
        _fail(source, 'verdict %r does not follow from a report without findings' % (verdict,))
    if expected is not None and verdict != expected:
        _fail(source, 'verdict %r contradicts its content (%d findings, %d not verified)'
              % (verdict, len(findings), len(open_rows)))
    if code != _EXIT[verdict]:
        _fail(source, 'exit code %r contradicts its verdict %r' % (code, verdict))
    # ``status`` is absent in a report written before the tools stated it; such
    # a report can be shown, and cannot be registered as a review check.
    status = report.get('status')
    if status is not None and status != readonly.check_status(code):
        _fail(source, 'status %r contradicts its exit code %r' % (status, code))
    if status is not None and not _text(report.get('finding')).strip():
        _fail(source, 'states a status without a finding sentence')
    model = {'kind': report['kind'], 'title': KINDS[report['kind']],
             'tool': _text(report.get('tool')), 'verdict': verdict, 'exit_code': code,
             'summary': _text(report.get('summary')),
             'review_status': status, 'review_finding': _text(report.get('finding')),
             'findings': [{'id': _text(item.get('id')), 'kind': _text(item.get('kind')),
                           'title': _text(item.get('title')),
                           'detail': _text(item.get('statement')),
                           'reference': item.get('reference') or None,
                           'side': item.get('side') or None}
                          for item in findings if isinstance(item, dict)],
             'not_verified': [(item['side'] + ' side: ' if item.get('side') else '')
                              + _text(item.get('reason'))
                              for item in open_rows if isinstance(item, dict)],
             'status': [], 'exception': None, 'rules_source': None, 'features': None}
    if len(model['findings']) != len(findings) or len(model['not_verified']) != len(open_rows):
        _fail(source, 'a finding or not_verified row is not an object')
    if report['kind'] == FIDUCIALS:
        sides = report.get('sides')
        if not isinstance(sides, dict) or set(sides) != {'top', 'bottom'}:
            _fail(source, 'states no result for the top and the bottom side')
        for side in ('top', 'bottom'):
            row = sides[side]
            state = row.get('status')
            if state not in ('pass', 'finding', 'not_verified', 'waived', 'not_required'):
                _fail(source, 'unknown side status %r' % (state,))
            model['status'].append({
                'label': side, 'state': state,
                'text': _text(row.get('statement')) or
                '%d of %s required fiducial(s) meet every stated clause; %d part(s) placed'
                % (row.get('fiducials_meeting_stated_clauses') or 0,
                   '?' if row.get('required') is None else row.get('required'),
                   row.get('placed_parts') or 0),
                'references': [str(item.get('reference')) for item in row.get('fiducials') or []
                               if isinstance(item, dict) and item.get('reference')]})
        exception = report.get('exception')
        if any(row['state'] == 'waived' for row in model['status']):
            if not (isinstance(exception, dict) and exception.get('counts')
                    and exception.get('authorized_by') and exception.get('date')):
                _fail(source, 'reports a waived side without a counting exception that names '
                              'who and when')
        if isinstance(exception, dict):
            model['exception'] = {key: exception.get(key) for key in
                                  ('record', 'authorized_by', 'date', 'reason', 'counts',
                                   'sides', 'gaps')}
        rules = (report.get('inputs') or {}).get('rules') or {}
        model['rules_source'] = rules.get('source')
        model['rules'] = {key: rules.get(key) for key in
                          ('required_per_side', 'min_copper_diameter_mm', 'min_mask_opening_mm',
                           'keep_clear_mm')}
    else:
        counts = report.get('counts')
        features = report.get('features')
        if not isinstance(counts, dict) or not isinstance(features, list):
            _fail(source, 'lists no hole features')
        model['counts'] = {key: counts.get(key) for key in
                           ('plated_drill', 'non_plated_drill', 'via', 'outline_cutout',
                            'in_drill_file', 'total')}
        model['features'] = [{'id': _text(item.get('id')), 'kind': _text(item.get('kind')),
                              'diameter_mm': item.get('diameter_mm'),
                              'reference': (item.get('owner') or {}).get('reference'),
                              'footprint': (item.get('owner') or {}).get('footprint'),
                              'layers': item.get('layers') or [],
                              'in_drill_file': bool(item.get('in_drill_file'))}
                             for item in features if isinstance(item, dict)]
        model['kinds'] = report.get('kinds') if isinstance(report.get('kinds'), dict) else {}
    return model

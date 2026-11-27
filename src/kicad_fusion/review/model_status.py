"""Read a model map and a model-fit check result for display, per reference.

Read-only, and **nothing is checked here**: every status, every measured value
and every reason on the page is the one the check tool wrote into its report.
This module only turns that report into rows a page can draw, and refuses a
report it cannot show whole.

Two inputs, both optional and both ordinary hash-bound files:

- the **model map** (``models`` with an ``@REFERENCE`` or a footprint-family key
  per entry, ``missing_models``, a free ``note``): where a model comes from, and
  which references are declared to have none;
- the **check result** (``parts`` with a ``checks`` mapping per reference,
  ``board_checks``, ``unmodelled``, ``summary``): per check a ``status`` that is
  ``pass``, ``mismatch`` or ``not checked: <reason>``, with the measured values
  beside it.

Evidence is bound to the bytes it was made about: a result whose recorded board
or model-map hash is not the hash of the board or map bound to the same review
is a ``ValueError`` -- a check of another board must never be shown as this
board's.  The report's own summary of mismatches is compared with the mismatches
of its parts as a multiset; a summary that disagrees with its parts is refused.
Any status outside the three above is refused as well.

Without a check result a part is *not checked*; without a model it has *no
model*, with the reason the map gives.  Neither is ever shown as a pass.
"""
import json

PASS, MISMATCH, NOT_CHECKED = 'pass', 'mismatch', 'not_checked'
STATE_TEXT = {PASS: 'pass', MISMATCH: 'mismatch', NOT_CHECKED: 'not checked'}
BOARD_REFERENCE = '(board)'
NO_CHECK = 'not checked: no model check result is bound to this review'
# The one value a reader looks at first, per check of the fit report; every
# other recorded value is listed under it.  (label, key, unit)
PRIMARY = {
    'file': ('sha256', 'sha256', ''),
    'scale': ('model extent / footprint extent', 'ratio', ''),
    'outline': ('share of the body inside the outline', 'body_inside_reference', ''),
    'centre': ('offset to the outline centre', 'offset_mm', 'mm'),
    'pads': ('copper pads reached', 'reached', ''),
    'orientation': ('pads reached per quarter turn', 'pads_reached_by_turn_deg', ''),
    'side': ('centre of volume above the surface', 'centre_of_volume_above_surface_mm', 'mm'),
    'seat': ('lowest point above the surface', 'seat_mm', 'mm'),
    'height': ('height above the surface', 'height_above_surface_mm', 'mm'),
}


def _number(value):
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, float):
        text = ('%.4f' % value).rstrip('0')
        text = text + '0' if text.endswith('.') else text
        return '0.0' if text in ('-0.0', '.0') else text
    return str(value)


def value_text(value):
    """One readable line for a recorded value of any JSON shape; nothing dropped."""
    if value is None:
        return 'none'
    if isinstance(value, dict):
        return ', '.join(str(key) + ': ' + value_text(item) for key, item in value.items()) or 'none'
    if isinstance(value, list):
        return ', '.join(value_text(item) for item in value) or 'none'
    return _number(value)


def state_of(status, source, where):
    """``(state, reason)`` of a report status; an unknown status is refused."""
    if status == 'pass':
        return PASS, ''
    if status == 'mismatch':
        return MISMATCH, ''
    if isinstance(status, str) and status.startswith('not checked'):
        return NOT_CHECKED, status[len('not checked'):].lstrip(': ').strip()
    raise ValueError('%s: %s has a status this page cannot show: %r' % (source, where, status))


def _check(name, record, source, where):
    if not isinstance(record, dict) or 'status' not in record:
        raise ValueError('%s: %s is not a check record with a status' % (source, where))
    state, reason = state_of(record['status'], source, where)
    values = [[str(key).replace('_', ' '), value_text(value)] for key, value in record.items()
              if key not in ('status', 'detail')]
    measured = ''
    primary = PRIMARY.get(name)
    if primary and primary[1] in record and record[primary[1]] is not None:
        text = value_text(record[primary[1]])
        if name == 'file':
            text = text[:12]
        if name == 'pads' and record.get('copper_pads') is not None:
            text += ' of ' + value_text(record['copper_pads'])
        measured = primary[0] + ': ' + text + (' ' + primary[2] if primary[2] else '')
    return {'name': name, 'state': state, 'status': STATE_TEXT[state], 'reason': reason,
            'detail': str(record.get('detail') or ''), 'measured': measured, 'values': values}


def _part_summary(checks):
    counts = {state: sum(1 for check in checks if check['state'] == state)
              for state in (PASS, MISMATCH, NOT_CHECKED)}
    total = len(checks)
    if counts[MISMATCH]:
        head = 'Does not fit: ' + '; '.join(
            check['name'] + (' (' + check['detail'] + ')' if check['detail'] else '')
            for check in checks if check['state'] == MISMATCH) + '.'
    elif counts[NOT_CHECKED]:
        head = 'No mismatch found, but ' + str(counts[NOT_CHECKED]) + ' of ' + str(total) \
            + ' checks could not be run.'
    else:
        head = 'Fits: all ' + str(total) + ' checks pass.'
    return head + ' ' + str(counts[PASS]) + ' pass, ' + str(counts[MISMATCH]) + ' mismatch, ' \
        + str(counts[NOT_CHECKED]) + ' not checked of ' + str(total) + '.', counts


def _thickness_text(record):
    parts = []
    if record.get('board_thickness_mm') is not None:
        parts.append('board file ' + _number(record['board_thickness_mm']) + ' mm')
    for stated in record.get('stated') or []:
        if not isinstance(stated, dict):
            continue
        text = 'stated by ' + str(stated.get('label', '?')) + ': ' \
            + _number(stated.get('thickness_mm')) + ' mm'
        if stated.get('board_minus_stated_mm') is not None:
            text += ' (board file differs by ' + _number(stated['board_minus_stated_mm']) + ' mm)'
        parts.append(text)
    return '; '.join(parts)


def read_map(text, source='<memory>'):
    """``{'note', 'entries': {key: {'file', 'sha256', 'footprint'}}, 'missing'}`` of a model map."""
    try:
        document = json.loads(text)
    except ValueError as error:
        raise ValueError(source + ': not JSON: ' + str(error))
    if not isinstance(document, dict) or document.get('schema_version') != 1:
        raise ValueError(source + ': model map declares no schema_version 1')
    models = document.get('models')
    if not isinstance(models, dict) or any(not isinstance(item, dict) for item in models.values()):
        raise ValueError(source + ': model map has no models mapping')
    missing = document.get('missing_models') or []
    if not isinstance(missing, list) or any(not isinstance(item, str) for item in missing):
        raise ValueError(source + ': missing_models is not a list of references')
    entries = {}
    for key, item in models.items():
        path = str(item.get('path') or '').replace('\\', '/')
        entries[key] = {'file': path.rsplit('/', 1)[-1], 'sha256': str(item.get('sha256') or ''),
                        'footprint': str(item.get('footprint') or '')}
    return {'note': str(document.get('note') or ''), 'entries': entries, 'missing': sorted(missing)}


def model_key(models, reference, footprint=''):
    """The model map key that applies to one placed part, or ``None``.

    One lookup for every reader of the map (this page, ``model_links``): a per-part entry
    ``@REFERENCE`` wins; otherwise a footprint-level entry keyed by the footprint name
    without its library prefix (``Lib:Name`` -> ``Name``)."""
    footprint = str(footprint or '').split(':', 1)[-1]
    for key in ('@' + str(reference), footprint):
        if key and key in models:
            return key
    return None


def map_source(model_map, reference, package=''):
    """Where the map says ``reference``'s model comes from.

    ``{'state': 'modelled' | 'no_model' | 'unknown', 'text', 'file', 'sha256'}``.
    """
    entries = model_map['entries']
    key = model_key(entries, reference, package)
    if key is not None:
        label = ('model map entry ' + key) if key.startswith('@') else ('model map entry for footprint ' + key)
        return {'state': 'modelled', 'text': label, 'file': entries[key]['file'],
                'sha256': entries[key]['sha256']}
    if reference in model_map['missing']:
        return {'state': 'no_model', 'file': '', 'sha256': '',
                'text': 'declared without a model in the model map (missing_models)'}
    return {'state': 'unknown', 'text': 'the model map has no entry for this reference',
            'file': '', 'sha256': ''}


def read_check(text, source='<memory>', board_sha256=None, map_sha256=None):
    """The display model of one model-fit report; see the module docstring.

    ``{'tool', 'scope', 'frame', 'exit_code', 'counts', 'parts': {reference:
    {...}}, 'unmodelled': {reference: {...}}, 'board_checks': [...],
    'mismatches': [...]}``.
    """
    try:
        document = json.loads(text)
    except ValueError as error:
        raise ValueError(source + ': not JSON: ' + str(error))
    if not isinstance(document, dict) or document.get('schema_version') != 1:
        raise ValueError(source + ': model check result declares no schema_version 1')
    parts = document.get('parts')
    if not isinstance(parts, list):
        raise ValueError(source + ': model check result has no parts list')
    recorded_board = (document.get('board') or {}).get('sha256')
    if board_sha256 is not None and recorded_board != board_sha256:
        raise ValueError(source + ': the model check result was made for another board')
    recorded_map = (document.get('model_map') or {}).get('sha256')
    if map_sha256 is not None and recorded_map is not None and recorded_map != map_sha256:
        raise ValueError(source + ': the model check result was made with another model map')
    out, mismatches, seen = {}, [], set()
    for index, part in enumerate(parts):
        reference = part.get('reference') if isinstance(part, dict) else None
        if not isinstance(reference, str) or not reference or reference in seen:
            raise ValueError('%s: part %d has no reference of its own' % (source, index))
        seen.add(reference)
        records = part.get('checks')
        if not isinstance(records, dict) or not records:
            raise ValueError('%s: part %s has no checks' % (source, reference))
        checks = [_check(name, record, source, reference + ' / ' + name)
                  for name, record in records.items()]
        summary, counts = _part_summary(checks)
        state = MISMATCH if counts[MISMATCH] else NOT_CHECKED if counts[NOT_CHECKED] else PASS
        stated, _ = state_of(part.get('status'), source, reference)
        if stated != state:
            raise ValueError('%s: part %s is reported %s but its checks say %s'
                             % (source, reference, STATE_TEXT[stated], STATE_TEXT[state]))
        model = part.get('model') if isinstance(part.get('model'), dict) else {}
        declared = str(model.get('declared_path') or '').replace('\\', '/')
        out[reference] = {'reference': reference, 'side': str(part.get('side') or ''),
                          'footprint': str(part.get('footprint') or ''), 'state': state,
                          'status': STATE_TEXT[state], 'source': str(part.get('source') or ''),
                          'file': declared.rsplit('/', 1)[-1],
                          'sha256': str(model.get('sha256') or ''),
                          'summary': summary, 'counts': counts, 'checks': checks}
        for check in checks:
            if check['state'] == MISMATCH:
                mismatches.append({'reference': reference, 'scope': 'part', 'check': check['name'],
                                   'detail': check['detail'] or check['measured'],
                                   'side': out[reference]['side']})
    board_checks = []
    for name, record in (document.get('board_checks') or {}).items():
        check = _check(name, record, source, 'board / ' + name)
        check['text'] = _thickness_text(record) if isinstance(record.get('stated'), list) \
            else str(record.get('note') or '')
        check['note'] = str(record.get('note') or '')
        board_checks.append(check)
        if check['state'] == MISMATCH:
            mismatches.append({'reference': '', 'scope': 'board', 'check': name,
                               'detail': check['text'] or check['detail'], 'side': ''})
    summary = document.get('summary') if isinstance(document.get('summary'), dict) else {}
    if 'mismatches' in summary:
        reported = sorted((str(item.get('reference')), str(item.get('check')))
                          for item in summary['mismatches'])
        found = sorted((item['reference'] or BOARD_REFERENCE, item['check']) for item in mismatches)
        if reported != found:
            raise ValueError(source + ': the summary of the model check result does not list '
                             'the mismatches of its parts')
    unmodelled = {}
    for item in document.get('unmodelled') or []:
        if isinstance(item, dict) and isinstance(item.get('reference'), str):
            unmodelled[item['reference']] = {'footprint': str(item.get('footprint') or ''),
                                            'side': str(item.get('side') or ''),
                                            'status': str(item.get('status') or '')}
    counts = {state: sum(1 for part in out.values() if part['state'] == state)
              for state in (PASS, MISMATCH, NOT_CHECKED)}
    counts['parts'] = len(out)
    counts['unmodelled'] = len(unmodelled)
    return {'tool': str(document.get('tool') or ''), 'scope': str(summary.get('scope') or ''),
            'frame': str(document.get('frame') or ''), 'exit_code': summary.get('exit_code'),
            'counts': counts, 'parts': out, 'unmodelled': unmodelled,
            'board_checks': board_checks, 'mismatches': mismatches}

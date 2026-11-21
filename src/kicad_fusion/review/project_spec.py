"""Read a project specification for display on the product workbench page.

Read-only.  The file is a YAML document of kind ``project_specification`` with a
``requirements`` list; it is parsed through the one grammar this package owns
(``ir.spec.parse_document`` with its opt-in flow reading), never a second YAML
reader.  Nothing here judges a requirement: no verification record is bound by
this reader, so **every row is reported ``not_verified``** and the headline says
so.  A row count that reads as progress would be the defect this module exists
to prevent; counts are kept per status and per origin and never merged.

A row whose status is ``superseded`` is no longer an open requirement: it is
kept, marked, linked to the row named in ``superseded_by`` and left out of the
headline, whose total is the rows that still stand.  ``source.decided`` (who
took the decision behind a row) and ``source.wording`` (who wrote the sentence)
are passed through with a plain reading of the two values the grammar defines;
any other value is shown as written.

Anything the reader does not understand is a ``ValueError`` naming the file --
a specification shown half-read is worse than one not shown.
"""
import re
from pathlib import Path

from ..ir.spec import SpecError, parse_document

KIND = 'project_specification'
OWNER_ORIGIN = 'stated-by-owner'
AGENT_ORIGIN = 'proposed-by-agent'
VERDICT = 'not_verified'
SUPERSEDED = 'superseded'
DECIDED_TEXT = {'owner': 'your decision',
                'owner-on-recommendation': 'your decision on recommendation'}
_PREVIOUS_STATUS = re.compile(r'(r\d+)_status$')


def _text(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, float) and value == int(value):
        return str(int(value))
    return str(value)


def _any_text(value):
    if isinstance(value, dict):
        return value_text(value)
    if isinstance(value, list):
        return ', '.join(_any_text(item) for item in value)
    return _text(value)


def value_text(value):
    """One readable line for a requirement's ``value``; ``''`` when it has none.

    ``{nominal, unit}``, ``{min, max, unit}`` and one-sided limits get their
    usual notation; any other key is listed after them, nothing dropped.
    """
    if value is None:
        return ''
    if not isinstance(value, dict):
        return _any_text(value)
    rest = {k: v for k, v in value.items() if k not in ('nominal', 'min', 'max', 'unit')}
    parts = []
    if 'nominal' in value:
        parts.append(_text(value['nominal']))
    if 'min' in value and 'max' in value:
        parts.append(_text(value['min']) + ' to ' + _text(value['max']))
    elif 'min' in value:
        parts.append('min ' + _text(value['min']))
    elif 'max' in value:
        parts.append('max ' + _text(value['max']))
    head = ' / '.join(parts)
    if 'unit' in value:
        if head:
            head += ' ' + _text(value['unit'])
        else:
            rest = dict({'unit': value['unit']}, **rest)
    tail = ', '.join(key + ' ' + _any_text(item) for key, item in rest.items())
    return ' · '.join(part for part in (head, tail) if part)


def origin_class(origin):
    """``owner`` / ``agent`` / ``other``: who the statement comes from."""
    if origin == OWNER_ORIGIN:
        return 'owner'
    if origin == AGENT_ORIGIN:
        return 'agent'
    return 'other'


def _row(item, source, seen):
    if not isinstance(item, dict):
        raise ValueError(source + ': a requirement is not a mapping')
    ident = item.get('id')
    if not isinstance(ident, str) or not ident:
        raise ValueError(source + ': a requirement has no id')
    if ident in seen:
        raise ValueError(source + ': duplicate requirement id ' + ident)
    seen.add(ident)
    statement = item.get('statement')
    if not isinstance(statement, str) or not statement.strip():
        raise ValueError(source + ': requirement ' + ident + ' has no statement')
    status = item.get('status')
    if not isinstance(status, str) or not status:
        raise ValueError(source + ': requirement ' + ident + ' has no status')
    origin_record = item.get('source')
    origin = origin_record.get('origin') if isinstance(origin_record, dict) else None
    if not isinstance(origin, str) or not origin:
        raise ValueError(source + ': requirement ' + ident + ' has no source.origin')
    verification = item.get('verification') or []
    if not isinstance(verification, list) or any(not isinstance(v, dict) for v in verification):
        raise ValueError(source + ': requirement ' + ident
                         + ' has a malformed verification list')
    refs = origin_record.get('ref')
    if refs is None:
        refs = []
    elif not isinstance(refs, list):
        refs = [refs]
    if any(isinstance(ref, (dict, list)) for ref in refs):
        raise ValueError(source + ': requirement ' + ident + ' has a malformed source.ref')
    decided = _text(origin_record.get('decided'))
    superseded = None
    if status == SUPERSEDED:
        previous = [(key, value) for key, value in item.items() if _PREVIOUS_STATUS.match(key)]
        superseded = {'by': _text(item.get('superseded_by')),
                      'reason': _text(item.get('superseded_reason')),
                      'previous_status': _text(previous[0][1]) if len(previous) == 1 else '',
                      'previous_revision': (_PREVIOUS_STATUS.match(previous[0][0]).group(1)
                                            if len(previous) == 1 else ''),
                      'known': False}
    elif item.get('superseded_by') is not None:
        raise ValueError(source + ': requirement ' + ident
                         + ' names a successor but its status is not ' + SUPERSEDED)
    return {'id': ident, 'kind': _text(item.get('kind')), 'statement': statement,
            'value': value_text(item.get('value')), 'status': status,
            'origin': origin, 'origin_class': origin_class(origin),
            'refs': [_text(ref) for ref in refs],
            'decided': decided, 'decided_text': DECIDED_TEXT.get(decided, decided),
            'wording': _text(origin_record.get('wording')),
            'superseded': superseded,
            'priority': _text(item.get('priority')), 'rationale': _text(item.get('rationale')),
            'criteria': [{'method': _text(v.get('method')), 'stage': _text(v.get('stage')),
                          'criterion': _text(v.get('criterion'))} for v in verification],
            'verdict': VERDICT}


def _references(document, source):
    """``[{'id', 'path', 'what'}]`` of the document's ``references`` list, as written."""
    references = document.get('references')
    if references is None:
        return []
    if not isinstance(references, list) or any(not isinstance(item, dict) for item in references):
        raise ValueError(source + ': references is not a list of mappings')
    return [{'id': _text(item.get('id')), 'path': _text(item.get('path')),
             'what': _text(item.get('what'))} for item in references if item.get('id')]


def _profiles(document, source):
    profiles = document.get('profiles')
    if profiles is None:
        return []
    if not isinstance(profiles, dict):
        raise ValueError(source + ': profiles is not a mapping')
    rows = []
    for name, value in profiles.items():
        state = ''
        if isinstance(value, dict) and 'state' in value:
            state = _text(value['state'])
            text = state
        elif isinstance(value, dict):
            text = ', '.join(key + ' ' + _text(item) for key, item in value.items()
                             if not isinstance(item, (dict, list)))
        else:
            text = _any_text(value)
        rows.append({'name': name, 'text': text, 'state': state,
                     'open': text.strip().upper() in ('TBD', 'TBR')})
    return rows


def _count(rows, key):
    counts = {}
    for row in rows:
        counts[row[key]] = counts.get(row[key], 0) + 1
    return [{'name': name, 'count': counts[name]} for name in sorted(counts)]


def read(text, source='<memory>'):
    """The display model of one specification text.

    ``{'title', 'project', 'revision', 'draft', 'rows', 'counts': {'status',
    'origin', 'verdict', 'decided'}, 'open_rows', 'superseded_rows',
    'references', 'profiles', 'notes'}``.  ``counts['verdict']`` covers the rows
    that still stand; a superseded row has no verdict to give.  ``notes`` names
    each flow-mapping entry that was written without a value: valid YAML, read
    as YAML defines it, and listed so the reader of the page can see it.
    """
    notes = []
    try:
        document = parse_document(text, source=source, flow=True, notes=notes)
    except SpecError as error:
        raise ValueError(str(error))
    if not isinstance(document, dict) or document.get('kind') != KIND:
        raise ValueError(source + ': not a ' + KIND + ' document')
    if document.get('schema_version') != 1:
        raise ValueError(source + ': project specification declares no schema_version 1')
    requirements = document.get('requirements')
    if not isinstance(requirements, list):
        raise ValueError(source + ': the specification has no requirements list')
    seen = set()
    rows = [_row(item, source, seen) for item in requirements]
    for row in rows:
        if row['superseded'] is not None:
            row['superseded']['known'] = (row['superseded']['by'] in seen
                                          and row['superseded']['by'] != row['id'])
    standing = [row for row in rows if row['superseded'] is None]
    return {'title': _text(document.get('title')), 'project': _text(document.get('project')),
            'revision': _text(document.get('revision')), 'draft': bool(document.get('draft')),
            'rows': rows,
            'counts': {'status': _count(rows, 'status'), 'origin': _count(rows, 'origin'),
                       'verdict': _count(standing, 'verdict'),
                       'decided': _count([row for row in rows if row['decided']], 'decided')},
            'open_rows': len(standing), 'superseded_rows': len(rows) - len(standing),
            'references': _references(document, source),
            'profiles': _profiles(document, source), 'notes': notes}


def load(path):
    path = Path(path)
    return read(path.read_bytes().decode('utf-8'), source=path.name)

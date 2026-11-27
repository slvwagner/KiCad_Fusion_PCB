"""Write the next revision of a project specification with named rows superseded.

A specification draft (``kind: project_specification``) never deletes a row: a row
made obsolete is ``status: superseded`` and says why and what replaces it (the
draft's own convention). This writes a NEW file, the input unchanged, in which each
named row gets

    status: superseded
    superseded_by: <successor or null>
    superseded_reason: "<the reason given>"
    previous_status: <the status it had>

and the top-level ``revision:`` is raised by one. The edit is line-based, so every
comment and every other byte of the file is kept; the result is parsed again and must
differ from the input in exactly those rows' status keys and the revision number.
A row already superseded, or an id that is not a row, is refused.

    python -m kicad_fusion.review.spec_supersede IN.yaml OUT.yaml --rows REQ-A REQ-B
        --reason TEXT [--superseded-by ID] [--note TEXT]

Exit codes: 0 written, 2 bad input.
"""
import argparse
import json
import re
import sys
from pathlib import Path

from ..ir.spec import SpecError, parse_document


def _load(text):
    """The specification as the review page reads it: the repository's own YAML dialect
    (``ir.spec.parse_document`` with flow reading), never a second YAML parser."""
    return parse_document(text, source='<specification>', flow=True)


#: a requirement row's first line ('  - id: REQ-...'); split so no 'letter:backslash' appears
ROW_ID = r'^\s*-\s+id' + ':' + r'\s*'
REVISION_LINE = r'^revision' + ':' + r'\s*(\d+)\s*$'


def _rows(document):
    return {r['id']: r for r in document.get('requirements', []) if isinstance(r, dict) and 'id' in r}


def supersede(text, rows, reason, superseded_by=None, note=None):
    lines = text.splitlines(keepends=True)
    before = _load(text)
    existing = _rows(before)
    missing = [r for r in rows if r not in existing]
    if missing:
        raise ValueError('not rows of this specification: ' + ', '.join(missing))
    done = [r for r in rows if existing[r].get('status') == 'superseded']
    if done:
        raise ValueError('already superseded: ' + ', '.join(done))
    quoted = json.dumps(reason, ensure_ascii=False)
    for row in rows:
        start = next(i for i, l in enumerate(lines) if re.match(ROW_ID + re.escape(row) + r'\s*$', l))
        indent = len(lines[start]) - len(lines[start].lstrip(' -'))
        end = next((i for i in range(start + 1, len(lines))
                    if re.match(ROW_ID, lines[i]) or (lines[i].strip() and len(lines[i]) - len(lines[i].lstrip()) < indent)),
                   len(lines))
        status_at = [i for i in range(start, end) if re.match((r'^\s{%d}status' % indent) + ':' + r'\s*\S', lines[i])]
        if len(status_at) != 1:
            raise ValueError(f'{row}: expected one status line')
        i = status_at[0]
        old = lines[i].split(':', 1)[1].strip()
        pad = ' ' * indent
        lines[i:i + 1] = [f'{pad}status: superseded\n',
                          f'{pad}superseded_by: {superseded_by if superseded_by else "null"}\n',
                          f'{pad}superseded_reason: {quoted}\n',
                          f'{pad}previous_status: {old}\n']
    rev = [i for i, l in enumerate(lines) if re.match(REVISION_LINE, l)]
    if len(rev) != 1:
        raise ValueError('expected one top-level revision line')
    number = int(lines[rev[0]].split(':')[1]) + 1
    lines[rev[0]] = f'revision: {number}\n'
    if note:
        lines.insert(0, f'# Revision {number}: {note}\n')
    out = ''.join(lines)
    after = _load(out)
    a, b = _rows(before), _rows(after)
    if set(a) != set(b):
        raise ValueError('row set changed')
    for rid in a:
        x, y = dict(a[rid]), dict(b[rid])
        if rid in rows:
            for key in ('status', 'superseded_by', 'superseded_reason', 'previous_status'):
                x.pop(key, None); y.pop(key, None)
        if x != y:
            raise ValueError(f'{rid} changed beyond its status')
    rest_before = {k: v for k, v in before.items() if k not in ('requirements', 'revision')}
    rest_after = {k: v for k, v in after.items() if k not in ('requirements', 'revision')}
    if rest_before != rest_after:
        raise ValueError('content outside the rows changed')
    return out, dict(revision=number, superseded=list(rows))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('input'); p.add_argument('output')
    p.add_argument('--rows', nargs='+', required=True); p.add_argument('--reason', required=True)
    p.add_argument('--superseded-by'); p.add_argument('--note')
    a = p.parse_args(argv)
    try:
        out = Path(a.output)
        if out.exists():
            raise ValueError('output exists; a revision is a new file')
        text, report = supersede(Path(a.input).read_text(encoding='utf-8'), a.rows, a.reason, a.superseded_by, a.note)
        out.write_text(text, encoding='utf-8', newline='\n')
        print(json.dumps(report))
        return 0
    except (ValueError, OSError, SpecError) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())

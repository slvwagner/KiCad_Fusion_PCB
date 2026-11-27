"""Write the next revision of a project specification from a declared list of edits.

Every edit names WHERE it applies (a requirement row by id, or a top-level section such as
``interfaces`` or ``references``) and WHAT changes, as exact text. Line-based, so every
comment and every untouched byte stays; the result is parsed again and every row and
top-level section that no edit names must be identical to the input. Operations:

- ``{"op": "replace", "scope": ID-or-section, "find": text, "replace": text, "count": n}``
  -- ``find`` must occur exactly ``count`` times inside the scope (default 1);
- ``{"op": "supersede", "rows": [...], "reason": text, "superseded_by": id-or-null}``
  -- as ``review.spec_supersede``;
- ``{"op": "add_after", "scope": row-id, "text": yaml-lines}`` -- inserts new rows after
  a row; the ids they introduce must be new;
- ``{"op": "append", "scope": section, "text": yaml-lines}`` -- appends list items at the
  end of a top-level list section (e.g. a new reference).

The top-level ``revision`` is raised by one and a header comment line names the change.

    python -m kicad_fusion.review.spec_revise IN.yaml OUT.yaml --edits EDITS.json --note TEXT

Exit codes: 0 written, 2 bad input or an edit that does not apply exactly.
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

from .spec_supersede import supersede, _rows


#: a requirement row's first line ('  - id: REQ-...'); split so no 'letter:backslash' appears
ROW_ID = r'^\s*-\s+id' + ':' + r'\s*'
REVISION_LINE = r'^revision' + ':' + r'\s*(\d+)\s*$'


def _row_span(lines, row):
    start = [i for i, l in enumerate(lines) if re.match(ROW_ID + re.escape(row) + r'\s*$', l)]
    if len(start) != 1:
        raise ValueError(f'row {row}: expected one, found {len(start)}')
    s = start[0]
    indent = len(lines[s]) - len(lines[s].lstrip())
    e = s + 1
    while e < len(lines):
        l = lines[e]
        if l.strip() and (len(l) - len(l.lstrip())) <= indent and not l.lstrip().startswith('#'):
            break
        e += 1
    return s, e


def _section_span(lines, name):
    start = [i for i, l in enumerate(lines) if re.match(r'^' + re.escape(name) + r':', l)]
    if len(start) != 1:
        raise ValueError(f'section {name}: expected one, found {len(start)}')
    s = start[0]
    e = s + 1
    while e < len(lines) and not re.match(r'^[A-Za-z_]', lines[e]):
        e += 1
    return s, e


def _span(lines, scope, sections):
    return _section_span(lines, scope) if scope in sections else _row_span(lines, scope)


def revise(text, edits, note):
    before = _load(text)
    sections = set(before)
    touched_rows, touched_sections = set(), set()
    report = []
    for edit in edits:
        op = edit['op']
        if op == 'supersede':
            # supersede() raises the revision itself; undo that here, it is raised once below
            text, _ = supersede(text, edit['rows'], edit['reason'], edit.get('superseded_by'))
            text = re.sub(REVISION_LINE, lambda m: f'revision: {int(m.group(1)) - 1}', text, count=1, flags=re.M)
            touched_rows.update(edit['rows']); report.append(dict(op=op, rows=edit['rows']))
            continue
        lines = text.splitlines(keepends=True)
        scope = edit['scope']
        s, e = _span(lines, scope, sections)
        (touched_sections if scope in sections else touched_rows).add(scope)
        if op == 'replace':
            block = ''.join(lines[s:e])
            n = block.count(edit['find'])
            want = edit.get('count', 1)
            if n != want:
                raise ValueError(f'{scope}: "{edit["find"][:60]}" occurs {n} times, expected {want}')
            lines[s:e] = [block.replace(edit['find'], edit['replace'])]
        elif op in ('add_after', 'append'):
            add = edit['text'] if edit['text'].endswith('\n') else edit['text'] + '\n'
            if op == 'add_after':
                if scope in sections:
                    raise ValueError('add_after takes a row id')
                new_ids = re.findall(ROW_ID + r'(\S+)', add, flags=re.M)
                clash = [i for i in new_ids if i in _rows(_load(text))]
                if clash:
                    raise ValueError('ids already used: ' + ', '.join(clash))
                touched_rows.update(new_ids)
            elif scope not in sections:
                raise ValueError('append takes a section')
            insert_at = e
            while insert_at > s and not lines[insert_at - 1].strip():
                insert_at -= 1
            lines[insert_at:insert_at] = [add]
        else:
            raise ValueError('unknown op ' + op)
        text = ''.join(lines)
        report.append(dict(op=op, scope=scope))
    m = re.search(REVISION_LINE, text, flags=re.M)
    if not m:
        raise ValueError('no top-level revision line')
    number = int(m.group(1)) + 1
    text = text[:m.start()] + f'revision: {number}' + text[m.end():]
    text = f'# Revision {number}: {note}\n' + text
    after = _load(text)
    a, b = _rows(before), _rows(after)
    for rid in set(a) | set(b):
        if rid in touched_rows:
            continue
        if a.get(rid) != b.get(rid):
            raise ValueError(f'row {rid} changed but no edit names it')
    for key in sections | set(after):
        if key in ('requirements', 'revision') or key in touched_sections:
            continue
        if before.get(key) != after.get(key):
            raise ValueError(f'section {key} changed but no edit names it')
    return text, dict(revision=number, edits=report)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('input'); p.add_argument('output')
    p.add_argument('--edits', required=True); p.add_argument('--note', required=True)
    a = p.parse_args(argv)
    try:
        out = Path(a.output)
        if out.exists():
            raise ValueError('output exists; a revision is a new file')
        edits = json.loads(Path(a.edits).read_text(encoding='utf-8'))
        text, report = revise(Path(a.input).read_text(encoding='utf-8'), edits, a.note)
        out.write_text(text, encoding='utf-8', newline='\n')
        print(json.dumps(report))
        return 0
    except (ValueError, OSError, KeyError, SpecError) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())

"""The product ledger: every specified feature, its gate, priority and build status.

One machine-readable source, ``product_ledger.json`` beside this module, for the
feature catalog of ``docs/product-spec.md`` section 5 and -- next -- for the
review page's per-gate subpages (``docs/plan.md``, Phase 9).  The spec's tables
are rendered from it between ``<!-- ledger:table <area> -->`` and
``<!-- /ledger:table -->`` markers, so the prose and the data cannot drift.

The status column describes **what this checkout can do**, not any board: a
review that shows it must bind the ledger by sha256 like any other input.

Each row's ``priority`` and ``status`` are enumerations; the human-readable
cells (``priority_text``, ``status_text``) must agree with them -- a cell that
says MUST over a NICE row is an invalid ledger, not a style choice.  A row
marked ``done`` names the repository files that carry it (``evidence``), and
the check refuses a done row whose evidence does not exist.

    python -m kicad_fusion.ledger [--spec docs/product-spec.md] [--check]

Exit codes follow the repository contract: 0 rendered / up to date, 5 a
rendered table is stale (``--check``), 2 the ledger itself is invalid.
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

LEDGER = Path(__file__).resolve().with_name('product_ledger.json')
REPO = Path(__file__).resolve().parents[2]

GATES = ('G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6', 'platform')
PRIORITIES = ('MUST', 'NICE')
STATUSES = {'done': 'Done', 'not_verified': 'NV', 'partial': 'Partial', 'missing': 'Missing'}
AREA_FIELDS = {'id', 'title', 'columns', 'trailer_rows'}
FEATURE_FIELDS = {'id', 'area', 'gate', 'statement', 'priority', 'priority_text', 'status',
                  'status_text', 'port', 'evidence'}
_ID = re.compile(r'^[A-Z]{2}-\d+$')
_OPEN = re.compile(r'^<!-- ledger:table (\S+) -->$')
_CLOSE = '<!-- /ledger:table -->'


class LedgerError(ValueError):
    """The ledger breaks its own schema; exit 2."""


def sha256():
    return hashlib.sha256(LEDGER.read_bytes()).hexdigest()


def load(path=LEDGER):
    ledger = json.loads(Path(path).read_text(encoding='utf-8'))
    validate(ledger)
    return ledger


def validate(ledger):
    """Raise ``LedgerError`` naming every problem, not just the first."""
    problems = []
    if ledger.get('schema_version') != 1:
        problems.append('schema_version must be 1')
    gate_ids = [g.get('id') for g in ledger.get('gates', [])]
    if tuple(gate_ids) != GATES:
        problems.append('gates must be exactly %s in order' % ', '.join(GATES))
    areas = {}
    for area in ledger.get('areas', []):
        extra = set(area) - AREA_FIELDS
        if extra or not {'id', 'title', 'columns'} <= set(area):
            problems.append('area %r: fields %s' % (area.get('id'), sorted(extra) or 'missing'))
        if area.get('id') in areas:
            problems.append('duplicate area ' + str(area.get('id')))
        areas[area.get('id')] = area
    seen = set()
    for row in ledger.get('features', []):
        fid = row.get('id')
        where = 'feature %r' % fid
        if set(row) - FEATURE_FIELDS:
            problems.append('%s: unknown fields %s' % (where, sorted(set(row) - FEATURE_FIELDS)))
        if not isinstance(fid, str) or not _ID.match(fid):
            problems.append(where + ': id must look like XX-n')
        if fid in seen:
            problems.append(where + ': duplicate id')
        seen.add(fid)
        if row.get('area') not in areas:
            problems.append(where + ': unknown area ' + str(row.get('area')))
        elif ('Port' in areas[row['area']]['columns']) != ('port' in row):
            problems.append(where + ': port present exactly when its area has a Port column')
        if row.get('gate') not in GATES:
            problems.append(where + ': unknown gate ' + str(row.get('gate')))
        if not row.get('statement'):
            problems.append(where + ': empty statement')
        priority = row.get('priority')
        if priority not in PRIORITIES:
            problems.append(where + ': priority must be MUST or NICE')
        elif not re.search(r'\b%s\b' % priority, row.get('priority_text', priority)):
            problems.append(where + ': priority_text does not say ' + priority)
        status = row.get('status')
        if status not in STATUSES:
            problems.append(where + ': unknown status ' + str(status))
        elif not str(row.get('status_text', '')).startswith(STATUSES[status]):
            problems.append('%s: status_text must start with %r' % (where, STATUSES[status]))
        evidence = row.get('evidence', [])
        if status == 'done' and not evidence:
            problems.append(where + ': a done row names its evidence')
        if not isinstance(evidence, list) or not all(isinstance(e, str) for e in evidence):
            problems.append(where + ': evidence is a list of repository paths')
    if problems:
        raise LedgerError('; '.join(problems))


def missing_evidence(ledger, root=REPO):
    """Evidence paths that do not exist in this checkout, as ``(id, path)`` pairs."""
    return [(row['id'], path) for row in ledger['features'] for path in row.get('evidence', [])
            if not (Path(root) / path).exists()]


def _cell(text):
    return str(text).replace('|', '\\|').replace('\n', ' ')


def table(ledger, area_id):
    """The Markdown table of one area, header to last row."""
    area = next(a for a in ledger['areas'] if a['id'] == area_id)
    port = 'Port' in area['columns']
    lines = ['| ' + ' | '.join(area['columns']) + ' |',
             '|' + '---|' * len(area['columns'])]
    for row in ledger['features']:
        if row['area'] != area_id:
            continue
        cells = [row['id'], row['statement'], row.get('priority_text', row['priority']),
                 row['status_text']] + ([row['port']] if port else [])
        lines.append('| ' + ' | '.join(_cell(c) for c in cells) + ' |')
    lines.extend(area.get('trailer_rows', []))
    return lines


def render(ledger, text):
    """``text`` with every marked table re-rendered; raises on an unknown or open marker."""
    out, inside = [], None
    known = {a['id'] for a in ledger['areas']}
    for line in text.split('\n'):
        opened = _OPEN.match(line)
        if inside is None:
            out.append(line)
            if opened:
                if opened.group(1) not in known:
                    raise LedgerError('marker names unknown area ' + opened.group(1))
                inside = opened.group(1)
                out.extend(table(ledger, inside))
        elif line == _CLOSE:
            out.append(line)
            inside = None
        elif opened:
            raise LedgerError('nested ledger marker in area ' + inside)
    if inside is not None:
        raise LedgerError('ledger marker for area %s is never closed' % inside)
    return '\n'.join(out)


def marked_areas(text):
    return [m.group(1) for m in (_OPEN.match(line) for line in text.split('\n')) if m]


def by_gate(ledger):
    """``{gate: [feature rows]}`` in ledger order -- what a gate subpage lists."""
    rows = {gate: [] for gate in GATES}
    for row in ledger['features']:
        rows[row['gate']].append(row)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m kicad_fusion.ledger',
                                     description=__doc__.strip().splitlines()[0])
    parser.add_argument('--spec', default=str(REPO / 'docs' / 'product-spec.md'))
    parser.add_argument('--check', action='store_true',
                        help='exit 5 when a rendered table is stale; write nothing')
    args = parser.parse_args(argv)
    try:
        ledger = load()
        spec = Path(args.spec)
        text = spec.read_text(encoding='utf-8')
        rendered = render(ledger, text)
        unmarked = sorted({a['id'] for a in ledger['areas']} - set(marked_areas(text)))
    except (LedgerError, OSError, ValueError) as error:
        print('ledger invalid: %s' % error, file=sys.stderr)
        return 2
    absent = missing_evidence(ledger)
    if absent:
        print('ledger invalid: evidence missing: ' +
              ', '.join('%s %s' % pair for pair in absent), file=sys.stderr)
        return 2
    if unmarked:
        print('ledger invalid: areas without a table marker in the spec: ' + ', '.join(unmarked),
              file=sys.stderr)
        return 2
    if args.check:
        if rendered != text:
            print('stale: %s differs from the ledger; run without --check' % spec, file=sys.stderr)
            return 5
        return 0
    if rendered != text:
        spec.write_bytes(rendered.encode('utf-8'))
    print(json.dumps({'features': len(ledger['features']), 'ledger_sha256': sha256(),
                      'spec': str(spec), 'changed': rendered != text}))
    return 0


if __name__ == '__main__':
    sys.exit(main())

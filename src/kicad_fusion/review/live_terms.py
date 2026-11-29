"""Collect candidate live-project terms from playgrounds, for the local name scan.

``tests/test_no_project_data_in_tests.py`` searches ``src/`` and ``tests/`` for the names of
live projects, read from a local file (``KFR_PROJECT_TERMS_FILE``) that is never committed: the
names cannot be written into the repository to deny them. This writes a first version of that
file from the playgrounds themselves, for the owner to review -- it proposes, it does not
decide. Per playground it reads:

- the review id (``review-source.json``; its title's words are too generic) and the folder name;
- the stems of the KiCad project files;
- the board's part values and part numbers (``Value``, ``MPN``, ``Manufacturer Part Number``);
- the board's net names -- every one, whatever its length, because a net name is the
  project's own; only KiCad placeholders (``unconnected-(...)``) and the power-symbol names
  of KiCad's own library (``GND``, ``+5V``, ``VCC``) are left out.

Generic words would only make false hits, so any other candidate is left out when it is shorter than
``MIN_LENGTH``, has no letter, looks like a plain value (``10k``, ``0R``, ``100nF``), a reference
(``J1``, ``UNK9``), a supply or ground net (``+5V``, ``GND``), or a KiCad placeholder
(``unconnected-(...)``). What remains is a candidate list, one term per line, grouped by
playground under ``#`` comments.

    python -m kicad_fusion.review.live_terms --root PLAYGROUND [--root ...] --out TERMS.txt

The output must be outside the repository or git-ignored, and is never committed.
Exit codes: 0 written, 2 bad input (an existing output is not replaced).
"""
import argparse
import json
import re
import sys
from pathlib import Path

from ..ir.sexpr import child, children, parse

#: Candidates shorter than this are too generic to search for.
MIN_LENGTH = 4
_VALUE = re.compile(r'^[0-9.]+\s*[pnumkKMGR]?[0-9]*\s*(F|H|Ω|ohm|R|V|A|W|%)?$', re.I)
_REFERENCE = re.compile(r'^(UNK)?[A-Z]{0,3}\$?[0-9]+$')
#: Power-symbol names of KiCad's own library: shared by every project, so not a project's name.
_POWER = re.compile(r'^([+-]?[0-9]+V[0-9]*|(A|D|P)?GND|VCC|VDD|VSS|VEE)$', re.I)
_SUPPLY = re.compile(r'^([+-][0-9A-Z]|(A|D|P)?GND|VCC|VDD|VSS|VEE|VBUS|VIN|VOUT)', re.I)


def keep(term):
    term = term.strip().strip('"').lstrip('/')
    if '/' in term:                               # hierarchical net names: the last part
        term = term.rsplit('/', 1)[-1]
    if (len(term) < MIN_LENGTH or not re.search(r'[A-Za-z]', term) or _VALUE.match(term)
            or _REFERENCE.match(term) or _SUPPLY.match(term) or term.startswith('unconnected-')
            or term in ('~', 'NC')):
        return None
    return term


def keep_net(name):
    """A net name is the project's own: kept at any length, except placeholders and power names."""
    name = name.strip().strip('"').rsplit('/', 1)[-1]
    if not name or name.startswith('unconnected-') or _POWER.match(name) or name in ('~', 'NC'):
        return None
    return name


def from_playground(root):
    """Candidate terms of one playground, in a stable order."""
    root = Path(root)
    found = []

    def add(term, rule=keep):
        term = rule(str(term))
        if term and term not in found:
            found.append(term)

    source = root / 'review-source.json'
    board = None
    if source.is_file():
        cfg = json.loads(source.read_bytes())
        add(cfg.get('review_id', ''))      # the title's words are too generic to search for
        record = (cfg.get('inputs') or {}).get('board')
        if record:
            board = root / record['path']
    add(root.name)
    for path in sorted(root.glob('project/*.kicad_pro')) + sorted(root.glob('input/*')):
        add(path.stem)
    if board is None or not board.is_file():
        boards = sorted(root.glob('project/*.kicad_pcb'))
        board = boards[0] if boards else None
    if board is not None:
        tree = parse(board.read_text(encoding='utf-8-sig'))
        for fp in children(tree, 'footprint'):
            for prop in children(fp, 'property'):
                if len(prop) > 2 and str(prop[1]) in ('Value', 'MPN', 'Manufacturer Part Number'):
                    add(prop[2])
        names = {str(n[-1]) for n in children(tree, 'net') if len(n) > 1}
        for fp in children(tree, 'footprint'):
            for pad in children(fp, 'pad'):
                net = child(pad, 'net')
                if net is not None:
                    names.add(str(net[-1]))
        for name in sorted(names):
            add(name, keep_net)
    return found


def write(roots, out):
    out = Path(out)
    if out.exists():
        raise ValueError('%s exists; review it or name a new file' % out)
    lines = ['# Candidate live-project terms (generated; review before use; never commit).']
    for root in roots:
        lines += ['', '# ' + Path(root).name] + from_playground(root)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return sum(1 for line in lines if line and not line.startswith('#'))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--root', action='append', required=True, help='a playground (repeatable)')
    ap.add_argument('--out', required=True, help='the terms file (outside the repository)')
    a = ap.parse_args(argv)
    try:
        count = write(a.root, a.out)
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr); return 2
    print(json.dumps({'written': a.out, 'terms': count}))
    return 0


if __name__ == '__main__':
    sys.exit(main())

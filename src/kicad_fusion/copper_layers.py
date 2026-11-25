"""Copper layer count: change it as a recorded decision, on a new board file.

The number of copper layers is a board constraint, like the thickness: a fabricator
builds to it and it decides what can shield what. This module reduces a board to
fewer copper layers and writes ``<new board>.copper-layers.json`` beside it: who
decided, when, the layers before and after, and the hashes of both files. It refuses
without ``--authorized-by`` and a real calendar ``--date``, and never writes its input.

What it changes, and only this:

- the layer table loses the removed inner copper layers;
- every multi-layer list (``(layers ...)`` of a zone, a keep-out, a pad) loses them;
- ``*.Cu`` and ``F&B.Cu`` wildcards stay, because they mean "all copper layers".

What it refuses, because removing it would delete design content:

- any item on a removed layer alone (a track, an arc, a zone, a graphic, text);
- a via that ends on a removed layer (blind or buried);
- a list that would become empty;
- a detailed ``(setup (stackup ...))``: its dielectrics would have to be merged, and
  that is a fabrication decision this module does not make. Set the stack first.

Only reductions to outer-only (2 layers) are supported. The board's general thickness
is not touched; check it with ``board_thickness check``.

    python -m kicad_fusion.copper_layers set BOARD NEW_BOARD --layers 2 --authorized-by NAME --date YYYY-MM-DD [--reason TEXT]
    python -m kicad_fusion.copper_layers show BOARD

Exit codes: 0 written / shown, 5 the board holds content on a layer to be removed,
2 bad input.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from .board_thickness import iso_date
from .ir.sexpr import Node, children, child, dumps, parse

INNER = re.compile(r'^In\d+\.Cu$')


class LayerFinding(ValueError):
    """The board holds design content on a layer that would be removed."""


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def copper(tree):
    """Copper layer names of a board, in table order."""
    table = child(tree, 'layers')
    if table is None:
        raise ValueError('board has no layer table')
    return [str(entry[1]) for entry in table if isinstance(entry, Node) and str(entry[1]).endswith('.Cu')]


def reduce(tree, keep):
    """Remove every copper layer not in ``keep`` from ``tree`` in place; return what was edited."""
    names = copper(tree)
    drop = {n for n in names if n not in keep}
    if not drop:
        return dict(removed_layers=[], edited_lists=0)
    if not all(INNER.match(n) for n in drop):
        raise ValueError('only inner copper layers can be removed')
    if child(child(tree, 'setup') or Node(['setup']), 'stackup') is not None:
        raise ValueError('the board has a detailed stackup; merge its dielectrics first')
    problems, edited = [], 0

    def walk(node, owner):
        nonlocal edited
        for item in list(node):
            if not isinstance(item, Node):
                continue
            tag = str(item[0])
            if tag == 'layer' and len(item) > 1 and str(item[1]) in drop and owner != 'layers-table':
                problems.append(f'{owner} on {item[1]}')
            elif tag == 'layers' and owner != 'board':
                kept = [v for v in item[1:] if str(v) not in drop]
                if len(kept) != len(item) - 1:
                    if owner == 'via':
                        problems.append(f'via ending on {", ".join(str(v) for v in item[1:] if str(v) in drop)}')
                    elif not kept:
                        problems.append(f'{owner} only on removed layers')
                    else:
                        item[1:] = kept
                        edited += 1
            walk(item, tag if tag in ('segment', 'arc', 'via', 'zone', 'footprint', 'pad',
                                      'gr_line', 'gr_arc', 'gr_circle', 'gr_rect', 'gr_poly',
                                      'gr_text', 'fp_line', 'fp_arc', 'fp_circle', 'fp_rect',
                                      'fp_poly', 'fp_text', 'property') else owner)

    table = child(tree, 'layers')
    for item in tree:
        if isinstance(item, Node) and item is not table:
            walk(item, str(item[0]))
    if problems:
        raise LayerFinding('; '.join(sorted(set(problems))[:20]))
    table[1:] = [e for e in table[1:] if not (isinstance(e, Node) and str(e[1]) in drop)]
    return dict(removed_layers=sorted(drop), edited_lists=edited)


def set_layers(board, output, layers, authorized_by, date, reason=''):
    if layers != 2:
        raise ValueError('only a reduction to 2 copper layers is supported')
    who = (authorized_by or '').strip()
    if not who:
        raise ValueError('--authorized-by names the person who decided')
    when = iso_date(date)
    board, output = Path(board), Path(output)
    if not board.is_file():
        raise ValueError(f'no board at {board}')
    if output.exists() or output.resolve() == board.resolve() or output.suffix != '.kicad_pcb':
        raise ValueError('the new board must be a new .kicad_pcb file')
    record_path = output.with_name(output.name + '.copper-layers.json')
    if record_path.exists():
        raise ValueError(f'{record_path} exists; refusing to replace a record')
    raw = board.read_bytes()
    tree = parse(raw.decode('utf-8-sig'))
    before = copper(tree)
    change = reduce(tree, {'F.Cu', 'B.Cu'})
    text = dumps(tree) + '\n'
    after = copper(parse(text))
    if after != ['F.Cu', 'B.Cu'] and after != ['B.Cu', 'F.Cu']:
        raise ValueError(f'unexpected copper layers after the edit: {after}')
    output.write_text(text, encoding='utf-8')
    record = dict(schema_version=1, decision='copper layer count', authorized_by=who, date=when,
                  reason=reason, layers_before=before, layers_after=after, **change,
                  input=dict(path=board.name, sha256=_sha(raw)),
                  output=dict(path=output.name, sha256=_sha(output.read_bytes())))
    record_path.write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('set', help='write a NEW board with fewer copper layers, with a record')
    s.add_argument('board'); s.add_argument('output')
    s.add_argument('--layers', type=int, required=True)
    s.add_argument('--authorized-by', required=True); s.add_argument('--date', required=True)
    s.add_argument('--reason', default='')
    s = sub.add_parser('show', help='the copper layers a board declares')
    s.add_argument('board')
    args = parser.parse_args(argv)
    try:
        if args.cmd == 'show':
            print(json.dumps(copper(parse(Path(args.board).read_text(encoding='utf-8-sig')))))
            return 0
        print(json.dumps(set_layers(args.board, args.output, args.layers, args.authorized_by,
                                    args.date, args.reason), indent=2))
        return 0
    except LayerFinding as finding:
        print(json.dumps({'finding': str(finding)}))
        return 5
    except (ValueError, OSError) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())

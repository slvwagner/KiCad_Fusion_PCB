"""Rule areas (keepouts) as a multiset: compare two boards, find exact duplicates.

A keepout survives a conversion only if all of it does: where it is, how far it
reaches, which copper layers it binds and which of the five things it forbids
(tracks, vias, pads, pours, footprints).  A count cannot show that.  Measured on
one design: every conversion round kept "27 keepouts" plausible while the bottom
copper keepouts were gone and the via keepouts had doubled -- the same number of
objects would have hidden either defect on its own.  So this reads every rule
area into a comparable key and compares **multisets**.

How it differs from :mod:`kicad_fusion.verify.pours`: that gate asks whether an
accepted change *kept* each board-level zone (additions are allowed, the rules
inside a keepout are not looked at).  This one reads the rule areas inside
footprints as well, keys them on layers and rules, and treats an addition as a
difference -- a keepout that appears from nowhere is how they multiply.

Three facts about the file format carry the reading (``docs/findings.md``):

* a zone's outline is in **absolute** board coordinates even inside a footprint,
  so footprint keepouts are read with no offset and no rotation;
* the layer scope arrives compressed -- ``*.Cu`` for every copper layer and
  ``F&B.Cu`` for the two faces -- and is expanded against the board's own layer
  table, never against an assumed stack;
* coordinates are compared as integers at a stated resolution.  The engine's own
  resolution is one nanometre, which is what "the same polygon" means for
  :func:`duplicates`; a comparison across a conversion may state a coarser one.

**Two boards are compared in one frame.**  Coordinates are taken as written, so a
board and its own conversion compare equal only when both sit at the same place
on the page.  An import does not promise that: measured, a board drawn on a page
frame came back from its round trip with every keepout shifted by one constant
vector, and the comparison read "27 missing, 27 extra" for a multiset that was in
fact identical.  The shift is therefore stated by the caller (``offset_mm`` /
``--offset-mm``) and applied to the second board; it is never fitted here, because
an instrument that searches for the offset that makes two boards agree will find
one for boards that do not.

What cannot be read is refused, not read as empty: a board with no copper layer in
its layer table (``*.Cu`` would expand to nothing) and a rule area that does not
state all five rules are a :class:`ValueError`, exit 2 from the command.

Read-only.  Nothing here edits a board; removing duplicates is
:func:`kicad_fusion.autoroute.boards.dedupe_rule_areas`, which deletes exactly
the uuids :func:`duplicates` names.
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from ..ir import sexpr

__all__ = ['RULES', 'read', 'key', 'multiset', 'shifted', 'compare',
           'duplicates', 'kind', 'summary']

# The five things a rule area can forbid, in the order the file writes them.
RULES = ('tracks', 'vias', 'pads', 'copperpour', 'footprints')

ENGINE_RESOLUTION_NM = 1


def _board_copper(tree):
    table = sexpr.child(tree, 'layers')
    if table is None:
        return []
    return [str(row[1]) for row in table[1:]
            if isinstance(row, list) and len(row) > 1 and str(row[1]).endswith('.Cu')]


def _layers(zone, copper):
    names = []
    for tag in ('layer', 'layers'):
        node = sexpr.child(zone, tag)
        if node is not None:
            names.extend(str(token) for token in sexpr.atoms(node))
    out = set()
    for name in names:
        if name == '*.Cu':
            out.update(copper)
        elif name == 'F&B.Cu':
            out.update(('F.Cu', 'B.Cu'))
        else:
            out.add(name)
    return tuple(sorted(out))


def _ring(polygon):
    """One outline as written: ``(tag, mm...)`` per vertex, arcs included."""
    pts = sexpr.child(polygon, 'pts')
    ring = []
    for item in (pts[1:] if pts is not None else []):
        if not isinstance(item, list):
            continue
        if item[0] == 'xy':
            ring.append(('xy', float(item[1]), float(item[2])))
        else:
            # An arc vertex is geometry too; keep every number it carries so two
            # outlines that differ only in an arc never compare equal.
            numbers = []
            for part in item[1:]:
                if isinstance(part, list):
                    numbers.extend(float(v) for v in part[1:])
            ring.append((str(item[0]), *numbers))
    return ring


def _owner(footprint):
    if footprint is None:
        return ''
    reference = ''
    for prop in sexpr.children(footprint, 'property'):
        if len(prop) > 2 and str(prop[1]) == 'Reference':
            reference = str(prop[2])
    return 'footprint:%s:%s' % (reference, sexpr.value(footprint, 'uuid', ''))


def read(board):
    """Every rule area of ``board`` (a path, the file's text, or a parsed tree).

    Returns one row per rule area, in file order: ``uuid``, ``owner`` (``''`` at
    board level, otherwise the owning footprint), ``name``, ``layers`` (concrete
    names, sorted), ``rules`` (the five settings) and ``rings`` (millimetres, as
    written).  Copper pours are not rule areas and are not returned.

    Raises :class:`ValueError` for a board this cannot read completely: no copper
    layer in the layer table, or a rule area that leaves one of the five rules
    unstated.  Either would otherwise be read as a keepout on no layer, or one
    that forbids nothing in particular, and compared as if that were known.
    """
    if isinstance(board, list):
        tree = board
    else:
        text = board if isinstance(board, str) and board.lstrip().startswith('(') \
            else Path(board).read_text(encoding='utf-8-sig')
        tree = sexpr.parse(text)
    copper = _board_copper(tree)
    if not copper:
        raise ValueError("no copper layer in the board's layer table; the layers a "
                         "rule area binds cannot be read without it")
    rows = []

    def take(zone, footprint):
        rules = sexpr.child(zone, 'keepout')
        if rules is None:
            return
        unstated = [rule for rule in RULES if sexpr.child(rules, rule) is None]
        if unstated:
            raise ValueError('rule area %s does not state %s; its rules cannot be '
                             'compared' % (sexpr.value(zone, 'uuid', '(no uuid)'),
                                           ', '.join(unstated)))
        rows.append({
            'uuid': str(sexpr.value(zone, 'uuid', '')),
            'owner': _owner(footprint),
            'name': str(sexpr.value(zone, 'name', '') or ''),
            'layers': _layers(zone, copper),
            'rules': {rule: str(sexpr.value(rules, rule, '')) for rule in RULES},
            'rings': [_ring(polygon) for polygon in sexpr.children(zone, 'polygon')],
        })

    for item in tree[1:]:
        if not isinstance(item, list):
            continue
        if item[0] == 'zone':
            take(item, None)
        elif item[0] == 'footprint':
            for zone in sexpr.children(item, 'zone'):
                take(zone, item)
    return rows


def _canonical_ring(ring, resolution_nm):
    quantized = [(vertex[0], *(int(round(v * 1e6 / resolution_nm)) for v in vertex[1:]))
                 for vertex in ring]
    if len(quantized) > 1 and quantized[0] == quantized[-1]:
        quantized.pop()             # a repeated closing vertex is not a vertex
    if not quantized or any(vertex[0] != 'xy' for vertex in quantized):
        return tuple(quantized)     # arcs: order is part of the shape, keep it
    # The same polygon may be written from any vertex, in either direction.
    best = None
    for sequence in (quantized, quantized[::-1]):
        start = sequence.index(min(sequence))
        candidate = tuple(sequence[start:] + sequence[:start])
        if best is None or candidate < best:
            best = candidate
    return best


def key(row, resolution_nm=ENGINE_RESOLUTION_NM, owner=False):
    """The comparable identity of one rule area.

    ``owner`` adds the owning footprint: two footprints stacked at one position
    may each carry the same keepout by design, and those are not duplicates.
    """
    rings = tuple(sorted(_canonical_ring(ring, resolution_nm) for ring in row['rings']))
    rules = tuple(row['rules'][rule] for rule in RULES)
    identity = (row['name'], row['layers'], rules, rings)
    return (row['owner'],) + identity if owner else identity


def multiset(rows, resolution_nm=ENGINE_RESOLUTION_NM):
    """``Counter`` of :func:`key` over ``rows`` -- owner-independent."""
    return Counter(key(row, resolution_nm) for row in rows)


def kind(row):
    """``copper`` / ``via`` / ``placement`` / ``mixed`` -- a label for people."""
    denied = {rule for rule in RULES if row['rules'][rule] == 'not_allowed'}
    if {'tracks', 'pads', 'copperpour'} <= denied:
        return 'copper'
    if denied == {'vias'}:
        return 'via'
    if denied == {'footprints'}:
        return 'placement'
    return 'mixed' if denied else 'none'


def _describe(row):
    xs = [v for ring in row['rings'] for vertex in ring for v in vertex[1::2]]
    ys = [v for ring in row['rings'] for vertex in ring for v in vertex[2::2]]
    box = [round(min(xs), 4), round(min(ys), 4), round(max(xs), 4), round(max(ys), 4)] \
        if xs and ys else None
    return {'uuid': row['uuid'], 'owner': row['owner'], 'name': row['name'],
            'kind': kind(row), 'layers': list(row['layers']),
            'rules': dict(row['rules']), 'box_mm': box}


def shifted(rows, dx_mm, dy_mm):
    """``rows`` with every outline moved by ``(dx_mm, dy_mm)``; the input is not changed.

    Every number a vertex carries is a coordinate, x and y in turn (an arc vertex
    is three points), so the same shift applies to all of them.
    """
    def moved(vertex):
        return (vertex[0],) + tuple(v + (dx_mm, dy_mm)[index % 2]
                                    for index, v in enumerate(vertex[1:]))
    return [dict(row, rings=[[moved(vertex) for vertex in ring] for ring in row['rings']])
            for row in rows]


def compare(before, after, resolution_nm=ENGINE_RESOLUTION_NM, offset_mm=(0.0, 0.0)):
    """Compare two boards' rule areas as multisets.

    ``before`` and ``after`` are row lists from :func:`read`.  Returns
    ``equal`` plus what is ``missing`` from ``after`` and what is ``extra`` in
    it, each described (kind, layers, rules, bounding box), so a difference can
    be found on the board and not only counted.

    ``offset_mm`` is added to every coordinate of ``after`` first, for two boards
    that sit at different places on the page; the bounding boxes of ``extra`` are
    then in ``before``'s frame.  It is the caller's statement and is reported
    back, never fitted: without it both boards must share a frame.
    """
    offset_mm = (float(offset_mm[0]), float(offset_mm[1]))
    if offset_mm != (0.0, 0.0):
        after = shifted(after, *offset_mm)
    left, right = multiset(before, resolution_nm), multiset(after, resolution_nm)

    def unmatched(rows, surplus):
        surplus = Counter(surplus)
        out = []
        for row in rows:
            identity = key(row, resolution_nm)
            if surplus.get(identity, 0) > 0:
                surplus[identity] -= 1
                out.append(_describe(row))
        return out

    return {'equal': left == right, 'resolution_nm': resolution_nm,
            'offset_mm': list(offset_mm),
            'before': len(before), 'after': len(after),
            'missing': unmatched(before, left - right),
            'extra': unmatched(after, right - left)}


def duplicates(rows, resolution_nm=ENGINE_RESOLUTION_NM):
    """Rule areas that repeat an earlier one exactly.

    Exact means: the same owner, name, layers, five rules and outline at
    ``resolution_nm`` (the engine's own resolution by default).  The first of
    each group in file order is the one kept; every later one is returned with
    the uuid it duplicates.  Two keepouts that differ in *anything* -- a layer,
    a rule, a vertex -- are different constraints and are never returned.
    """
    first = {}
    out = []
    for row in rows:
        identity = key(row, resolution_nm, owner=True)
        if identity in first:
            out.append(dict(_describe(row), duplicate_of=first[identity]))
        else:
            first[identity] = row['uuid']
    return out


def summary(rows, places=3):
    """Rule areas grouped by position: what sits at each centre, by kind and layer.

    The form a person checks a board against -- "this hole has a top and a bottom
    copper keepout and one via keepout" -- with the multiset behind it.
    """
    by_position = {}
    for row in rows:
        box = _describe(row)['box_mm']
        centre = (round((box[0] + box[2]) / 2, places), round((box[1] + box[3]) / 2, places)) \
            if box else None
        label = kind(row) + ' ' + '+'.join(row['layers'])
        by_position.setdefault(centre, Counter())[label] += 1
    shapes = Counter(tuple(sorted(counter.items())) for counter in by_position.values())
    totals = Counter()
    for counter in by_position.values():
        totals.update(counter)
    return {
        'rule_areas': len(rows),
        'totals': dict(sorted(totals.items())),
        'positions': len(by_position),
        'per_position': [{'positions': count, 'holds': dict(shape)}
                         for shape, count in sorted(shapes.items(), key=str)],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Rule areas of a board as a multiset. One board: exit 5 when it '
                    'holds exact duplicates. With --against: exit 5 when the two '
                    'multisets differ (duplicates are listed, not judged). Exit 0 '
                    'otherwise; 2 on unreadable input. Coordinates are compared '
                    'as written: two boards must share a frame, or the shift '
                    'between them be given with --offset-mm.')
    parser.add_argument('board', type=Path)
    parser.add_argument('--against', type=Path,
                        help='a second board; compare the two multisets')
    parser.add_argument('--offset-mm', type=float, nargs=2, default=(0.0, 0.0),
                        metavar=('DX', 'DY'),
                        help='added to every coordinate of the --against board before '
                             'comparing, for a board that came back at another place '
                             'on the page (default 0 0; stated, never fitted)')
    parser.add_argument('--resolution-nm', type=int, default=ENGINE_RESOLUTION_NM,
                        help='coordinate resolution of the comparison (default: the '
                             "engine's own, 1 nm)")
    args = parser.parse_args(argv)
    if tuple(args.offset_mm) != (0.0, 0.0) and not args.against:
        parser.error('--offset-mm shifts the --against board; it needs one')
    try:
        rows = read(args.board)
        report = {'board': str(args.board), 'summary': summary(rows),
                  'duplicates': duplicates(rows, args.resolution_nm)}
        findings = bool(report['duplicates'])
        if args.against:
            other = read(args.against)
            report['against'] = {'board': str(args.against), 'summary': summary(other),
                                 'duplicates': duplicates(other, args.resolution_nm)}
            report['comparison'] = compare(rows, other, args.resolution_nm,
                                           args.offset_mm)
            # Two boards are judged on the comparison alone.  A conversion that
            # moves two footprints' identical keepouts to board level returns the
            # same multiset with a repeat in it; that is listed above, and it is
            # not a difference.
            findings = not report['comparison']['equal']
    except (OSError, ValueError) as error:
        print(f'keepouts: {error}', file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 5 if findings else 0


if __name__ == '__main__':
    raise SystemExit(main())

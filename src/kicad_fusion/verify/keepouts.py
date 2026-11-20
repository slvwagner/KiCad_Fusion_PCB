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

**A native board has the same census.**  A Fusion or EAGLE board states a keepout
as a shape on a restrict layer (41 and 42 copper, 43 vias), and which copper
layers a copper restrict binds in ``restrictlayers``.  :func:`read_native` reads
those into the same rows -- so :func:`kind` and :func:`summary` say "copper
B.Cu+F.Cu" of a native board in the words they use for its conversion, and the
two can be read side by side.  Three things make that an honest comparison and
not a flattering one:

* copper layers are named by **position** in the board's own ``layerSetup``
  (``F.Cu``, ``In1.Cu``, ..., ``B.Cu``), read by the one stack reader
  (:mod:`kicad_fusion.ir.eagle_compat`);
* a package's restrict is counted once per element that places the package, in
  board coordinates, and on the other face for a mirrored element -- the
  footprint's own frame, which ``docs/findings.md`` records as consistent with
  the one measured design and not checked against the native tool's display;
* every drawn shape is counted, with its ``form``.  Which forms an importer
  keeps is a different question (a wire on a restrict layer becomes nothing),
  so a native census can be *larger* than the conversion's without either being
  wrong; ``forms`` in the report is there to explain exactly that difference.

The rows of a native board carry the rules KiCad's importer gives the same
restrict (a copper restrict forbids tracks, vias, pads and pours; a via restrict
forbids vias), so the labels agree.  Coordinates do not: a native board's y axis
points up and a KiCad board's down, so the two formats are compared by census
and never by :func:`compare`, which the command refuses for a mixed pair.

Read-only.  Nothing here edits a board; removing duplicates is
:func:`kicad_fusion.autoroute.boards.dedupe_rule_areas`, which deletes exactly
the uuids :func:`duplicates` names.
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from .. import evidence
from ..ir import eagle_compat, fusion, inspect_design, sexpr

__all__ = ['RULES', 'read', 'read_native', 'read_payload', 'key', 'multiset',
           'shifted', 'compare', 'duplicates', 'kind', 'summary', 'forms',
           'NATIVE_RULES']

# The five things a rule area can forbid, in the order the file writes them.
RULES = ('tracks', 'vias', 'pads', 'copperpour', 'footprints')

ENGINE_RESOLUTION_NM = 1

# What a native restrict forbids, in the five-rule vocabulary: the rules KiCad's
# importer gives the same shape (measured, and stated again by the importer
# model in tests/test_keepouts.py).
NATIVE_RULES = {
    'copper': dict(tracks='not_allowed', vias='not_allowed', pads='not_allowed',
                   copperpour='not_allowed', footprints='allowed'),
    'via': dict(tracks='allowed', vias='not_allowed', pads='allowed',
                copperpour='allowed', footprints='allowed'),
}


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


def _native_ring(shape, element, where):
    """One restrict shape as a ring in board coordinates.

    ``element`` places a package's shape; ``None`` leaves a board-level shape
    where it is.  A polygon keeps its vertices; the other forms keep what
    identifies them -- a circle its outer box, a wire its two ends -- under a tag
    that also carries the width or curve, so two shapes that differ in either
    never compare equal.
    """
    mirrored = element is not None and inspect_design.rotation(element.get('rot'))[1]

    def at(x, y):
        return (x, y) if element is None else inspect_design.place(element, x, y)

    def numbers(*names):
        values = [inspect_design._number(shape.get(name)) for name in names]
        if None in values:
            raise ValueError(f'{where} has no usable coordinates')
        return values

    if shape.tag == 'circle':
        x, y, radius = numbers('x', 'y', 'radius')
        reach = radius + (inspect_design._number(shape.get('width')) or 0.0) / 2
        cx, cy = at(x, y)
        return [('circle', cx - reach, cy - reach, cx + reach, cy + reach)]
    if shape.tag == 'wire':
        x1, y1, x2, y2 = numbers('x1', 'y1', 'x2', 'y2')
        curve = inspect_design._number(shape.get('curve')) or 0.0
        tag = 'wire w=%s c=%s' % (shape.get('width', '0'), -curve if mirrored else curve)
        return [(tag, *at(x1, y1), *at(x2, y2))]
    if shape.tag == 'rectangle':
        corners = eagle_compat._polygon_from_rectangle(shape, where).findall('vertex')
    elif shape.tag == 'polygon':
        corners = shape.findall('vertex')
    elif shape.tag == 'polygonshape':
        corners = shape.findall('polygonoutlineobjects/vertex')
    else:
        raise ValueError(f'{where} is a form this cannot read as a keepout')
    if len(corners) < 3:
        raise ValueError(f'{where} has no closed boundary')
    ring = []
    for corner in corners:
        x, y = (inspect_design._number(corner.get(name)) for name in ('x', 'y'))
        if x is None or y is None:
            raise ValueError(f'{where} has a vertex without coordinates')
        curve = inspect_design._number(corner.get('curve')) or 0.0
        tag = 'xy' if not curve else 'xy~%s' % (-curve if mirrored else curve)
        ring.append((tag, *at(x, y)))
    return ring


def read_native(drawing):
    """Every restrict of a native board as rule-area rows, one per *placed* shape.

    ``drawing`` is the board's ``<drawing>`` element
    (:func:`kicad_fusion.ir.inspect_design.load`).  Rows have the shape
    :func:`read` returns, plus ``form``, ``level`` (``board`` / ``package``),
    ``source_layer`` and ``restrictlayers`` as written.  ``owner`` names the
    placing element for a package's restrict.

    Raises :class:`ValueError` for a restrict whose copper layers cannot be
    resolved or whose geometry cannot be read -- with the shape named, because a
    census that silently leaves one out is how a keepout goes missing.
    """
    board = drawing.find('board') if drawing is not None else None
    if board is None:
        raise ValueError('no board document to read restricts from')
    placed = {}
    for element in board.findall('elements/element'):
        placed.setdefault(element.get('name'), element)
    rows = []

    def take(listed, shape, element, layers):
        where = '<%s> on layer %s of %s' % (
            shape.tag, shape.get('layer'),
            'the board' if element is None else 'package %r (element %r)'
            % (listed['package'], element.get('name')))
        if listed['unresolved'] or layers is None:
            raise ValueError(f"{where}: {listed['unresolved'] or 'layers not resolved'}")
        rows.append({
            'uuid': '',
            'owner': '' if element is None else 'footprint:%s:%s' % (
                element.get('name'), listed['package']),
            'name': '',
            'layers': tuple(sorted(layers)),
            'rules': dict(NATIVE_RULES[listed['kind']]),
            'rings': [_native_ring(shape, element, where)],
            'form': shape.tag, 'level': listed['owner'],
            'source_layer': shape.get('layer'),
            'restrictlayers': shape.get('restrictlayers'),
        })

    # The listing and the shapes come from one walk each, in the same order:
    # board level first, then every library's packages.
    listing = inspect_design.restricts(drawing)
    shapes = [shape for shape in board.findall('plain/*')
              if shape.get('layer') in inspect_design.RESTRICT_KINDS]
    for library in board.findall('libraries/library'):
        for package in library.findall('packages/package'):
            shapes.extend(shape for shape in package
                          if shape.get('layer') in inspect_design.RESTRICT_KINDS)
    if len(shapes) != len(listing):
        raise ValueError('restrict listing and shapes disagree (%d rows, %d shapes)'
                         % (len(listing), len(shapes)))
    for listed, shape in zip(listing, shapes):
        if listed['owner'] == 'board':
            take(listed, shape, None, listed['copper'])
        else:
            for instance in listed['instances']:
                take(listed, shape, placed[instance['element']], instance['copper'])
    return rows


def read_payload(payload, label='board'):
    """``(format, rows)`` for a board's bytes: ``'kicad'`` or ``'native'``.

    Decided by what the bytes are -- an s-expression is a KiCad board; anything
    else is handed to the native loader, which reads an archive, a document
    container or bare XML and refuses the rest.  A native input without a board
    document is a :class:`ValueError`, not an empty census.
    """
    if payload[:64].lstrip(b'\xef\xbb\xbf \t\r\n').startswith(b'('):
        return 'kicad', read(payload.decode('utf-8-sig'))
    documents = fusion.documents_from_bytes(payload, label)
    if documents['board'] is None:
        raise ValueError(f'{label} holds no board document')
    return 'native', read_native(
        fusion.parse_eagle(documents['board'], label).find('drawing'))


def _read_file(path):
    """``(format, rows, sha256)`` of one board file, read once."""
    payload = Path(path).read_bytes()
    form, rows = read_payload(payload, Path(path).name)
    return form, rows, evidence.digest_bytes(payload)


def forms(rows):
    """``{'board circle': n, 'package polygon': n, ...}`` for native rows; ``{}`` otherwise."""
    return dict(sorted(Counter('%s %s' % (row['level'], row['form'])
                               for row in rows if 'form' in row).items()))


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
        form, rows, digest = _read_file(args.board)
        report = {'board': str(args.board), 'sha256': digest, 'format': form,
                  'summary': summary(rows),
                  'duplicates': duplicates(rows, args.resolution_nm)}
        if form == 'native':
            report['forms'] = forms(rows)
        findings = bool(report['duplicates'])
        if args.against:
            other_form, other, other_digest = _read_file(args.against)
            if other_form != form:
                raise ValueError(
                    f'{args.board} is a {form} board and {args.against} a {other_form} '
                    f'one: their y axes point opposite ways, so the two are compared '
                    f'by census (run each alone), never vertex by vertex')
            report['against'] = {'board': str(args.against), 'sha256': other_digest,
                                 'format': other_form, 'summary': summary(other),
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

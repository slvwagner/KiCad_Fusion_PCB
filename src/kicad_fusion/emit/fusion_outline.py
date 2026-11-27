"""Replace the board outline inside a Fusion design (.f3z) with the contours of a DXF drawing.

Only the outline changes: every wire, arc and circle on the outline layer (EAGLE layer 20,
"Dimension") of the board document is removed and the DXF contours are written in its place
as layer-20 wires (arc segments as wires with a ``curve`` angle, counter-clockwise positive,
as EAGLE writes them) and circles. Parts, signals, rules and the schematic document are carried
over unchanged through ``emit.fusion.repack``; the input archive is never written.

The document also caches the outline as ``boardshape`` (outer ring counter-clockwise, one
ring per cut-out, arcs as straight pieces) and may link it to a 3D sketch (``sketches``,
``type="outline"``). Both are rewritten: the cache from the new contours, and the link is
dropped, as ``emit.fusion_board.new_board_template`` does -- while the link stands the 3D
PCB keeps the sketch's shape and a pushed 2D outline does not regenerate it (observed:
the 3D board stayed the old rectangle after the outline alone was replaced).

DXF and the EAGLE board frame both have y up, so no flip is applied; ``--offset`` moves the
drawing (board mm). Units come from ``$INSUNITS`` (millimetres only, as in
``emit.dxf_outline``). The result is read back and the outline layer must hold exactly the
written elements. Whether Fusion reopens it cleanly is not verified here.

    python -m kicad_fusion.emit.fusion_outline DESIGN.f3z DRAWING.dxf OUT.f3z [--offset X Y]

Exit codes: 0 written, 5 written but a DXF contour is open, 2 bad input.
"""
import argparse
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from .dxf_outline import classify, loops, read_dxf
from .fusion import FusionArchive, repack

OUTLINE_LAYER = '20'


def _f(v):
    return f'{v:.6f}'.rstrip('0').rstrip('.')


def contour_elements(entities, offset=(0.0, 0.0)):
    """EAGLE elements (tag, attributes) for the DXF entities, plus the plain segment list."""
    out, segs = [], []
    ox, oy = offset
    for e in entities:
        codes, kind = e['codes'], e['type']
        if kind == 'LWPOLYLINE':
            flags = int(next((v for k, v in codes if k == '70'), '0'))
            verts, bulge = [], []
            for k, v in codes:
                if k == '10': verts.append([float(v), None]); bulge.append(0.0)
                elif k == '20': verts[-1][1] = float(v)
                elif k == '42': bulge[-1] = float(v)
            n = len(verts)
            for i in range(n if flags & 1 else n - 1):
                (x1, y1), (x2, y2), b = verts[i], verts[(i + 1) % n], bulge[i]
                attrs = dict(x1=_f(x1 + ox), y1=_f(y1 + oy), x2=_f(x2 + ox), y2=_f(y2 + oy), width='0', layer=OUTLINE_LAYER)
                if abs(b) > 1e-12:
                    attrs['curve'] = _f(math.degrees(4 * math.atan(b)))
                out.append(('wire', attrs)); segs.append(('seg', (x1, y1), (x2, y2)))
        elif kind == 'LINE':
            g = lambda c: float(next(v for k, v in codes if k == c))
            out.append(('wire', dict(x1=_f(g('10') + ox), y1=_f(g('20') + oy), x2=_f(g('11') + ox), y2=_f(g('21') + oy), width='0', layer=OUTLINE_LAYER)))
            segs.append(('seg', (g('10'), g('20')), (g('11'), g('21'))))
        elif kind == 'ARC':
            g = lambda c: float(next(v for k, v in codes if k == c))
            cx, cy, r, a0, a1 = g('10'), g('20'), g('40'), g('50'), g('51')
            sweep = (a1 - a0) % 360 or 360
            p = lambda a: (cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a)))
            (x1, y1), (x2, y2) = p(a0), p(a1)
            out.append(('wire', dict(x1=_f(x1 + ox), y1=_f(y1 + oy), x2=_f(x2 + ox), y2=_f(y2 + oy), width='0', layer=OUTLINE_LAYER, curve=_f(sweep))))
            segs.append(('seg', (x1, y1), (x2, y2)))
        elif kind == 'CIRCLE':
            g = lambda c: float(next(v for k, v in codes if k == c))
            out.append(('circle', dict(x=_f(g('10') + ox), y=_f(g('20') + oy), radius=_f(g('40')), width='0', layer=OUTLINE_LAYER)))
            segs.append(('circle', (g('10'), g('20')), g('40')))
    return out, segs


def _ring_points(elements, step_deg=5.0):
    """Chain outline wires into closed rings of points (arcs tessellated); circles become rings."""
    key = lambda x, y: (round(float(x), 5), round(float(y), 5))
    pending = [a for tag, a in elements if tag == 'wire']
    rings = []
    for tag, a in elements:
        if tag == 'circle':
            cx, cy, r = float(a['x']), float(a['y']), float(a['radius'])
            n = max(8, int(360 / step_deg))
            rings.append([(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)])

    def piece(a, forward):
        p1, p2 = (float(a['x1']), float(a['y1'])), (float(a['x2']), float(a['y2']))
        theta = float(a.get('curve', 0))
        if not forward:
            p1, p2, theta = p2, p1, -theta
        if abs(theta) < 1e-9:
            return [p2]
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        c = math.hypot(dx, dy)
        h = (c / 2) / math.tan(math.radians(theta) / 2)
        cx, cy = (p1[0] + p2[0]) / 2 - dy / c * h, (p1[1] + p2[1]) / 2 + dx / c * h
        r, a0 = math.hypot(p1[0] - cx, p1[1] - cy), math.atan2(p1[1] - cy, p1[0] - cx)
        n = max(1, int(math.ceil(abs(theta) / step_deg)))
        pts = [(cx + r * math.cos(a0 + math.radians(theta) * i / n), cy + r * math.sin(a0 + math.radians(theta) * i / n)) for i in range(1, n)]
        return pts + [p2]

    while pending:
        first = pending.pop(0)
        start = key(first['x1'], first['y1'])
        ring = [(float(first['x1']), float(first['y1']))] + piece(first, True)
        while key(*ring[-1]) != start:
            tip = key(*ring[-1])
            i = next((i for i, a in enumerate(pending) if tip in (key(a['x1'], a['y1']), key(a['x2'], a['y2']))), None)
            if i is None:
                raise ValueError('outline contour is not closed; boardshape cannot be written')
            a = pending.pop(i)
            ring += piece(a, key(a['x1'], a['y1']) == tip)
        rings.append(ring[:-1])
    return rings


def _area(ring):
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1])) / 2


def boardshape(elements):
    """The ``boardshape`` cache for the outline: largest ring as outline, the rest as holes."""
    rings = sorted(_ring_points(elements), key=lambda r: -abs(_area(r)))
    if not rings:
        raise ValueError('no outline contour')
    ccw = lambda r: r if _area(r) > 0 else r[::-1]
    shape = ET.Element('boardshape')

    def ring_node(parent, tag, ring):
        node = ET.SubElement(parent, tag)
        for x, y in ring + ring[:1]:
            ET.SubElement(node, 'vertex', x=_f(x), y=_f(y))

    ring_node(shape, 'polygonoutlinesegments', ccw(rings[0]))
    if len(rings) > 1:
        holes = ET.SubElement(shape, 'polygonholelist')
        for ring in rings[1:]:
            ring_node(holes, 'polygonholesegments', ccw(ring))
    return shape, rings


def replace_outline(board_xml, elements):
    root = ET.fromstring(board_xml)
    plain = root.find('drawing/board/plain')
    if plain is None:
        raise ValueError('board document has no plain section')
    removed = [el for el in list(plain) if el.get('layer') == OUTLINE_LAYER and el.tag in ('wire', 'circle', 'rectangle', 'polygon')]
    for el in removed:
        plain.remove(el)
    for tag, attrs in elements:
        ET.SubElement(plain, tag, attrs)
    board = root.find('drawing/board')
    dropped = []
    for node in board.findall('sketches'):
        board.remove(node); dropped.append('sketches')
    place = len(board)
    for node in board.findall('boardshape'):
        place = list(board).index(node); board.remove(node); dropped.append('boardshape')
    shape, rings = boardshape(elements)
    board.insert(place, shape)
    return ET.tostring(root, encoding='utf-8', xml_declaration=True), len(removed), dict(
        replaced=dropped, boardshape_rings=len(rings), sketch_link='dropped' if 'sketches' in dropped else 'none')


def write(design, dxf, out, offset=(0.0, 0.0)):
    units, entities = read_dxf(dxf)
    # an entity this import cannot convert refuses the whole outline (dxf_outline.classify)
    entities, _ = classify(entities)
    if units != 4:
        raise ValueError(f'DXF units {units} are not millimetres')
    elements, segs = contour_elements(entities, offset)
    with FusionArchive(design) as archive:
        board = archive.board_bytes()
    new_board, removed, cache = replace_outline(board, elements)
    exchange = repack(design, out, board=new_board)
    with FusionArchive(out) as archive:
        back = ET.fromstring(archive.board_bytes())
    found = [el for el in back.find('drawing/board/plain') if el.get('layer') == OUTLINE_LAYER]
    if len(found) != len(elements):
        raise ValueError('outline layer differs after repacking')
    if back.find('drawing/board/sketches') is not None or back.find('drawing/board/boardshape') is None:
        raise ValueError('boardshape cache or sketch link not as written after repacking')
    closed, opened = loops([('line', s[1], s[2]) if s[0] == 'seg' else s for s in segs])
    return dict(removed_outline_elements=removed, written=len(elements),
                arcs=sum(1 for _, a in elements if 'curve' in a), closed_contours=closed, open_contours=opened,
                offset_mm=list(offset), board_cache=cache, archive=exchange,
                not_verified='that Fusion regenerates the 3D PCB from the rewritten outline')


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('design'); p.add_argument('dxf'); p.add_argument('output')
    p.add_argument('--offset', nargs=2, type=float, default=[0.0, 0.0])
    a = p.parse_args(argv)
    try:
        if Path(a.output).exists():
            raise ValueError('output exists')
        report = write(a.design, a.dxf, a.output, tuple(a.offset))
        print(json.dumps(report, indent=2, default=str))
        return 5 if report['open_contours'] else 0
    except (ValueError, OSError) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())

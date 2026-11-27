"""Replace a KiCad board's outline (Edge.Cuts) with the contours of a DXF drawing.

Reads LWPOLYLINE (with bulges, i.e. arc segments), LINE, ARC and CIRCLE entities from an
ASCII DXF and writes them as ``gr_line`` / ``gr_arc`` / ``gr_circle`` on Edge.Cuts into a
NEW board; every other byte of the board's content stays, and the input is never written.
Every existing Edge.Cuts graphic of the board itself is removed (footprint graphics stay).

DXF y points up, KiCad y down, so y is negated by default (``--no-flip`` keeps it). An
offset (in board mm, applied after the flip) places the drawing; without one the DXF origin
lands on the board origin. Units come from ``$INSUNITS``: only millimetres (4) are accepted
without ``--scale``. The report lists every entity written, the closed loops found by
matching end points (tolerance 1 um), and the outline's bounding box; an open contour is a
finding (exit 5), not silently closed.

Nothing is removed before the drawing has been read completely: a geometric entity this
reader does not convert (SPLINE, POLYLINE, ELLIPSE, INSERT, ...) refuses the whole import,
as does a drawing with no outline geometry at all, so a board never loses its outline to a
drawing that was only partly understood. Annotation entities (text, dimensions, points,
hatches) are not outline; they are skipped and counted in the report. ``--layer`` keeps
only the entities on the named DXF layers (repeatable); every layer seen is reported.

    python -m kicad_fusion.emit.dxf_outline BOARD DRAWING.dxf NEW_BOARD [--offset X Y] [--no-flip] [--layer NAME]

Exit codes: 0 written and every contour closed, 5 written but a contour is open, 2 bad input.
"""
import argparse
import json
import math
import sys
import uuid
from pathlib import Path

from ..ir.sexpr import Node, Q, children, child, dumps, parse

TOL = 0.001
#: Entities converted into outline geometry.
SUPPORTED = ('LWPOLYLINE', 'LINE', 'ARC', 'CIRCLE')
#: Entities that are drawing annotation, never outline: skipped and counted.
ANNOTATION = ('TEXT', 'MTEXT', 'DIMENSION', 'POINT', 'HATCH', 'LEADER', 'MLEADER', 'ATTDEF', 'ATTRIB',
              'VIEWPORT', 'TOLERANCE')


def entity_layer(entity):
    return next((v for k, v in entity['codes'] if k == '8'), '0')


def classify(entities, layers=None):
    """``(outline entities, report)``; raises ValueError for anything that cannot be converted."""
    from collections import Counter
    seen = Counter(entity_layer(e) for e in entities)
    chosen = [e for e in entities if layers is None or entity_layer(e) in layers]
    if layers is not None and not chosen:
        raise ValueError('no entity on the DXF layer(s) %s; layers present: %s' % (sorted(layers), sorted(seen)))
    unsupported = Counter(e['type'] for e in chosen if e['type'] not in SUPPORTED + ANNOTATION)
    if unsupported:
        raise ValueError('DXF entities this import cannot convert: %s; nothing was changed'
                         % ', '.join('%s x%d' % kv for kv in sorted(unsupported.items())))
    outline = [e for e in chosen if e['type'] in SUPPORTED]
    if not outline:
        raise ValueError('the drawing has no outline geometry (LWPOLYLINE, LINE, ARC, CIRCLE); nothing was changed')
    skipped = Counter(e['type'] for e in chosen if e['type'] in ANNOTATION)
    return outline, dict(dxf_layers=dict(sorted(seen.items())), layers_used=sorted(layers) if layers else 'all',
                         skipped_annotation=dict(sorted(skipped.items())))


def read_dxf(path):
    lines = Path(path).read_text(encoding='utf-8', errors='replace').replace('\r\n', '\n').split('\n')
    pairs = [(lines[i].strip(), lines[i + 1].strip()) for i in range(0, len(lines) - 1, 2)]
    units, entities, section, cur, var = None, [], None, None, None
    for code, val in pairs:
        if code == '0' and val == 'SECTION':
            section = 'start'; continue
        if section == 'start' and code == '2':
            section = val; continue
        if code == '0' and val == 'ENDSEC':
            if cur: entities.append(cur); cur = None
            section = None; continue
        if section == 'HEADER':
            if code == '9': var = val
            elif var == '$INSUNITS' and code == '70': units = int(val)
        elif section == 'ENTITIES':
            if code == '0':
                if cur: entities.append(cur)
                cur = {'type': val, 'codes': []}
            elif cur is not None:
                cur['codes'].append((code, val))
    return units, entities


def segments(entity):
    """Yield ('line', p1, p2) / ('arc', p1, mid, p2) / ('circle', c, r) in DXF coordinates."""
    kind, codes = entity['type'], entity['codes']
    get = lambda c: [float(v) for k, v in codes if k == c]
    if kind == 'LWPOLYLINE':
        flags = int(next((v for k, v in codes if k == '70'), '0'))
        verts, bulge = [], []
        for k, v in codes:
            if k == '10': verts.append([float(v), None]); bulge.append(0.0)
            elif k == '20': verts[-1][1] = float(v)
            elif k == '42': bulge[-1] = float(v)
        n = len(verts)
        count = n if flags & 1 else n - 1
        for i in range(count):
            p1, p2, b = tuple(verts[i]), tuple(verts[(i + 1) % n]), bulge[i]
            if abs(b) < 1e-12:
                yield ('line', p1, p2)
            else:
                dx, dy = p2[0] - p1[0], p2[1] - p1[1]
                chord = math.hypot(dx, dy)
                s = b * chord / 2           # sagitta, signed: positive bulge = counter-clockwise
                mid = ((p1[0] + p2[0]) / 2 + dy / chord * s, (p1[1] + p2[1]) / 2 - dx / chord * s)
                yield ('arc', p1, mid, p2)
    elif kind == 'LINE':
        yield ('line', (get('10')[0], get('20')[0]), (get('11')[0], get('21')[0]))
    elif kind == 'ARC':
        cx, cy, r = get('10')[0], get('20')[0], get('40')[0]
        a0, a1 = math.radians(get('50')[0]), math.radians(get('51')[0])
        if a1 <= a0: a1 += 2 * math.pi
        am = (a0 + a1) / 2
        pt = lambda a: (cx + r * math.cos(a), cy + r * math.sin(a))
        yield ('arc', pt(a0), pt(am), pt(a1))
    elif kind == 'CIRCLE':
        yield ('circle', (get('10')[0], get('20')[0]), get('40')[0])


def loops(segs):
    """Group segment end points into chains; return (closed, open) counts."""
    ends = [(s[1], s[-1]) for s in segs if s[0] != 'circle']
    unused, closed, opened = list(range(len(ends))), 0, 0
    same = lambda a, b: abs(a[0] - b[0]) <= TOL and abs(a[1] - b[1]) <= TOL
    while unused:
        i = unused.pop(0); start, tip = ends[i]
        grew = True
        while grew and not same(start, tip):
            grew = False
            for j in list(unused):
                a, b = ends[j]
                if same(a, tip): tip = b
                elif same(b, tip): tip = a
                else: continue
                unused.remove(j); grew = True; break
        closed, opened = (closed + 1, opened) if same(start, tip) else (closed, opened + 1)
    return closed + sum(1 for s in segs if s[0] == 'circle'), opened


def outline_segments(entities):
    """Require every selected geometric entity to yield finite, nondegenerate geometry."""
    result = []
    for entity in entities:
        try:
            converted = list(segments(entity))
        except (IndexError, TypeError, ZeroDivisionError) as error:
            raise ValueError('Invalid DXF geometry: ' + entity['type']) from error
        if not converted:
            raise ValueError('DXF entity produces no outline geometry: ' + entity['type'])
        for segment in converted:
            points = [segment[1]] if segment[0] == 'circle' else segment[1:]
            if not all(isinstance(v, (int, float)) and math.isfinite(v) for p in points for v in p):
                raise ValueError('DXF outline has nonfinite coordinates')
            if segment[0] == 'circle':
                if not math.isfinite(segment[2]) or segment[2] <= 0:
                    raise ValueError('DXF circle needs a positive finite radius')
            elif segment[1] == segment[-1]:
                raise ValueError('DXF outline contains a degenerate segment')
        result.extend(converted)
    if not result:
        raise ValueError('DXF produces no outline geometry')
    return result


def apply(board_text, units, entities, offset=(0.0, 0.0), flip=True, scale=None, width=0.05, layers=None):
    if scale is None:
        if units != 4:
            raise ValueError(f'DXF units {units} are not millimetres; give --scale')
        scale = 1.0
    entities, read = classify(entities, set(layers) if layers else None)
    segs = outline_segments(entities)
    if not math.isfinite(scale) or scale <= 0 or not all(math.isfinite(v) for v in offset):
        raise ValueError('DXF scale must be positive and offset finite')
    tf = lambda p: (round(p[0] * scale + offset[0], 6), round((-p[1] if flip else p[1]) * scale + offset[1], 6))
    if any(s[0] != 'circle' and tf(s[1]) == tf(s[-1]) for s in segs):
        raise ValueError('DXF outline collapses at the output precision')
    tree = parse(board_text)
    removed = 0
    for tag in ('gr_line', 'gr_arc', 'gr_circle', 'gr_poly', 'gr_rect', 'gr_curve'):
        for n in list(children(tree, tag)):
            if child(n, 'layer') is not None and str(child(n, 'layer')[1]) == 'Edge.Cuts':
                tree.remove(n); removed += 1
    written = []
    stroke = lambda: Node(['stroke', Node(['width', str(width)]), Node(['type', 'default'])])
    xy = lambda tag, p: Node([tag, str(p[0]), str(p[1])])
    for s in segs:
        uid = Node(['uuid', Q(str(uuid.uuid4()))])
        if s[0] == 'line':
            node = Node(['gr_line', xy('start', tf(s[1])), xy('end', tf(s[2])), stroke(), Node(['layer', Q('Edge.Cuts')]), uid])
        elif s[0] == 'arc':
            node = Node(['gr_arc', xy('start', tf(s[1])), xy('mid', tf(s[2])), xy('end', tf(s[3])), stroke(), Node(['layer', Q('Edge.Cuts')]), uid])
        else:
            c = tf(s[1]); edge = (c[0] + s[2] * scale, c[1])
            node = Node(['gr_circle', xy('center', c), xy('end', edge), stroke(), Node(['fill', 'no']), Node(['layer', Q('Edge.Cuts')]), uid])
        tree.append(node); written.append(s[0])
    pts = [tf(p) for s in segs for p in (s[1:] if s[0] != 'circle' else [s[1]])]
    closed, opened = loops(segs)
    report = dict(read, removed_edge_graphics=removed, written={k: written.count(k) for k in sorted(set(written))},
                  closed_contours=closed, open_contours=opened, flip_y=flip, offset_mm=list(offset), scale=scale,
                  bbox_mm=[min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)] if pts else None)
    return dumps(tree) + '\n', report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('board'); p.add_argument('dxf'); p.add_argument('output')
    p.add_argument('--offset', nargs=2, type=float, default=[0.0, 0.0])
    p.add_argument('--no-flip', action='store_true'); p.add_argument('--scale', type=float)
    p.add_argument('--layer', action='append', help='keep only entities on this DXF layer (repeatable)')
    a = p.parse_args(argv)
    try:
        out = Path(a.output)
        if out.exists() or out.resolve() == Path(a.board).resolve():
            raise ValueError('the new board must be a new file')
        units, entities = read_dxf(a.dxf)
        text, report = apply(Path(a.board).read_text(encoding='utf-8-sig'), units, entities, tuple(a.offset), not a.no_flip,
                             a.scale, layers=a.layer)
        out.write_text(text, encoding='utf-8')
        print(json.dumps(report, indent=2))
        return 5 if report['open_contours'] else 0
    except (ValueError, OSError, IndexError) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())

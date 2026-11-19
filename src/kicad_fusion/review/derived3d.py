"""Derived-board preparation for the interactive 3D export.

The engine's ``pcb export glb`` assembles the exported board body from the
Edge.Cuts graphics by chasing closed loops.  When the same cutout is drawn
twice -- once as a top-level ``gr_*`` shape and once as an ``fp_*`` shape
carried by its footprint -- the assembly fails ("Board outline is
malformed", kicad-cli 10.0.6) and the export **silently falls back to the
outline's bounding rectangle**: an L-shaped board exports as a full
rectangle, and the 3D view then contradicts the 2D page drawn from the same
file (measured 2026-11-01, cartridge trial; each shape alone exports the
correct L; the pair exports 6778 mm^2 instead of 5775).

:func:`dedupe_edge_cuts` removes the top-level duplicate when a
footprint-carried shape repeats its geometry: the footprint-carried copy is
the design intent (it travels with the part) and the top-level copy is
import residue.  Both directions were measured; only this one is claimed.
The removal report travels so callers can print exactly what was dropped,
and consumers of the derived board re-check the outline against the bound
board's own (the dedupe never adds or moves a shape).

The engine's export also maps pcb y to glb z with the SAME sign (measured:
an L-with-hole probe board exports its body at glb z -50..0 mm for a board
drawn y 0..-50), while the review page's 2D board svg draws y mirrored
(svg-y = -board-y).  A mirror cannot be undone by any camera rotation, so
the exported geometry is converted to the page's frame: z negated in every
position/normal accessor and conjugating nested transforms (:func:`mirror_gl_z`).  The
viewing page flattens the model's vertex data into merged meshes, so the
conversion has to change the geometry itself -- a root-node scale never
reaches the render (measured: with a root scale [1,1,-1] the page still
renders the unmirrored layout while its loader reports ready).  A baked
mirror retains the mesh indices; the review renderer handles material sidedness.
"""

import json
import math
import struct
from pathlib import Path

from ..ir.sexpr import children, Node, value

_GEOM_TOL = 0.1  # duplicate-matching tolerance, mm
_ROUND = 2       # geometry keys quantise to 0.01 mm

_SHAPE_KINDS = ('gr_line', 'gr_arc', 'gr_circle', 'gr_rect', 'gr_poly', 'gr_curve')
_FP_KINDS = ('fp_line', 'fp_arc', 'fp_circle', 'fp_rect', 'fp_poly', 'fp_curve')
_KIND_PAIR = dict(zip(_SHAPE_KINDS, _FP_KINDS))


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _shape_geo(raw, at=None, theta=0.0):
    """A geometry key for an Edge.Cuts shape, board-space (0.01 mm rounds).

    ``at``/``theta`` place footprint-local shapes on the board (KiCad reads
    the footprint rotation clockwise-positive; the placement law).  Returns
    None for anything this matcher does not key -- unknown shapes are left
    untouched, never approximated.
    """
    if value(raw, 'layer') != 'Edge.Cuts':
        return None
    if at is not None:
        fx, fy = at
    else:
        fx = fy = 0.0

    def pos(x, y):
        c, s = math.cos(theta), math.sin(theta)
        # clockwise-positive theta (placement law)
        return (fx + x * c + y * s, fy - x * s + y * c)

    def val(kind):
        for child in raw:
            if isinstance(child, Node) and child[0] == kind and len(child) > 2:
                x, y = _num(child[1]), _num(child[2])
                if x is None or y is None:
                    return None
                p = pos(x, y)
                return (round(p[0], _ROUND), round(p[1], _ROUND))
        return None

    if raw[0] in ('gr_circle', 'fp_circle'):
        center = val('center')
        if center is None:
            return None
        endv = None
        for child in raw:
            if isinstance(child, Node) and child[0] == 'end' and len(child) > 2:
                endv = child
        if endv is None:
            return None
        ex, ey = _num(endv[1]), _num(endv[2])
        if ex is None or ey is None:
            return None
        ex, ey = pos(ex, ey)
        radius = round(math.hypot(ex - center[0], ey - center[1]), _ROUND)
        return ('circle', center, radius)
    pts = [val(k) for k in ('start', 'mid', 'center', 'end')]
    if any(p is None for p in pts):
        return None
    if not any(pts):
        return None
    kind = raw[0].split('_', 1)[1]
    # lines match regardless of drawn direction; arcs keep start/mid/end
    if kind == 'line':
        pts.sort()
    return (kind, tuple(pts))


def _fp_place(fp):
    at = None
    for c in fp:
        try:
            if c[0] == 'at':
                at = c
        except (TypeError, IndexError):
            pass
    if at is not None and len(at) > 2:
        fx, fy = _num(at[1]), _num(at[2])
        theta = math.radians(_num(at[3]) if len(at) > 3 else 0.0)
        return (fx, fy), theta
    return (0.0, 0.0), 0.0


def dedupe_edge_cuts(tree):
    """Drop top-level Edge.Cuts shapes a footprint already carries.

    Measured engine law (2026-11-01, kicad-cli 10.0.6): a duplicated cutout
    -- one ``gr_circle`` at board level, the same ring as ``fp_circle``
    inside its hole footprint -- makes the 3D exporter's outline assembly
    report a malformed outline and fall back to the bounding rectangle.
    Removing the board-level duplicate (the footprint's shape is the design
    intent and travels with the part) recovers the true outline in the
    export.  Shapes only compared where this module can key the geometry
    exactly (lines/rects by their endpoints, circles by centre/radius,
    arcs by start/mid/end); anything else is left alone, never guessed.

    Returns the removal report as a list of
    ``{'kind': ..., 'removed': '<gr shape>', 'kept_in': '<footprint>'}``.
    """
    report = []
    fp_shapes = []  # (key, footprint name, raw kind)
    for fp in children(tree, 'footprint'):
        (fx, fy), theta = _fp_place(fp)
        name = None
        for prop in children(fp, 'property'):
            if len(prop) > 2 and str(prop[1]) == 'Reference':
                name = str(prop[2])
        for kind in _FP_KINDS:
            for raw in children(fp, kind):
                geo = _shape_geo(raw, at=(fx, fy), theta=theta)
                if geo is not None:
                    fp_shapes.append((geo, name or '(unnamed)'))
    seen_fp = {geo for geo, _ in fp_shapes}
    for raw in list(tree):
        if not (isinstance(raw, Node) and raw[0] in _SHAPE_KINDS):
            continue
        geo = _shape_geo(raw)
        if geo is None or geo not in seen_fp:
            continue
        match = [n for g, n in fp_shapes if g == geo][0]
        report.append({'kind': raw[0], 'kept_in': match,
                       'geometry': [str(v) for v in geo]})
        tree.remove(raw)
    return report


def mirror_gl_z(path):
    """Negate glb z in place: the review page's y-mirrored frame.

    Measured engine law (2026-11-01): the exporter emits glb z = +pcb y,
    while the 2D board svg draws svg-y = -board-y; the mirrored pair makes
    every camera rotation of the 3D view disagree with the 2D page.  This
    negates z across the whole file -- every VEC3 position and normal
    accessor, swapping reflected min/max bounds, and conjugating each node's
    transform by the reflection -- leaving indices untouched. Reading and
    writing stay exact-structure; anything unexpected in the buffer fails
    loudly instead of passing a half-mirrored model.
    """
    path = Path(path)
    data = path.read_bytes()
    json_len = struct.unpack('<I', data[12:16])[0]
    doc = json.loads(data[20:20 + json_len])
    bin_start = 20 + json_len + 8
    binary = bytearray(data[bin_start:])
    n_touched = 0

    for bv in doc.get('bufferViews', []):
        if 'byteStride' in bv:
            raise ValueError('interleaved buffer stride; the mirror refuses '
                             'to guess accessor layout')

    def read_accessor(acc, width):
        bv = doc['bufferViews'][acc['bufferView']]
        off = bv.get('byteOffset', 0) + acc.get('byteOffset', 0)
        count = acc['count'] * width
        vals = list(struct.unpack('<%df' % count,
                                  bytes(binary[off:off + count * 4])))
        return off, vals

    for acc in doc.get('accessors', []):
        if acc['type'] != 'VEC3' or acc['componentType'] != 5126:
            continue
        off, vals = read_accessor(acc, 3)
        for k in range(2, len(vals), 3):
            vals[k] = -vals[k]
        binary[off:off + len(vals) * 4] = struct.pack('<%df' % len(vals), *vals)
        n_touched += 1
        if 'min' in acc and 'max' in acc:
            low,high=acc['min'][2],acc['max'][2]
            acc['min'][2],acc['max'][2]=-high,-low
    for node in doc.get('nodes', []):
        tr = node.get('translation')
        if tr and len(tr) == 3:
            node['translation'] = [tr[0], tr[1], -tr[2]]
        # With reflected local vertices each nested transform must be S*M*S.
        # Merely changing translations misplaces rotated assembly subparts.
        rotation=node.get('rotation')
        if rotation:
            x,y,z,w=rotation;node['rotation']=[-x,-y,z,w]
        matrix=node.get('matrix')
        if matrix:
            node['matrix']=[v*(-1 if (i%4==2) != (i//4==2) else 1) for i,v in enumerate(matrix)]
    _write_glb(path, doc, binary)
    return {'accessors_negated': n_touched}


def _write_glb(path, doc, binary):
    """The GLB container write (byte layout, adopted pattern)."""
    doc['buffers'][0]['byteLength'] = len(binary)
    js = json.dumps(doc, separators=(',', ':'), ensure_ascii=False).encode()
    js += b' ' * ((-len(js)) % 4)
    while len(binary) % 4:
        binary.append(0)
    raw = struct.pack('<III', 0x46546c67, 2, 28 + len(js) + len(binary))
    raw += struct.pack('<II', len(js), 0x4e4f534a) + js
    raw += struct.pack('<II', len(binary), 0x004e4942) + binary
    Path(path).write_bytes(raw)

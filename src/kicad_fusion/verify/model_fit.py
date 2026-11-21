"""Model fit pre-check: every assigned 3D model against its footprint, both sides, read-only.

Before a 3D model is used as evidence (a rendered view, a STEP assembly, a
clearance study) it has to be the right file, the right size, in the right
place and on the right side.  This check answers that per reference, for
EVERY modelled part on the top and on the bottom of the board, and writes
nothing but its report: the board and the models are opened for reading only.

Assignments come from the board's own ``(model ...)`` entries and from a model
map JSON as ``kfr review board3d`` reads it (``review/board3d.py``
``load_model_map``): an ``@REFERENCE`` key, else the footprint family name;
a board entry wins over the map, as it does there.

Per modelled reference:

``file``         the file exists and its sha256 equals the recorded one (the
                 map entry's ``sha256``, or a ``--pins`` record).
``scale``        the model's largest plan dimension against the footprint's
                 (pads and courtyard): outside ``scale_factor`` either way is
                 a units error; the nearest known factor (25.4, 10, 1000) is
                 named.
``centre``       the model's plan centre against the reference outline's
                 centre (courtyard, else the drawn Fab body).
``outline``      how much of the body's plan shadow lies inside that outline.
``pads``         how many copper pads the model's shadow reaches.
``side``         the bulk of the body is outside the board on the part's own
                 side, not turned into it.
``seat``         the lowest point is at the board surface of that side: not
                 sunk, and not floating above the allowed standoff.
``height``       the body height above its surface, against a limit when one
                 is supplied.
``orientation``  whether the pad contact pattern is met only in the assigned
                 quarter turn; a pattern that fits equally in another turn is
                 "not checked: no orientation feature".  No pin-1 mark is read
                 from a solid: a symmetric part's pin 1 cannot be told here.

Every tolerance is an input (``TOLERANCES`` holds the defaults and the report
repeats the values used).  Statuses are ``pass``, ``mismatch`` and
``not checked: <reason>``; a part without a model is ``not checked`` unless
the map declares it in ``missing_models``.

The plan shadow is the repository's existing one
(``emit/fab_outlines.shadow_polys``: meshed triangles projected and unioned,
with the same body rule for choosing body solids).  The placement law is
KiCad's own (``step_pcb_model.cpp`` ``getModelLocation``): scale, then the
model rotation as Rz(-rz) Ry(-ry) Rx(-rx), then the offset, in a frame with
x along the footprint's x, y UP and z away from the board on the part's side;
a bottom part is the same frame turned by Rx(pi).  So a model point lands at
footprint-file-local ``(x, -y)`` on top and ``(x, y)`` on the bottom, and its
z is always its height above the surface of its own side.
``tests/test_model_fit_native.py`` checks this law against the engine's own
STEP export.

Scope: this is a fit screen.  It does not qualify a model against a
manufacturer drawing, and equal extents never prove equal geometry
(``skills/kicad-pcb/references/model-parity-and-qualification.md``).

Exit codes: 0 every check passed; 5 a mismatch; 6 no mismatch but a check
could not be run; 2 tooling failure (unreadable board or map, bindings whose
bytes changed).

Usage::

    python -m kicad_fusion.verify.model_fit --board <board.kicad_pcb>
        [--root <project>] [--model-map <map.json>] [--pins <pins.json>]
        [--height-limit-top-mm X] [--height-limit-bottom-mm X]
        [--stated-thickness LABEL=MM ...] [--set NAME=VALUE ...]
        [--output <report.json>]
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

from .. import env, ocp
from ..emit import fab_outlines
from ..ir import sexpr
from ..ir.sexpr import child, children
from .pad_anchors import pad_polygon

SCHEMA_VERSION = 1
PASS, MISMATCH = 'pass', 'mismatch'

# Defaults only: each is an input (--set NAME=VALUE) and is repeated in the report.
TOLERANCES = {
    # largest plan dimension, model over footprint, allowed either way
    'scale_factor': 4.0,
    # model plan centre to reference outline centre
    'centre_tolerance_mm': 0.5,
    # share of the body's plan shadow that must lie inside the reference outline
    'min_outline_overlap': 0.95,
    # share of a pad's area the shadow must cover for the pad to count as reached
    'pad_touch_fraction': 0.05,
    # share of the copper pads the model must reach
    'min_pads_reached': 1.0,
    # how far below its surface a part without holes may reach
    'max_sink_mm': 0.02,
    # how far above its surface the lowest point may be when no standoff is recorded
    'max_standoff_mm': 0.1,
    # allowance on a recorded per-reference standoff
    'standoff_tolerance_mm': 0.02,
    # how far a lead may stand out of the far face of the board
    'max_lead_protrusion_mm': 2.5,
    # board thickness against a stated one
    'thickness_tolerance_mm': 0.01,
}

UNIT_FACTORS = (25.4, 10.0, 100.0, 1000.0)
CHECKS = ('file', 'scale', 'centre', 'outline', 'pads', 'side', 'seat', 'height', 'orientation')
FRAME = ('heights and seats are measured from the seat plane of the part\'s own side, '
         'positive away from the board; z_board_mm puts the top seat plane at 0 and the '
         'bottom one at -thickness, positive away from the top face (the engine\'s own '
         'STEP export seats models 0.04 mm further out on each side: measured, '
         'tests/test_model_fit_native.py)')


class ModelFitError(ValueError):
    """A tooling failure: an input this check cannot read at all."""


def not_checked(reason):
    return 'not checked: ' + reason


def sha(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


# ----------------------------------------------------------------- the board

def _floats(node, count, default=0.0):
    values = [float(v) for v in sexpr.atoms(node)[:count]] if node is not None else []
    return values + [default] * (count - len(values))


def _placer(fx, fy, theta):
    """Footprint-file-local point -> board mm.  The footprint angle reads
    clockwise-positive in the board's y-down frame (docs/findings.md, "3D model
    placement"); pads and drawn graphics share this law on both sides."""
    c, s = math.cos(math.radians(theta)), math.sin(math.radians(theta))
    return lambda x, y: (fx + x * c + y * s, fy - x * s + y * c)


def _graphic(node, place):
    """One drawn footprint graphic as a shapely geometry in board mm."""
    from shapely.geometry import LineString, Point, Polygon
    tag = node.tag
    if tag == 'fp_line':
        a, b = _floats(child(node, 'start'), 2), _floats(child(node, 'end'), 2)
        return LineString([place(*a), place(*b)]) if a != b else None
    if tag == 'fp_rect':
        (x0, y0), (x1, y1) = _floats(child(node, 'start'), 2), _floats(child(node, 'end'), 2)
        return Polygon([place(x0, y0), place(x1, y0), place(x1, y1), place(x0, y1)])
    if tag == 'fp_circle':
        centre, end = _floats(child(node, 'center'), 2), _floats(child(node, 'end'), 2)
        radius = math.hypot(end[0] - centre[0], end[1] - centre[1])
        return Point(place(*centre)).buffer(radius, 32) if radius > 0 else None
    if tag == 'fp_poly':
        pts = child(node, 'pts')
        ring = [place(*_floats(xy, 2)) for xy in children(pts, 'xy')] if pts is not None else []
        return Polygon(ring) if len(ring) >= 3 else None
    if tag == 'fp_arc':
        # start, mid, end: three points are drawn as the chord pair -- enough
        # for an extent, and an arc is never taken as a closed outline
        points = [_floats(child(node, key), 2) for key in ('start', 'mid', 'end')
                  if child(node, key) is not None]
        return LineString([place(*p) for p in points]) if len(points) >= 2 else None
    return None


def _model_node(node):
    def vector(tag, default):
        holder = child(node, tag)
        return _floats(child(holder, 'xyz') if holder is not None else None, 3, default)
    return {'raw': str(node[1]) if len(node) > 1 else '',
            'offset': vector('offset', 0.0), 'rotate': vector('rotate', 0.0),
            'scale': vector('scale', 1.0)}


def read_board(board_path):
    """Thickness and, per footprint: placement, side, pads, drawn graphics per
    layer and the ``(model ...)`` entries.  Reads; never writes."""
    try:
        tree = sexpr.parse(Path(board_path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as error:
        raise ModelFitError('cannot read the board: %s' % error)
    if getattr(tree, 'tag', None) != 'kicad_pcb':
        raise ModelFitError('not a KiCad board: %s' % board_path)
    general = child(tree, 'general')
    thickness = sexpr.value(general, 'thickness') if general is not None else None
    footprints = []
    for fp in children(tree, 'footprint'):
        reference = next((str(p[2]) for p in children(fp, 'property')
                          if len(p) > 2 and str(p[1]) == 'Reference'), '')
        fx, fy, theta = _floats(child(fp, 'at'), 3)
        layer = sexpr.value(fp, 'layer', 'F.Cu')
        side = 'bottom' if str(layer).startswith('B.') else 'top'
        place = _placer(fx, fy, theta)
        pads = []
        for pad in children(fp, 'pad'):
            leaves = sexpr.atoms(pad)
            px, py, angle = _floats(child(pad, 'at'), 3)
            x, y = place(px, py)
            size = _floats(child(pad, 'size'), 2)
            layers = [str(v) for v in sexpr.atoms(child(pad, 'layers'))] \
                if child(pad, 'layers') is not None else []
            drill = child(pad, 'drill')
            drilled = [v for v in sexpr.atoms(drill)] if drill is not None else []
            numbers = [float(v) for v in drilled if _is_number(v)]
            ratio = sexpr.value(pad, 'roundrect_rratio')
            pads.append({
                'reference': reference, 'name': str(leaves[0]) if leaves else '',
                'kind': str(leaves[1]) if len(leaves) > 1 else '',
                'pad_shape': str(leaves[2]) if len(leaves) > 2 else 'rect',
                'x': x, 'y': y, 'w': size[0], 'h': size[1] or size[0],
                # the pad angle in the file is absolute (it already carries the
                # footprint's), docs/findings.md 2026-11-18
                'degrees': angle % 360, 'rratio': float(ratio) if ratio is not None else 0.25,
                'drill': max(numbers) if numbers else 0.0,
                'copper': any(token.endswith('.Cu') for token in layers)})
        graphics = {}
        for node in fp:
            if isinstance(node, sexpr.Node) and node.tag.startswith('fp_') \
                    and node.tag != 'fp_text':
                shape = _graphic(node, place)
                if shape is not None:
                    graphics.setdefault(str(sexpr.value(node, 'layer', '')), []).append(shape)
        footprints.append({
            'reference': reference, 'family': str(fp[1]) if len(fp) > 1 else '',
            'at': (fx, fy), 'theta': theta, 'side': side, 'pads': pads,
            'graphics': graphics, 'models': [_model_node(m) for m in children(fp, 'model')]})
    return {'thickness_mm': float(thickness) if thickness is not None else None,
            'footprints': footprints}


def _is_number(text):
    try:
        float(text)
        return True
    except (TypeError, ValueError):
        return False


def reference_outline(footprint):
    """(area geometry, name, closed) of the outline a body is compared with:
    the courtyard of the part's own side, else the drawn Fab body of that
    side.  Lines that close are polygonized; lines that do not give their
    bounding box and say so."""
    from shapely.geometry import LineString
    from shapely.ops import polygonize, unary_union
    prefix = 'B.' if footprint['side'] == 'bottom' else 'F.'
    for layer, name in ((prefix + 'CrtYd', 'courtyard'), (prefix + 'Fab', 'Fab body graphics')):
        shapes = footprint['graphics'].get(layer) or []
        if not shapes:
            continue
        lines = [s for s in shapes if isinstance(s, LineString)]
        areas = [s for s in shapes if not isinstance(s, LineString)]
        areas += list(polygonize(unary_union(lines))) if lines else []
        closed = unary_union(areas) if areas else None
        everything = unary_union(shapes)
        if closed is not None and not closed.is_empty and \
                closed.envelope.area >= 0.98 * everything.envelope.area:
            return closed, '%s (%s)' % (name, layer), True
        if everything.envelope.area > 0:
            return everything.envelope, '%s (%s), bounding box of open lines' % (name, layer), False
    return None, None, False


# ------------------------------------------------------------ the assignments

def load_assignments(board, board_path, root=None, model_map=None, pins=None):
    """reference -> assignment, plus the map's declared ``missing_models``.

    Mirrors ``review/board3d.py``: ``@REFERENCE`` before the family name, and
    the board's own ``(model ...)`` entry before the map.  Nothing is resolved
    by likeness: an assignment either names a file or there is none.
    """
    board_dir = Path(board_path).resolve().parent
    entries, declared_missing, map_record = {}, [], None
    if model_map is not None:
        map_path = Path(model_map)
        try:
            document = json.loads(map_path.read_bytes())
        except (OSError, ValueError) as error:
            raise ModelFitError('cannot read the model map: %s' % error)
        if document.get('schema_version') != SCHEMA_VERSION or \
                not isinstance(document.get('models'), dict):
            raise ModelFitError('model map declares no schema_version %d with models: %s'
                                % (SCHEMA_VERSION, map_path))
        entries = document['models']
        declared_missing = [str(r) for r in document.get('missing_models', [])]
        map_record = {'path': str(map_path), 'sha256': sha(map_path)}
    recorded_pins = {}
    if pins is not None:
        try:
            recorded_pins = json.loads(Path(pins).read_bytes())
        except (OSError, ValueError) as error:
            raise ModelFitError('cannot read the pins record: %s' % error)
    base = Path(root).resolve() if root is not None else None
    assignments = {}
    for footprint in board['footprints']:
        reference, own = footprint['reference'], footprint['models']
        if len(own) > 1:
            assignments[reference] = {'unsupported': '%d (model ...) entries on one footprint'
                                                     % len(own)}
            continue
        if own:
            raw = own[0]['raw']
            path, unresolved = _board_model_path(raw, board_dir)
            assignments[reference] = {
                'source': 'board (model ...) entry', 'declared_path': raw, 'path': path,
                'unresolved': unresolved, 'offset': own[0]['offset'],
                'rotate': own[0]['rotate'], 'scale': own[0]['scale'],
                'recorded_sha256': recorded_pins.get('@' + reference), 'standoff_mm': None}
            continue
        key = '@' + reference if '@' + reference in entries else footprint['family']
        spec = entries.get(key)
        if spec is None:
            continue
        path, unresolved = None, None
        if 'path' in spec:
            path = Path(spec['path'])
            if not path.is_absolute():
                if base is None:
                    raise ModelFitError('the model map uses project-relative paths: give --root')
                path = base / path
        elif 'stock' in spec:
            try:
                path = env.kicad_root() / 'share' / 'kicad' / '3dmodels' / spec['stock']
            except Exception as error:      # no KiCad installation resolved
                unresolved = 'stock model needs the KiCad installation: %s' % error
        else:
            raise ModelFitError('model map entry %r carries neither path nor stock' % key)
        assignments[reference] = {
            'source': 'model map entry %s' % key,
            'declared_path': str(spec.get('path', spec.get('stock'))), 'path': path,
            'unresolved': unresolved,
            'offset': [float(v) for v in spec.get('offset', [0, 0, 0])],
            'rotate': [float(v) for v in spec.get('rotate', [0, 0, 0])],
            'scale': [float(v) for v in spec.get('scale', [1, 1, 1])],
            'recorded_sha256': spec.get('sha256') or recorded_pins.get(key),
            'standoff_mm': spec.get('standoff_mm')}
    return assignments, declared_missing, map_record


def _board_model_path(raw, board_dir):
    text = raw.replace('${KIPRJMOD}', str(board_dir))
    if '${' in text:
        name = text[text.index('${') + 2:text.index('}', text.index('${'))]
        if name.endswith('_3DMODEL_DIR'):
            try:
                text = text.replace('${%s}' % name,
                                    str(env.kicad_root() / 'share' / 'kicad' / '3dmodels'))
            except Exception as error:
                return None, 'model path needs the KiCad installation: %s' % error
        else:
            return None, 'model path variable %s is not resolved here' % name
    path = Path(text)
    return (path if path.is_absolute() else board_dir / path), None


# ------------------------------------------------------- the model's geometry

def placement_matrix(offset, rotate, scale):
    """3x4 rows of the model -> footprint-frame transform (KiCad's law):
    scale, Rx(-rx), Ry(-ry), Rz(-rz), then the offset."""
    rx, ry, rz = (-math.radians(v) for v in rotate)
    cx, sx, cy, sy, cz, sz = (math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry),
                              math.cos(rz), math.sin(rz))
    mx = [[1, 0, 0], [0, cx, -sx], [0, sx, cx]]
    my = [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]
    mz = [[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]

    def mul(a, b):
        return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    rotation = mul(mz, mul(my, mx))
    return [[rotation[i][j] * scale[j] for j in range(3)] + [offset[i]] for i in range(3)]


def measure_model(path, offset, rotate, scale, deflection=fab_outlines.SHADOW_DEFLECTION):
    """The placed model in its footprint frame: extents, body solids, plan
    shadows.  Needs the OCP bindings; raises ImportError without them."""
    import OCP  # noqa: F401  (resolved, hash-checked, by kicad_fusion.ocp)
    from OCP.STEPControl import STEPControl_Reader
    from OCP.BRepBuilderAPI import BRepBuilderAPI_GTransform, BRepBuilderAPI_Transform
    from OCP.gp import gp_GTrsf, gp_Trsf
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.GProp import GProp_GProps
    from OCP.BRepGProp import BRepGProp
    from OCP.Message import Message, Message_Gravity
    from shapely.ops import unary_union
    for printer in Message.DefaultMessenger_s().Printers():
        printer.SetTraceLevel(Message_Gravity.Message_Fail)     # keep stdout a report
    reader = STEPControl_Reader()
    if int(reader.ReadFile(str(path))) != 1 or not reader.TransferRoots():
        raise ValueError('the STEP reader could not read the file')
    shape = reader.OneShape()
    if shape.IsNull():
        raise ValueError('the STEP file holds no shape')
    rows = placement_matrix(offset, rotate, scale)
    if max(scale) - min(scale) < 1e-12:
        trsf = gp_Trsf()
        trsf.SetValues(*[value for row in rows for value in row])
        shape = BRepBuilderAPI_Transform(shape, trsf, True).Shape()
    else:
        general = gp_GTrsf()
        for i in range(3):
            for j in range(4):
                general.SetValue(i + 1, j + 1, rows[i][j])
        shape = BRepBuilderAPI_GTransform(shape, general, True).Shape()

    def bounds(item):
        box = Bnd_Box()
        BRepBndLib.AddOptimal_s(item, box, False, False)
        return None if box.IsVoid() else tuple(box.Get())
    whole = bounds(shape)
    if whole is None:
        raise ValueError('the STEP file holds no geometry')
    solids = []
    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        solid = explorer.Current()
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(solid, props)
        box = bounds(solid)
        if box is not None and abs(props.Mass()) > 1e-9:
            solids.append({'shape': solid, 'bounds': box})
        explorer.Next()

    def is_body(row):
        x0, y0, z0, x1, y1, z1 = row['bounds']
        return z1 - z0 > fab_outlines.BODY_MIN_DZ and \
            min(x1 - x0, y1 - y0) > fab_outlines.BODY_MIN_PLAN
    bodies = [row for row in solids if is_body(row)]
    others = [row for row in solids if not is_body(row)]
    pieces = solids or [{'shape': shape, 'bounds': whole}]

    def shadow(items):
        return unary_union([poly for item in items
                            for poly in fab_outlines.shadow_polys(item, deflection)]).buffer(0)
    shadow_all = shadow(pieces)
    shadow_body = shadow(bodies) if bodies and others else shadow_all
    props = GProp_GProps()
    if solids:
        BRepGProp.VolumeProperties_s(shape, props)
    else:
        BRepGProp.SurfaceProperties_s(shape, props)
    return {
        'bounds': whole, 'bulk_z': props.CentreOfMass().Z(), 'solids': len(solids),
        'body_solids': len(bodies), 'other_solids': len(others),
        'separable': bool(bodies and others),
        'body_z': (min(r['bounds'][2] for r in bodies), max(r['bounds'][5] for r in bodies))
        if bodies else None,
        'shadow_all': shadow_all, 'shadow_body': shadow_body,
        # the mesh nodes under the surface plane: what a sunk model is sunk WITH
        'low_nodes': _nodes_below(shape, 0.0),
        'body_rule': 'solids taller than %.1f mm and wider than %.1f mm in plan'
                     % (fab_outlines.BODY_MIN_DZ, fab_outlines.BODY_MIN_PLAN)}


def _nodes_below(shape, level):
    """(x, y, z) of the meshed shape's nodes with z under ``level``."""
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS
    from OCP.BRep import BRep_Tool
    nodes = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face_s(explorer.Current())
        mesh = BRep_Tool.Triangulation_s(face, face.Location())
        if mesh is not None:
            move = face.Location().Transformation()
            for i in range(1, mesh.NbNodes() + 1):
                point = mesh.Node(i).Transformed(move)
                if point.Z() < level:
                    nodes.append((point.X(), point.Y(), point.Z()))
        explorer.Next()
    return nodes


def to_board(geometry, footprint):
    """A footprint-frame plan geometry (x, y up) in board mm: file-local
    (x, -y) on top, (x, y) on the bottom, then the footprint's placement."""
    from shapely.affinity import affine_transform
    fx, fy = footprint['at']
    c, s = math.cos(math.radians(footprint['theta'])), math.sin(math.radians(footprint['theta']))
    sign = 1.0 if footprint['side'] == 'bottom' else -1.0
    return affine_transform(geometry, [c, sign * s, -s, sign * c, fx, fy])


def to_board_point(x, y, footprint):
    """One footprint-frame plan point in board mm (the law of :func:`to_board`)."""
    sign = 1.0 if footprint['side'] == 'bottom' else -1.0
    return _placer(footprint['at'][0], footprint['at'][1], footprint['theta'])(x, sign * y)


# ------------------------------------------------------------------ the checks

def _round(value, digits=4):
    if isinstance(value, (list, tuple)):
        return [_round(v, digits) for v in value]
    return round(float(value), digits)


def _centre(bounds):
    return ((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)


def _extent(bounds):
    return max(bounds[2] - bounds[0], bounds[3] - bounds[1])


def _reached(pads, shadow, fraction):
    """Names of the copper pads whose area the shadow covers by at least ``fraction``."""
    hit = []
    for pad, polygon in pads:
        if polygon.area > 0 and shadow.intersection(polygon).area >= fraction * polygon.area:
            hit.append(pad['name'])
    return hit


def check_geometry(footprint, assignment, measured, thickness, tol, height_limit):
    """The seven geometric checks for one placed model.  Pure: ``measured`` is
    what :func:`measure_model` returned."""
    from shapely.affinity import rotate as turn
    from shapely.ops import unary_union
    checks = {}
    x0, y0, z0, x1, y1, z1 = measured['bounds']
    shadow_all = to_board(measured['shadow_all'], footprint)
    shadow_body = to_board(measured['shadow_body'], footprint)
    copper = [(pad, pad_polygon(pad)) for pad in footprint['pads']
              if pad['copper'] and pad['w'] and pad['h']]
    holes = [pad for pad in footprint['pads'] if pad['drill'] > 0]
    outline, outline_name, closed = reference_outline(footprint)

    # scale ----------------------------------------------------------------
    parts = [polygon for _, polygon in copper] + ([outline] if outline is not None else [])
    if not parts:
        checks['scale'] = {'status': not_checked('footprint has no copper pad and no outline '
                                                 'to compare a size with')}
    else:
        reference = unary_union(parts).bounds
        model_extent, footprint_extent = _extent(shadow_all.bounds), _extent(reference)
        ratio = model_extent / footprint_extent
        row = {'model_plan_extent_mm': _round(model_extent),
               'footprint_plan_extent_mm': _round(footprint_extent),
               'ratio': _round(ratio), 'allowed_factor': tol['scale_factor'],
               'assigned_scale': assignment['scale'],
               'footprint_extent_from': 'copper pads' + (' and ' + outline_name
                                                         if outline is not None else '')}
        if 1 / tol['scale_factor'] <= ratio <= tol['scale_factor']:
            row['status'] = PASS
        else:
            row['status'] = MISMATCH
            factor = ratio if ratio > 1 else 1 / ratio
            nearest = min(UNIT_FACTORS, key=lambda f: abs(math.log(factor / f)))
            row['nearest_unit_factor'] = '%s %g' % ('too large by about' if ratio > 1
                                                    else 'too small by about', nearest)
        checks['scale'] = row

    # centre and outline -----------------------------------------------------
    pad_centre = _centre(unary_union([p for _, p in copper]).bounds) if copper else None
    model_centre = _centre(shadow_all.bounds)
    row = {'model_plan_centre_mm': _round(model_centre)}
    if pad_centre is not None:
        row['offset_to_pad_centre_mm'] = _round(math.dist(model_centre, pad_centre))
    if outline is None:
        row['status'] = not_checked('footprint has no courtyard and no Fab body on its side; '
                                    'the offset to the pad centre is reported, not judged')
        checks['outline'] = {'status': not_checked('footprint has no courtyard and no Fab '
                                                   'body on its side')}
    else:
        reference_centre = _centre(outline.bounds)
        offset = math.dist(model_centre, reference_centre)
        row.update(reference=outline_name, reference_centre_mm=_round(reference_centre),
                   offset_mm=_round(offset), tolerance_mm=tol['centre_tolerance_mm'],
                   status=PASS if offset <= tol['centre_tolerance_mm'] else MISMATCH)
        inside = shadow_body.intersection(outline).area / shadow_body.area \
            if shadow_body.area > 0 else 0.0
        checks['outline'] = {
            'reference': outline_name, 'reference_closed': closed,
            'body_shadow_area_mm2': _round(shadow_body.area),
            'reference_area_mm2': _round(outline.area),
            'body_inside_reference': _round(inside),
            'body_bounds_mm': _round(shadow_body.bounds),
            'reference_bounds_mm': _round(outline.bounds),
            'required': tol['min_outline_overlap'],
            'body_shadow_from': 'body solids' if measured['separable'] else 'all solids',
            'status': PASS if inside >= tol['min_outline_overlap'] else MISMATCH}
    checks['centre'] = row

    # pads -------------------------------------------------------------------
    if not copper:
        checks['pads'] = {'status': not_checked('footprint has no copper pad')}
        checks['orientation'] = {'status': not_checked('footprint has no copper pad')}
    else:
        names = [pad['name'] for pad, _ in copper]
        hit = _reached(copper, shadow_all, tol['pad_touch_fraction'])
        share = len(hit) / len(names)
        missed = [n for n in names if n not in hit] if len(hit) < len(names) else []
        checks['pads'] = {
            'copper_pads': len(names), 'reached': len(hit), 'share': _round(share),
            'required_share': tol['min_pads_reached'],
            'pad_touch_fraction': tol['pad_touch_fraction'], 'not_reached': missed[:24],
            'status': PASS if share >= tol['min_pads_reached'] else MISMATCH}

        # orientation: the same contact count in each quarter turn about the pad centre
        counts = {}
        for angle in (0, 90, 180, 270):
            turned = turn(shadow_all, angle, origin=pad_centre) if angle else shadow_all
            counts[angle] = len(_reached(copper, turned, tol['pad_touch_fraction']))
        total, assigned = len(names), counts[0]
        equal = [a for a in (90, 180, 270) if counts[a] >= assigned]
        better = [a for a in (90, 180, 270) if counts[a] > assigned]
        row = {'method': 'copper pads reached by the model\'s plan shadow in each quarter '
                         'turn about the pad centre',
               'pads_reached_by_turn_deg': {str(a): counts[a] for a in counts},
               'copper_pads': total,
               'pin_1': 'no pin-1 mark is read from a solid; a unique quarter turn fixes '
                        'every pin only as far as the model is the part'}
        if better:
            row['status'] = MISMATCH
            row['detail'] = 'reaches more pads turned by %s degrees (%d of %d) than as ' \
                            'assigned (%d of %d)' % (better[0], counts[better[0]], total,
                                                     assigned, total)
        elif assigned < total:
            row['status'] = not_checked('the model reaches %d of %d pads as assigned and no '
                                        'more in any quarter turn' % (assigned, total))
        elif equal:
            row['status'] = not_checked('no orientation feature: the contact pattern fits '
                                        'equally turned by %s degrees'
                                        % ', '.join(str(a) for a in equal))
        else:
            row['status'] = PASS
        checks['orientation'] = row

    # side, seat, height -------------------------------------------------------
    body_z = measured['body_z'] if measured['separable'] else (z0, z1)
    checks['side'] = {
        'footprint_side': footprint['side'],
        'centre_of_volume_above_surface_mm': _round(measured['bulk_z']),
        'model_span_above_surface_mm': _round((z0, z1)),
        'status': PASS if measured['bulk_z'] > 0 else MISMATCH}
    if checks['side']['status'] == MISMATCH:
        checks['side']['detail'] = ('the centre of the model\'s volume lies %.4f mm inside or '
                                    'beyond the board, not outside its %s face'
                                    % (-measured['bulk_z'], footprint['side']))

    recorded = assignment.get('standoff_mm')
    ceiling = (float(recorded) + tol['standoff_tolerance_mm']) if recorded is not None \
        else tol['max_standoff_mm']
    row = {'lowest_point_mm': _round(z0), 'assigned_offset_z_mm': assignment['offset'][2],
           'max_sink_mm': tol['max_sink_mm'], 'max_standoff_mm': _round(ceiling),
           'standoff_limit_from': 'recorded standoff_mm %s + tolerance' % recorded
                                  if recorded is not None else 'max_standoff_mm',
           'footprint_holes': len(holes)}
    if thickness is not None:
        sign = 1 if footprint['side'] == 'top' else -1
        base = 0.0 if footprint['side'] == 'top' else -thickness
        row['z_board_mm'] = _round(sorted((base + sign * z0, base + sign * z1)))
    # The lowest point is the seat unless something reaches into the board.  Then
    # a footprint WITH holes may carry leads: the seat is the lowest body solid
    # when the leads are solids of their own, and cannot be told when they are not.
    seat, into_board = z0, z0 < -tol['max_sink_mm']
    if into_board:
        low = [to_board_point(x, y, footprint) for x, y, z in measured['low_nodes']
               if z < -tol['max_sink_mm']]
        if low:
            row['below_surface_plan_bounds_mm'] = _round(
                (min(p[0] for p in low), min(p[1] for p in low),
                 max(p[0] for p in low), max(p[1] for p in low)))
            row['model_plan_bounds_mm'] = _round(shadow_all.bounds)
    if into_board and holes:
        if measured['separable']:
            seat = body_z[0]
            row['seat_from'] = 'lowest body solid (the footprint has holes; leads are apart)'
        else:
            seat = None
    if seat is None:
        row['status'] = not_checked('the footprint has holes and the model is one solid: '
                                    'the seating plane cannot be told from the leads')
    else:
        row['seat_mm'] = _round(seat)
        if seat < -tol['max_sink_mm']:
            row.update(status=MISMATCH, detail='sunk %.4f mm into the board%s' % (
                -seat, '' if holes else ' (the footprint has no hole)'))
        elif seat > ceiling:
            row.update(status=MISMATCH, detail='floating %.4f mm above the board' % seat)
        else:
            row['status'] = PASS
    if into_board and holes and thickness is not None and row['status'] != MISMATCH:
        beyond = -z0 - thickness
        row['beyond_far_face_mm'] = _round(beyond)
        if beyond > tol['max_lead_protrusion_mm']:
            row.update(status=MISMATCH, detail='reaches %.4f mm beyond the far face' % beyond)
    checks['seat'] = row

    row = {'height_above_surface_mm': _round(z1), 'limit_mm': height_limit}
    if height_limit is None:
        row['status'] = not_checked('no height limit supplied for the %s side'
                                    % footprint['side'])
    else:
        row['status'] = PASS if z1 <= height_limit else MISMATCH
    checks['height'] = row
    return checks


def check_part(footprint, assignment, thickness, tol, height_limit, measure=measure_model,
               cache=None):
    """One modelled reference: its file check, then the geometry checks."""
    row = {'reference': footprint['reference'], 'footprint': footprint['family'],
           'side': footprint['side'], 'position_mm': list(footprint['at']),
           'rotation_deg': footprint['theta'],
           'source': assignment.get('source', 'board (model ...) entries'), 'checks': {}}
    checks = row['checks']
    blocked = None
    if 'unsupported' in assignment:
        blocked = assignment['unsupported'] + ' is not supported'
        checks['file'] = {'status': not_checked(blocked)}
    else:
        path = assignment['path']
        row['model'] = {'declared_path': assignment['declared_path'],
                        'path': str(path) if path is not None else None,
                        'offset': assignment['offset'], 'rotate': assignment['rotate'],
                        'scale': assignment['scale']}
        if path is None:
            blocked = assignment['unresolved']
            checks['file'] = {'status': not_checked(blocked)}
        elif not Path(path).is_file():
            blocked = 'the model file is missing'
            checks['file'] = {'status': MISMATCH, 'detail': blocked}
        else:
            digest, recorded = sha(path), assignment.get('recorded_sha256')
            row['model']['sha256'] = digest
            checks['file'] = {'sha256': digest, 'recorded_sha256': recorded}
            if recorded is None:
                checks['file']['status'] = not_checked('no sha256 is recorded for this assignment')
            elif digest != recorded:
                checks['file'].update(status=MISMATCH, detail='the file is not the recorded one')
            else:
                checks['file']['status'] = PASS
            if Path(path).suffix.lower() not in ('.step', '.stp'):
                blocked = 'only STEP geometry is read (%s)' % (Path(path).suffix or 'no suffix')
    if blocked is None:
        key = (row['model']['sha256'], tuple(assignment['offset']), tuple(assignment['rotate']),
               tuple(assignment['scale']))
        try:
            if cache is not None and key in cache:
                measured = cache[key]
            else:
                measured = measure(path, assignment['offset'], assignment['rotate'],
                                   assignment['scale'])
                if cache is not None:
                    cache[key] = measured
        except ocp.Changed:
            raise
        except ImportError as error:
            blocked = 'the OCP bindings are unavailable: %s' % error
        except Exception as error:      # an unreadable model is a finding about that model
            blocked = None
            checks['file'].update(status=MISMATCH, detail='the model cannot be read: %s' % error)
            blocked_after = 'the model cannot be read'
            for name in CHECKS[1:]:
                checks[name] = {'status': not_checked(blocked_after)}
        else:
            row['model'].update(
                solids=measured['solids'], body_solids=measured['body_solids'],
                bounds_in_footprint_frame_mm=_round(measured['bounds']),
                plan_bounds_board_mm=_round(to_board(measured['shadow_all'], footprint).bounds),
                span_above_surface_mm=_round((measured['bounds'][2], measured['bounds'][5])),
                body_rule=measured['body_rule'])
            checks.update(check_geometry(footprint, assignment, measured, thickness, tol,
                                         height_limit))
    if blocked is not None:
        for name in CHECKS[1:]:
            checks[name] = {'status': not_checked(blocked)}
    statuses = [checks[name]['status'] for name in CHECKS]
    row['status'] = MISMATCH if MISMATCH in statuses else \
        PASS if all(s == PASS for s in statuses) else 'not checked'
    return row


def run(board_path, root=None, model_map=None, pins=None, tolerances=None,
        height_limits=None, stated_thickness=None, measure=measure_model):
    """The whole report for one board.  Reads the board, the map and the
    models; writes nothing."""
    tol = dict(TOLERANCES)
    unknown = sorted(set(tolerances or {}) - set(TOLERANCES))
    if unknown:
        raise ModelFitError('unknown tolerance: ' + ', '.join(unknown))
    tol.update(tolerances or {})
    height_limits = height_limits or {}
    board_path = Path(board_path)
    board = read_board(board_path)
    board_sha = sha(board_path)
    assignments, declared_missing, map_record = load_assignments(
        board, board_path, root, model_map, pins)
    thickness = board['thickness_mm']
    try:
        bindings = ocp.describe()
    except ocp.Changed:
        raise
    except ImportError as error:
        bindings = {'unavailable': str(error)}

    parts, unmodelled, cache = [], [], {}
    for footprint in board['footprints']:
        assignment = assignments.get(footprint['reference'])
        if assignment is None:
            declared = footprint['reference'] in declared_missing
            unmodelled.append({
                'reference': footprint['reference'], 'footprint': footprint['family'],
                'side': footprint['side'],
                'status': 'declared without a model (missing_models)' if declared
                else not_checked('no model is assigned')})
            continue
        parts.append(check_part(footprint, assignment, thickness, tol,
                                height_limits.get(footprint['side']), measure, cache))

    board_checks = {}
    wrongly_declared = sorted(r for r in declared_missing if r in assignments)
    absent = sorted(set(declared_missing) - {f['reference'] for f in board['footprints']})
    board_checks['coverage'] = {
        'footprints': len(board['footprints']), 'modelled': len(parts),
        'declared_without_model': sorted(u['reference'] for u in unmodelled
                                         if not u['status'].startswith('not checked')),
        'without_model_undeclared': sorted(u['reference'] for u in unmodelled
                                           if u['status'].startswith('not checked')),
        'declared_missing_but_modelled': wrongly_declared,
        'declared_missing_but_not_on_board': absent,
        'status': MISMATCH if wrongly_declared or absent else PASS}
    row = {'board_thickness_mm': thickness, 'tolerance_mm': tol['thickness_tolerance_mm'],
           'stated': []}
    if thickness is None:
        row['status'] = not_checked('the board states no thickness')
    else:
        for label, value in (stated_thickness or {}).items():
            difference = thickness - value
            row['stated'].append({
                'label': label, 'thickness_mm': value, 'board_minus_stated_mm': _round(difference),
                'agrees': abs(difference) <= tol['thickness_tolerance_mm'],
                'bottom_face_z_board_mm': {'board_file': _round(-thickness),
                                           'stated': _round(-value)}})
        if not row['stated']:
            row['status'] = not_checked('no stated thickness supplied to compare with')
        else:
            row['status'] = PASS if all(s['agrees'] for s in row['stated']) else MISMATCH
            row['note'] = ('every seat and height is measured from the surface of the part\'s '
                           'own side, so it does not depend on the thickness; the thickness '
                           'moves the bottom face, and with it every bottom-side part, by '
                           'board_minus_stated_mm in z_board_mm')
    board_checks['thickness'] = row

    mismatches, unchecked = [], []
    for name, check in board_checks.items():
        _collect('(board)', name, check, mismatches, unchecked)
    for part in parts:
        for name in CHECKS:
            _collect(part['reference'], name, part['checks'][name], mismatches, unchecked)
    for row in unmodelled:
        if row['status'].startswith('not checked'):
            unchecked.append({'reference': row['reference'], 'check': 'model',
                              'reason': row['status'][len('not checked: '):]})
    sides = {}
    for side in ('top', 'bottom'):
        mine = [p for p in parts if p['side'] == side]
        sides[side] = {
            'footprints': sum(1 for f in board['footprints'] if f['side'] == side),
            'modelled': len(mine),
            'pass': sum(1 for p in mine if p['status'] == PASS),
            'mismatch': sum(1 for p in mine if p['status'] == MISMATCH),
            'not_checked': sum(1 for p in mine if p['status'] == 'not checked'),
            'references': [p['reference'] for p in mine]}
    exit_code = 5 if mismatches else 6 if unchecked else 0
    return {
        'schema_version': SCHEMA_VERSION, 'tool': 'kicad_fusion.verify.model_fit',
        'board': {'path': str(board_path), 'sha256': board_sha, 'thickness_mm': thickness},
        'model_map': map_record, 'bindings': bindings, 'tolerances': tol,
        'height_limits_mm': {side: height_limits.get(side) for side in ('top', 'bottom')},
        'frame': FRAME, 'board_checks': board_checks, 'parts': parts, 'unmodelled': unmodelled,
        'summary': {
            'footprints': len(board['footprints']), 'modelled': len(parts), 'sides': sides,
            'parts_pass': sum(1 for p in parts if p['status'] == PASS),
            'parts_mismatch': sum(1 for p in parts if p['status'] == MISMATCH),
            'parts_not_checked': sum(1 for p in parts if p['status'] == 'not checked'),
            'mismatches': mismatches, 'not_checked': unchecked,
            'exit_code': exit_code,
            'scope': 'fit screen only: file identity, size, plan position, side, seat, height '
                     'and contact pattern; manufacturer qualification of a model is separate'}}


def _collect(reference, name, check, mismatches, unchecked):
    status = check['status']
    if status == MISMATCH:
        row = {'reference': reference, 'check': name}
        if 'detail' in check:
            row['detail'] = check['detail']
        mismatches.append(row)
    elif status != PASS:
        unchecked.append({'reference': reference, 'check': name,
                          'reason': status[len('not checked: '):]})


def table(report):
    """A fixed-width per-part table of the check statuses, for a terminal."""
    short = {PASS: 'pass', MISMATCH: 'MISMATCH'}
    lines = ['%-8s %-6s %s' % ('ref', 'side', ' '.join('%-11s' % name for name in CHECKS))]
    for part in report['parts']:
        lines.append('%-8s %-6s %s' % (
            part['reference'], part['side'],
            ' '.join('%-11s' % short.get(part['checks'][name]['status'], 'not checked')
                     for name in CHECKS)))
    for row in report['unmodelled']:
        lines.append('%-8s %-6s %s' % (row['reference'], row['side'], row['status']))
    return '\n'.join(lines)


def _pairs(values, what, number=True):
    out = {}
    for item in values or ():
        name, separator, value = item.partition('=')
        if not separator or not name:
            raise ModelFitError('%s must be NAME=VALUE: %s' % (what, item))
        try:
            out[name] = float(value) if number else value
        except ValueError:
            raise ModelFitError('%s needs a number: %s' % (what, item))
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--board', type=Path, required=True)
    parser.add_argument('--root', type=Path,
                        help='project root the model map\'s relative paths resolve against')
    parser.add_argument('--model-map', type=Path,
                        help='model map JSON (default: <root>/review/model-map.json when present)')
    parser.add_argument('--pins', type=Path, help='recorded sha256 per map key (JSON object)')
    parser.add_argument('--height-limit-top-mm', type=float)
    parser.add_argument('--height-limit-bottom-mm', type=float)
    parser.add_argument('--stated-thickness', action='append', metavar='LABEL=MM',
                        help='a thickness stated elsewhere, compared with the board\'s (repeatable)')
    parser.add_argument('--set', action='append', metavar='NAME=VALUE', dest='tolerances',
                        help='override a tolerance: ' + ', '.join(sorted(TOLERANCES)))
    parser.add_argument('--output', type=Path, help='write the full JSON report here')
    args = parser.parse_args(argv)
    try:
        model_map = args.model_map
        if model_map is None and args.root is not None and \
                (args.root / 'review' / 'model-map.json').is_file():
            model_map = args.root / 'review' / 'model-map.json'
        report = run(args.board, args.root, model_map, args.pins,
                     _pairs(args.tolerances, '--set'),
                     {'top': args.height_limit_top_mm, 'bottom': args.height_limit_bottom_mm},
                     _pairs(args.stated_thickness, '--stated-thickness'))
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    except (ModelFitError, ocp.Changed, OSError) as error:
        print(json.dumps({'error': str(error)}))
        return 2
    if args.output:
        summary = report['summary']
        reasons = {}
        for row in summary['not_checked']:
            reasons.setdefault('%s: %s' % (row['check'], row['reason']), []).append(row['reference'])
        print(table(report))
        print(json.dumps({
            'footprints': summary['footprints'], 'modelled': summary['modelled'],
            'sides': {side: {k: v for k, v in row.items() if k != 'references'}
                      for side, row in summary['sides'].items()},
            'board_checks': {name: check['status']
                             for name, check in report['board_checks'].items()},
            'mismatches': summary['mismatches'], 'not_checked': reasons,
            'exit_code': summary['exit_code'], 'report': str(args.output)}, indent=2))
    else:
        print(json.dumps(report, indent=2))
    return report['summary']['exit_code']


if __name__ == '__main__':
    raise SystemExit(main())

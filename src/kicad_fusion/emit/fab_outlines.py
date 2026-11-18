"""Fab-body outlines: the model families' 2D bodies onto Fab layers.

The 2K-Cartridge trial's measured one-shot (``review/body_outlines.py`` in
the trial trail), generalized: a converted board whose footprints carry no
Fab body graphics (the recorded missing input "2D component bodies,
body_graphics 0") gets its outlines from the per-family STEP models the
3D chain already trusts — the SAME measured facts, made maintainable.

Inputs: a KiCad board, a ``step-models.json`` family record (per family:
``path`` to the family STEP in the measured def frame, ``anchor_ref``,
``anchor_side``, ``instances``), and the models directory. Per family:

  * body solids (dz > 0.5 mm, min plan dim > 1.0 mm — the extractor's body
    rule) become their plan SHADOW: meshed triangles projected to x/y and
    unioned — exact for any body curvature, where plane-sectioning refuses
    on Fusion's faceted B-reps (measured: the M8's tessellated section);
  * the silhouette is converted to footprint-local coordinates through the
    measured def-frame laws (``probe_compose.py`` +
    ``extract_step_models.py`` docstring): with x identity both sides, the
    local y is the file's y on the bottom side and its negation on top —
    every model instance on this class of board sits at rotation 0, so
    board = at + local through the 2D pipeline's own transform;
  * the pins/lands referee runs BEFORE anything is written: the family's
    small solids (pins, SMD lands) must land on the anchor's copper pads
    within 0.05 mm and at least half the pads must be covered — a family
    that misses is refused, never approximate-installed;
  * the silhouette is appended as `fp_poly` rings on Fab of each
    instance's own side (F.Fab top, B.Fab bottom).

One-shot by law: a footprint that already carries Fab graphics is refused,
never updated twice (the record names every written ring).  The copper is
never touched here; proving that is the caller's multiset diff, and the
engine's DRC stays the judge.

Exit codes: 0 written; 5 = no family passed the referee (nothing written);
2 tooling failure.
"""
import argparse
import hashlib
import json
import math
import os
import sys
import time
import uuid
from pathlib import Path

from ..ir import sexpr
from ..ir.sexpr import child as _child, children as _children

REF_TOL = 0.05       # pad-coverage referee tolerance, mm
FILM_MAX_DZ = 0.1    # metal-film thickness; a film off every pad is a
                     # foreign swept-in plate (fiducials), not a frame error
RING_FLOOR = 1.0     # shadow islands under 1 mm^2 are pin shrouds, not body
BODY_MIN_DZ = 0.5    # the extractor's body rule
BODY_MIN_PLAN = 1.0
SIMPLIFY = 0.02      # silhouette simplification, mm
SHADOW_DEFLECTION = 0.05   # mesh deflection for the plan shadow, mm

LAWS = {
    'top': lambda p: (p[0], -p[1]),
    'bottom': lambda p: (p[0], p[1]),
}


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _ocp():
    """The OCP/OCCT bindings, from KFR_OCP_BINDINGS — an optional binding
    (the sibling tooling's bindings directory today; no install is
    guessed).  The pure half of this module works without it; only the
    STEP/shadow half needs it."""
    bindings = os.environ.get('KFR_OCP_BINDINGS')
    if bindings and bindings not in sys.path:
        sys.path.insert(0, bindings)
    try:
        import OCP  # noqa: F401
        return OCP
    except ImportError as error:
        raise ValueError(
            'KFR_OCP_BINDINGS is not set to a directory importable for OCP; '
            'the Fab-outline STEP half needs it (%s)' % error)


def shadow_polys(solid, deflection=SHADOW_DEFLECTION):
    """The solid's plan shadow as shapely polygons: mesh it, project every
    triangle to x/y, union.  The union of projected triangles IS the
    silhouette for any body — curved, faceted or prismatic — with no
    section or polygonization step to fail."""
    _ocp()
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS
    from OCP.BRep import BRep_Tool
    from shapely.geometry import Polygon
    if solid.get('meshed') is not solid:
        BRepMesh_IncrementalMesh(solid['shape'], deflection, False, 0.5, True)
        solid['meshed'] = solid
    polys = []
    ex = TopExp_Explorer(solid['shape'], TopAbs_FACE)
    while ex.More():
        face = TopoDS.Face_s(ex.Current())
        trsf = face.Location().Transformation()
        tri = BRep_Tool.Triangulation_s(face, face.Location())
        if tri is None or tri.NbTriangles() == 0:
            ex.Next()
            continue
        nodes = []
        for i in range(1, tri.NbNodes() + 1):
            p = tri.Node(i).Transformed(trsf)
            nodes.append((p.X(), p.Y()))
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(i).Get()
            try:
                polys.append(Polygon([nodes[a - 1], nodes[b - 1], nodes[c - 1]]))
            except ValueError:
                pass  # a degenerate mesh facet
        ex.Next()
    return polys


def silhouette(bodies):
    """Union the body shadows to plan polygons (envelope rings, rounded).

    Interior rings are dropped — the drawn outline is the envelope, so a
    shadow island inside another ring is absorbed.  Islands under
    RING_FLOOR mm^2 stay out: pin-shroud shadows are pin markers, not the
    body.  Returns rings as lists of (x, y) in the def frame."""
    from shapely.geometry import MultiPolygon, Polygon
    from shapely.ops import unary_union
    shape = unary_union([p for solid in bodies for p in shadow_polys(solid)])
    if shape.is_empty:
        raise ValueError('a family produced no body shadow geometry')
    shape = shape.simplify(SIMPLIFY, preserve_topology=True).buffer(0)
    if shape.is_empty:
        raise ValueError('empty silhouette after simplify')
    out = []
    geoms = shape.geoms if isinstance(shape, MultiPolygon) else [shape]
    for geom in geoms:
        if geom.area < RING_FLOOR:
            continue
        ring = [(round(p[0], 3), round(p[1], 3))
                for p in geom.exterior.coords[:-1]]
        if len(ring) >= 3 and Polygon(ring).area > 1e-4:
            out.append(ring)
    if not out:
        raise ValueError('every silhouette island under the %0.2f mm^2 floor'
                         % RING_FLOOR)
    return out


def small_solids(step_path):
    """(bodies, small): the extractor's body-rule solids; the 'small' rows
    (pins, SMD lands: max plan dim <= 8 mm, min <= 3.5 mm) back the referee."""
    _ocp()
    from OCP.STEPControl import STEPControl_Reader
    reader = STEPControl_Reader()
    assert int(reader.ReadFile(str(step_path))) == 1, 'read failed: %s' % step_path
    assert reader.TransferRoots(), 'no roots transferred'
    return classify_solids(reader.OneShape())


def classify_solids(shape):
    """Apply the measured body/pin size rule to an already placed STEP shape."""
    _ocp()
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.GProp import GProp_GProps
    from OCP.BRepGProp import BRepGProp
    bodies, small = [], []
    ex = TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        shape = ex.Current()
        bound = Bnd_Box()
        BRepBndLib.Add_s(shape, bound, False)
        x0, y0, z0, x1, y1, z1 = bound.Get()
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(shape, props)
        if props.Mass() < 1e-4:
            ex.Next()
            continue
        dx, dy, dz = x1 - x0, y1 - y0, z1 - z0
        row = {'shape': shape, 'bounds': (x0, y0, z0, x1, y1, z1)}
        if dz > BODY_MIN_DZ and min(dx, dy) > BODY_MIN_PLAN:
            bodies.append(row)
        elif max(dx, dy) <= 8.0 and min(dx, dy) <= 3.5:
            small.append(row)
        ex.Next()
    return bodies, small


def anchor_pads(fp):
    """The anchor's copper pads in BOARD coordinates (copper-bearing pads
    only: an np_thru_hole mounting hole has no metal to cover)."""
    fx, fy = fp['at']
    pads = []
    for pad in _children(fp['node'], 'pad'):
        lay = _child(pad, 'layers')
        layers = [str(x) for x in lay[1:]] if lay is not None else []
        if not any('.Cu' in l or l == '*.Cu' for l in layers):
            continue
        pat = _child(pad, 'at') or [None, 0, 0]
        size = _child(pad, 'size') or [None, 0.6, 0.6]
        pads.append({'x': fx + float(pat[1]), 'y': fy + float(pat[2]),
                     'w': float(size[1]), 'h': float(size[2])})
    return pads


def referee(anchor, small, law):
    """Frame referee under the candidate law (board = at + local):

    1. every small solid (pin/land) must land ON a copper pad — one solid
       off every pad is a frame error, refused;
    2. at least half the pads covered — a symmetric mirror of the pads
       alone cannot prove the frame (x-symmetric rows are no witness);
    3. thin-film solids (dz <= FILM_MAX_DZ) landing off every pad are
       reported as foreign swept-in plates, tolerated with a count.
    """
    ax, ay = anchor['at']
    centers = []
    for row in small:
        x0, y0, z0, x1, y1, z1 = row['bounds']
        lx, ly = law(((x0 + x1) / 2, (y0 + y1) / 2))
        centers.append((ax + lx, ay + ly))
    pads = anchor['pads']
    if not pads:
        return False, 'the anchor exposes no copper pads'
    if not small:
        return False, 'no pin/land solids in the family file'
    off = [c for c in centers
           if not any(math.hypot(c[0] - p['x'], c[1] - p['y']) <= REF_TOL
                      for p in pads)]
    off_pins = [row for row, c in zip(small, centers)
                if c in off and (row['bounds'][5] - row['bounds'][2]) > FILM_MAX_DZ]
    if off_pins:
        return False, '%d pin solid(s) land off every pad, e.g. %s' % \
            (len(off_pins), (round(off[0][0], 2), round(off[0][1], 2)))
    covered = [p for p in pads
               if any(math.hypot(c[0] - p['x'], c[1] - p['y']) <= REF_TOL
                      for c in centers)]
    if len(covered) * 2 < len(pads):
        return False, 'only %d of %d pads covered — wrong frame or wrong family' % \
            (len(covered), len(pads))
    return True, '%d/%d pads covered (%d pin/land solids, %d foreign film(s))' % \
        (len(covered), len(pads), len(centers), len(off))


def fp_poly_text(rings, layer, indent='\t\t'):
    out = []
    for ring in rings:
        xy = ') (xy '.join('%s %s' % (x, y) for x, y in ring)
        out.append('%s(fp_poly (pts (xy %s)) (layer "%s") (uuid "%s") '
                   '(stroke (width 0.05) (type solid)) (fill solid))'
                   % (indent, xy, layer, uuid.uuid4()))
    return out


def footprint_spans(text):
    """(start, end) of every top-level footprint block's text, in order."""
    spans = []
    pos = 0
    while True:
        idx = text.find('(footprint ', pos)
        if idx < 0:
            break
        depth, i = 0, idx
        while True:
            ch = text[i]
            if ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
                if depth == 0:
                    break
            elif ch == '"':
                i += 1
                while text[i] != '"':
                    i += 2 if text[i] == '\\' else 1
            i += 1
        spans.append((idx, i + 1))
        pos = i
    return spans


def board_footprints(tree):
    """ref, name, at, side, theta per footprint (document order)."""
    out = []
    for fp in _children(tree, 'footprint'):
        ref = next((str(p[2]) for p in _children(fp, 'property')
                    if len(p) > 2 and p[1] == 'Reference'), '?')
        at = _child(fp, 'at')
        fx, fy = float(at[1]), float(at[2])
        theta = float(at[3]) if len(at) > 3 else 0.0
        side = 'bottom' if any(len(lay) > 1 and str(lay[1]).startswith('B.')
                               for lay in _children(fp, 'layer')) else 'top'
        out.append({'ref': ref, 'name': str(fp[1]) if len(fp) > 1 else '',
                    'at': (fx, fy), 'theta': theta, 'side': side, 'node': fp})
    return out


GRAPHICS = ('fp_poly', 'fp_line', 'fp_circle', 'fp_rect')


def fab_graphics(fp_node):
    """The footprint's drawn body graphics on a Fab layer — never the
    fp_text reference/value that every footprint carries there."""
    out = []
    for node in fp_node:
        if isinstance(node, list) and node[0] in GRAPHICS:
            lay = _child(node, 'layer')
            token = str(lay[1]).strip('"') if lay is not None and len(lay) > 1 else ''
            if token.endswith('.Fab'):
                out.append(node)
    return out


def outline_board(board_path, models_json, models_dir=None, *, verbose=print):
    """Compute every family's silhouette, referee it, and (with the text
    result in hand) the caller writes the seeded board.  Returns the record
    and either an exit code (refusals) or the new text + its edits.  The
    one-shot law is checked BEFORE any model work: a footprint that already
    carries Fab graphics refuses the whole run."""
    board_path = Path(board_path)
    models_json = Path(models_json)
    families_record = json.loads(models_json.read_text(encoding='utf-8'))
    tree = sexpr.parse(board_path.read_text(encoding='utf-8'))
    fps = board_footprints(tree)
    refs = {f['ref']: f for f in fps}
    text = board_path.read_text(encoding='utf-8')
    spans = footprint_spans(text)
    assert len(spans) == len(fps)
    writes = set().union(*[set(s['instances'])
                           for s in families_record.values()]) \
        if families_record else set()
    for fp in fps:
        if fp['ref'] in writes and fab_graphics(fp['node']):
            raise ValueError('footprint %s already carries Fab graphics' % fp['ref'])
    record = {'schema_version': 1, 'source': board_path.name,
              'board_sha256_before': _digest(board_path), 'families': {}}
    families, refused = {}, []
    for spec in families_record.values():
        fname = spec['path'].split('/')[-1]
        if models_dir is not None:
            step = models_dir / fname
        else:
            # a family record's paths are project-relative: try the working
            # root, then the board's folder, then the record's folder
            step = next((base / spec['path'] for base in
                         (Path('.'), board_path.parent, models_json.parent)
                         if (base / spec['path']).is_file()),
                        models_json.parent / spec['path'])
        anchor = refs.get(spec['anchor_ref'])
        if anchor is None:
            refused.append((fname, 'anchor %s not on the board'
                            % spec['anchor_ref']))
            continue
        anchor['pads'] = anchor_pads(anchor)
        bodies, small = small_solids(step)
        law = LAWS[spec['anchor_side']]
        ok, detail = referee(anchor, small, law)
        verbose('referee %s: %s' % (fname, detail))
        if not ok:
            refused.append((fname, detail))
            record['families'][fname] = {'refused': detail}
            continue
        local_rings = [[law(pt) for pt in ring] for ring in silhouette(bodies)]
        families[spec['anchor_ref']] = {
            'instances': spec['instances'], 'side': spec['anchor_side'],
            'rings': local_rings, 'referee': detail}
        record['families'][fname] = {'anchor': spec['anchor_ref'],
                                     'instances': spec['instances'],
                                     'rings': local_rings, 'referee': detail}
    if not families:
        record['refused'] = refused
        return record, 5
    edits = []
    for fp, (a, b) in zip(fps, spans):
        fam = next((f for f in families.values() if fp['ref'] in f['instances']), None)
        if fam is None:
            continue
        assert abs(fp['theta']) < 1e-9, 'an instance carries rotation: %s' % fp['ref']
        layer = 'B.Fab' if fp['side'] == 'bottom' else 'F.Fab'
        block = text[a:b]
        polys = '\n' + '\n'.join(fp_poly_text(fam['rings'], layer)) + '\n\t'
        edits.append((a, b, block[:-1].rstrip() + polys + ')', fp['ref'], layer))
    for a, b, new_block, ref, layer in sorted(edits, reverse=True, key=lambda e: e[0]):
        text = text[:a] + new_block + text[b:]
        verbose('wrote %s: %d fp_poly (%s)' % (ref, new_block.count('fp_poly'), layer))
    record['written'] = {ref: {'rings': fam['rings'],
                               'instances': fam['instances'],
                               'referee': fam['referee']}
                         for ref, fam in families.items()}
    return record, (text, edits)


def write_board(board_path, text):
    tmp = Path(board_path).with_suffix('.kicad_pcb.tmp')
    tmp.write_text(text, encoding='utf-8', newline='\n')
    tmp.replace(Path(board_path))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--board', type=Path, required=True)
    ap.add_argument('--models', type=Path, required=True,
                    help='step-models.json family record')
    ap.add_argument('--models-dir', type=Path)
    ap.add_argument('--output', type=Path, help='report path')
    ap.add_argument('--apply', action='store_true',
                    help='write the board (default: referee-only report)')
    args = ap.parse_args(argv)
    start = time.time()
    try:
        record, result = outline_board(args.board, args.models, args.models_dir)
    except (OSError, ValueError, AssertionError) as error:
        print(json.dumps({'error': str(error)}))
        return 2
    if not args.apply:
        print(json.dumps({'plan_only': True, 'families': record['families']}))
        return 0 if isinstance(result, tuple) else result
    if isinstance(result, int):
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(record, indent=1, sort_keys=True) + '\n',
                                   encoding='utf-8')
        return result
    text, edits = result
    write_board(args.board, text)
    record['board_sha256_after'] = _digest(args.board)
    record['seconds'] = round(time.time() - start, 1)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(record, indent=1, sort_keys=True) + '\n',
                               encoding='utf-8')
    print('Wrote %d instance(s) across %d family(ies); record: %s'
          % (len(edits), len(record['families']), args.output or '(stdout)'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

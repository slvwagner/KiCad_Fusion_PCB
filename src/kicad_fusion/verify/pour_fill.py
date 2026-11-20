"""Compare KiCad's pour fill with the fill a Fusion file stores, copper against copper.

Two engines fill the same pours; this measures how far apart the results are.
It reads and computes only: the two boards are never written.

**Where each fill comes from.**  KiCad saves a zone's fill as ``filled_polygon``
rings, one per island, holes cut in by zero-width slits; they are read from the
board text and the slits are resolved, with the ring's own signed area as the
check that nothing was lost.  A Fusion board document stores the computed fill
too: each ``<polygonpour>`` carries, beside its drawn ``<polygonoutlineobjects>``,
a ``<polygonfilldetails>`` element holding one ``<polygonshape>`` per island
(``<polygonoutlinesegments>`` is its closed boundary, ``<polygonholelist>`` its
holes).  That is read from files Fusion saved, not established in the
application: every stored shape in the archives measured so far is a valid
polygon of straight vertices whose boundary is the copper edge itself.  A file
this repository exported and Fusion has not yet opened carries no such element.
Then nothing was filled, the verdict is ``not_verified`` and the exit code is 6
-- never an agreement on nothing.

**What is compared.**  Per copper layer and net: the area of each fill, the area
of their symmetric difference, and the distance between their edges (the largest,
and the median and 95th percentile, which tell a systematic offset from one
outlier).  Per pour: the settings the Fusion file holds, read back into KiCad's
terms and set against the KiCad zone.  Per labelled feature of a test board (an
optional ``features`` file written with the board): generic probes -- copper
inside a region, distance to a shape, copper along a section line, a pad's
thermal relief, the gap between two nets -- evaluated on both fills and printed
side by side.

**Frames.**  Fusion's board is y-up and KiCad's y-down, and an export moves the
origin.  A Fusion point ``(x, y)`` is KiCad's ``(x + dx, dy - y)``; ``dx, dy`` is
the export report's ``frame_mm`` (``--export-report``) or is stated
(``--frame-mm``), and is ``0 0`` for a board that came through the importer.  It
is never fitted: a fitted frame would hide exactly the offset being measured.
The drawn pour outlines are compared in that frame first, so a wrong frame shows
as moved outlines, not as a bad fill.

Exit codes: 0 every compared fill and feature is within the stated tolerances;
5 something is beyond them, or a pour or a setting differs; 6 the fill could not
be compared (the Fusion file stores none); 2 bad input.

    python -m kicad_fusion.verify.pour_fill <filled.kicad_pcb> <fusion .f3z|.fbrd|.brd>
        [--export-report report.json | --frame-mm DX DY] [--features features.json]
        [--exported <the file that was given to Fusion>]
        [--tol-edge-mm 0.05] [--tol-area-pct 2] [--tol-feature-mm 0.05]
        [--json out.json] [--markdown out.md]
"""

import argparse
import hashlib
import io
import json
import math
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy
import shapely
from shapely.geometry import GeometryCollection, LineString, Point, Polygon, box
from shapely.ops import polygonize, unary_union

from ..ir import sexpr
from ..ir.fusion import FusionArchive, FusionError

EXIT_OK, EXIT_FINDINGS, EXIT_NOT_VERIFIED, EXIT_TOOLING = 0, 5, 6, 2

# Stated, not tuned: an arc approximated by either engine stays well inside
# 0.05 mm, and a fill that differs by more than that at an edge differs in a way
# a clearance check would see.
TOLERANCES = {'edge_mm': 0.05, 'area_pct': 2.0, 'feature_mm': 0.05, 'fraction': 0.05}
SAMPLE_MM = 0.05          # spacing of the points an edge distance is measured from
MIN_COPPER_MM2 = 0.01     # less copper than this in a probed region is "absent"
OUTLINE_MM = 1e-3         # two drawn outlines within this are the same outline

EMPTY = GeometryCollection()


class PourFillError(ValueError):
    """Bad input: a file that cannot be read as what it was given as."""


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# --- geometry -----------------------------------------------------------------

def _signed_area(ring):
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1])) / 2


def _winding(point, ring):
    """Winding number of ``ring`` around ``point`` (not on the ring)."""
    px, py = point
    turns = 0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        side = (x2 - x1) * (py - y1) - (px - x1) * (y2 - y1)
        if y1 <= py < y2 and side > 0:
            turns += 1
        elif y2 <= py < y1 and side < 0:
            turns -= 1
    return turns


def polygon_from_ring(ring):
    """One saved fill ring as a valid polygon, its slits resolved into holes.

    KiCad writes an island with holes as a single ring that walks out to each
    hole and back along the same line.  The ring's signed area already is the
    copper area (the slits cancel), so it is the check on every repair: a repair
    that changes the area is refused, not used.
    """
    ring = [(float(x), float(y)) for x, y in ring]
    if len(ring) > 1 and ring[0] == ring[-1]:
        ring = ring[:-1]
    if len(ring) < 3:
        raise PourFillError('a fill ring has fewer than three points')
    want = abs(_signed_area(ring))
    slack = max(1e-6, 1e-7 * want)
    plain = Polygon(ring)
    if plain.is_valid and abs(plain.area - want) <= slack:
        return plain
    repaired = plain.buffer(0)
    if abs(repaired.area - want) <= slack:
        return repaired
    faces = [face for face in polygonize(unary_union(LineString(ring + ring[:1])))
             if _winding(face.representative_point().coords[0], ring)]
    repaired = unary_union(faces) if faces else EMPTY
    if abs(repaired.area - want) <= slack:
        return repaired
    raise PourFillError('a fill ring of %d points could not be resolved into a polygon of '
                        'its own area (%.6f mm2)' % (len(ring), want))


def _polygon(shell, holes):
    polygon = Polygon(shell, holes)
    if polygon.is_valid:
        return polygon
    want = abs(_signed_area(list(shell))) - sum(abs(_signed_area(list(h))) for h in holes)
    repaired = polygon.buffer(0)
    if abs(repaired.area - want) > max(1e-6, 1e-7 * abs(want)):
        raise PourFillError('a stored fill shape is not a valid polygon and could not be repaired')
    return repaired


def _parts(geometry):
    """The polygons of a geometry, largest first."""
    if geometry is None or geometry.is_empty:
        return []
    found = [g for g in getattr(geometry, 'geoms', [geometry]) if g.geom_type == 'Polygon' and g.area > 0]
    return sorted(found, key=lambda g: -g.area)


def _boundary_segments(geometry):
    """Every edge of the geometry's boundary as an array of two-point lines."""
    lines = []
    for polygon in _parts(geometry):
        for ring in (polygon.exterior, *polygon.interiors):
            coords = numpy.asarray(ring.coords)
            lines.append(numpy.stack([coords[:-1], coords[1:]], axis=1))
    if not lines:
        return None
    return shapely.linestrings(numpy.concatenate(lines))


def _boundary_points(geometry, step):
    boundary = shapely.segmentize(geometry.boundary, step)
    return shapely.get_coordinates(boundary)


def _directed(points, segments):
    """Distance from each point to the nearest of ``segments``."""
    tree = shapely.STRtree(segments)
    _, distance = tree.query_nearest(shapely.points(points), return_distance=True, all_matches=False)
    return distance


def edge_distance(a, b, step=SAMPLE_MM, tolerance=None):
    """How far apart the edges of two fills are, in both directions.

    Points every ``step`` along each boundary, each measured to the other
    boundary.  ``max`` is the Hausdorff distance between the edges, to within
    the sampling; ``p50`` and ``p95`` say whether it is everywhere or in one
    place, and ``beyond_pct`` is the share of the edge farther away than
    ``tolerance``.
    """
    if a.is_empty or b.is_empty:
        return None
    edges_a, edges_b = _boundary_segments(a), _boundary_segments(b)
    if edges_a is None or edges_b is None:
        return None
    points_a, points_b = _boundary_points(a, step), _boundary_points(b, step)
    from_a, from_b = _directed(points_a, edges_b), _directed(points_b, edges_a)
    both = numpy.concatenate([from_a, from_b])
    where = points_a[int(from_a.argmax())] if from_a.max() >= from_b.max() else points_b[int(from_b.argmax())]
    return {'max': round(float(both.max()), 4), 'p95': round(float(numpy.percentile(both, 95)), 4),
            'p50': round(float(numpy.percentile(both, 50)), 4),
            'beyond_pct': None if tolerance is None else round(100 * float((both > tolerance).mean()), 3),
            'kicad_to_fusion_max': round(float(from_a.max()), 4),
            'fusion_to_kicad_max': round(float(from_b.max()), 4),
            'max_at': [round(float(where[0]), 4), round(float(where[1]), 4)],
            'points': int(len(both))}


# --- the KiCad side -------------------------------------------------------------

def _zone_net(zone):
    name = sexpr.value(zone, 'net_name')
    if name is not None:
        return str(name)
    net = sexpr.child(zone, 'net')
    atoms = sexpr.atoms(net) if net is not None else []
    return str(atoms[-1]) if atoms else ''


def _zone_layers(zone, copper):
    names = []
    for tag in ('layer', 'layers'):
        node = sexpr.child(zone, tag)
        if node is not None:
            names.extend(str(atom) for atom in sexpr.atoms(node))
    found = []
    for name in names:
        found.extend(copper if name == '*.Cu' else ('F.Cu', 'B.Cu') if name == 'F&B.Cu' else (name,))
    return list(dict.fromkeys(found))


def _number(node, tag, default=None):
    found = sexpr.value(node, tag) if node is not None else None
    return float(found) if found is not None else default


def kicad_board(path):
    """A filled KiCad board: its copper stack, pours and saved fills.

    ``fills`` maps ``(layer, net)`` to the union of every saved island of every
    zone of that net on that layer; ``islands`` counts the saved rings.  Rule
    areas are not pours and are left out.
    """
    path = Path(path)
    try:
        tree = sexpr.parse(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise PourFillError('%s is not a readable KiCad board: %s' % (path, error)) from None
    if not isinstance(tree, list) or not tree or str(tree[0]) != 'kicad_pcb':
        raise PourFillError('%s is not a KiCad board' % path)
    table = sexpr.child(tree, 'layers')
    copper = [str(row[1]) for row in (table[1:] if table is not None else [])
              if isinstance(row, list) and str(row[1]).endswith('.Cu')]
    if not copper:
        raise PourFillError('%s has no copper layer table' % path)
    zones, shapes, islands = [], {}, {}
    for zone in sexpr.children(tree, 'zone'):
        if sexpr.child(zone, 'keepout') is not None:
            continue
        net, fill, connect = _zone_net(zone), sexpr.child(zone, 'fill'), sexpr.child(zone, 'connect_pads')
        rings = []
        for polygon in sexpr.children(zone, 'polygon'):
            pts = sexpr.child(polygon, 'pts')
            rings.append([(float(xy[1]), float(xy[2])) for xy in sexpr.children(pts, 'xy')])
        mode = [str(atom) for atom in sexpr.atoms(connect)] if connect is not None else []
        zones.append({
            'net': net, 'layers': _zone_layers(zone, copper), 'outlines': rings,
            'uuid': str(sexpr.value(zone, 'uuid', '') or ''),
            'priority': int(_number(zone, 'priority', 0)),
            'clearance': _number(connect, 'clearance', 0.0),
            'min_thickness': _number(zone, 'min_thickness'),
            'thermal_gap': _number(fill, 'thermal_gap'),
            'thermal_bridge_width': _number(fill, 'thermal_bridge_width'),
            'island_removal_mode': int(_number(fill, 'island_removal_mode', 0)),
            'pad_connection': mode[0] if mode else 'thermal_reliefs',
            'filled_polygons': len(sexpr.children(zone, 'filled_polygon'))})
        for filled in sexpr.children(zone, 'filled_polygon'):
            layer = str(sexpr.value(filled, 'layer'))
            pts = sexpr.child(filled, 'pts')
            if pts is None or any(isinstance(p, list) and str(p[0]) != 'xy' for p in pts[1:]):
                raise PourFillError('%s: a saved fill is not a plain ring of points' % path)
            ring = [(float(xy[1]), float(xy[2])) for xy in sexpr.children(pts, 'xy')]
            shapes.setdefault((layer, net), []).append(polygon_from_ring(ring))
            islands[(layer, net)] = islands.get((layer, net), 0) + 1
    project = path.with_suffix('.kicad_pro')
    rules = {}
    if project.is_file():
        try:
            data = json.loads(project.read_text(encoding='utf-8'))
            board_rules = data.get('board', {}).get('design_settings', {}).get('rules', {})
            rules['edge_clearance'] = board_rules.get('min_copper_edge_clearance')
            classes = data.get('net_settings', {}).get('classes', [])
            default = next((c for c in classes if c.get('name') == 'Default'), None)
            rules['net_class_clearance'] = default.get('clearance') if default else None
        except (OSError, ValueError, AttributeError):
            rules = {}
    return {'path': str(path), 'sha256': _sha(path), 'copper': copper, 'zones': zones, 'rules': rules,
            'fills': {key: unary_union(found) for key, found in shapes.items()}, 'islands': islands}


# --- the Fusion side --------------------------------------------------------------

def fusion_document(path):
    """The board XML of a Fusion file: ``(root, container kind)``.

    Accepts the archive (``.f3z``), the board container alone (``.fbrd``) and the
    bare XML (``.brd``).  Each lookup insists on exactly one board document.
    """
    path = Path(path)
    if not path.is_file():
        raise PourFillError('no Fusion file at %s' % path)
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as outer:
                names = outer.namelist()
            if any(name.endswith('.fbrd') for name in names):
                with FusionArchive(path) as archive:
                    raw, kind = archive.board_bytes(), 'f3z'
            else:
                inner = [n for n in names if n.endswith('.brd') and 'BlobParts' in n]
                if len(inner) != 1:
                    raise PourFillError('expected exactly one board document in %s, found %d'
                                        % (path.name, len(inner)))
                with zipfile.ZipFile(path) as outer:
                    raw, kind = outer.read(inner[0]), 'fbrd'
        else:
            raw, kind = path.read_bytes(), 'brd'
        root = ET.parse(io.BytesIO(raw)).getroot()
    except (FusionError, ET.ParseError, zipfile.BadZipFile, OSError) as error:
        raise PourFillError('%s is not a readable Fusion board: %s' % (path, error)) from None
    if root.tag != 'eagle' or root.find('drawing/board') is None:
        raise PourFillError('%s holds no board document' % path)
    return root, kind


def _vertices(node):
    return [(float(v.get('x')), float(v.get('y'))) for v in node.findall('vertex')] if node is not None else []


def _length(text):
    """A design-rule length in millimetres (``10mil``, ``0.5mm``)."""
    if text is None:
        return None
    text = text.strip()
    try:
        if text.endswith('mil'):
            return round(float(text[:-3]) * 0.0254, 6)
        return round(float(text.removesuffix('mm')), 6)
    except ValueError:
        return None


def fusion_pours(root):
    """Every pour of a Fusion board, in the file's own frame and layer numbers.

    ``shapes`` is ``None`` when the pour has no ``<polygonfilldetails>`` element --
    no fill was computed and saved -- and otherwise the stored islands as
    ``(boundary, holes)``.
    """
    pours = []
    for signal in root.iter('signal'):
        for pour in signal.findall('polygonpour'):
            outline = pour.find('polygonoutlineobjects')        # the direct child: the drawn ring
            details = pour.find('polygonfilldetails')
            shapes = None
            if details is not None:
                shapes = []
                for shape in details.findall('polygonshape'):
                    boundary = _vertices(shape.find('polygonoutlinesegments')) \
                        or _vertices(shape.find('polygonoutlineobjects'))
                    if len(boundary) < 3:
                        raise PourFillError('a stored fill shape has no closed boundary')
                    holes = [_vertices(hole) for hole in shape.findall('polygonholelist/polygonholesegments')]
                    shapes.append((boundary, [hole for hole in holes if len(hole) >= 3]))
            pours.append({'net': signal.get('name') or '', 'layer': pour.get('layer'),
                          'attributes': dict(pour.attrib), 'outline': _vertices(outline), 'shapes': shapes})
    return pours


def fusion_rules(root):
    return {param.get('name'): param.get('value')
            for param in root.findall('drawing/board/designrules/param')}


def fusion_copper(root):
    """The Fusion layer numbers that are copper, top to bottom, from the stack."""
    stack = root.findall('drawing/board/designrules/layerstackup/layerdef')
    return [node.get('layer') for node in stack if node.get('type') in ('Signal', 'Plane')]


def layer_names(root, copper):
    """Fusion layer number -> KiCad layer name, stack position by stack position.

    A document without a stack table is taken as two layers, and only against a
    two-layer KiCad board: top is 1, bottom is 16 in the plain numbering and 304
    in the extended one.
    """
    native = fusion_copper(root)
    if not native and len(copper) == 2:
        return {'1': copper[0], '16': copper[1], '304': copper[1]}
    if len(native) != len(copper):
        raise PourFillError('the copper stacks differ: KiCad has %d layers (%s), the Fusion file %d (%s)'
                            % (len(copper), ', '.join(copper), len(native), ', '.join(native) or 'none stated'))
    return dict(zip(native, copper))


def fusion_fills(pours, names, frame):
    """Stored fills per ``(KiCad layer, net)`` in the KiCad frame, and what was stored."""
    dx, dy = frame
    move = lambda ring: [(x + dx, dy - y) for x, y in ring]
    shapes, stored, islands = {}, {}, {}
    for pour in pours:
        if pour['layer'] not in names:
            raise PourFillError('a pour is on Fusion layer %s, which is not in the copper stack' % pour['layer'])
        key = (names[pour['layer']], pour['net'])
        stored.setdefault(key, []).append(pour['shapes'] is not None)
        for boundary, holes in pour['shapes'] or ():
            shapes.setdefault(key, []).append(_polygon(move(boundary), [move(h) for h in holes]))
            islands[key] = islands.get(key, 0) + 1
    return {key: unary_union(found) for key, found in shapes.items()}, stored, islands


# --- settings ---------------------------------------------------------------------

def _same(a, b, tolerance=1e-6):
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= tolerance


def settings_rows(zone, pour, rules, kicad_rules):
    """One pour's settings as the Fusion file holds them, against the KiCad zone.

    The Fusion values are read back into KiCad's terms the way the importer
    rebuilds a pour (``emit/pours.py``): width is the minimum thickness, isolate
    the clearance, ``6 - rank`` the priority, ``orphans`` the island decision,
    and the thermal gap and edge clearance are design rules of the document.
    """
    attributes = pour['attributes']
    rank = attributes.get('rank')
    rows = [
        ('minimum width', zone['min_thickness'], _length(attributes.get('width')), 'polygonpour width'),
        ('clearance', zone['clearance'], _length(attributes.get('isolate', '0')), 'polygonpour isolate'),
        ('thermal spoke width', zone['thermal_bridge_width'], _length(attributes.get('thermalwidth')),
         'polygonpour thermalwidth'),
        ('priority', zone['priority'], 6 - int(rank) if rank is not None else 0, 'polygonpour rank'),
        ('islands kept', zone['island_removal_mode'] == 1, attributes.get('orphans', 'no') == 'yes',
         'polygonpour orphans'),
        ('thermal gap', zone['thermal_gap'], _length(rules.get('slThermalIsolate')), 'rule slThermalIsolate'),
        ('edge clearance', kicad_rules.get('edge_clearance'), _length(rules.get('mdCopperDimension')),
         'rule mdCopperDimension'),
    ]
    out = []
    for name, kicad, fusion, source in rows:
        if kicad is None or fusion is None:
            verdict = 'unknown'
        elif isinstance(kicad, bool):
            verdict = 'same' if kicad == fusion else 'differs'
        else:
            verdict = 'same' if _same(kicad, fusion) else 'differs'
        out.append({'setting': name, 'kicad': kicad, 'fusion': fusion, 'fusion_source': source,
                    'verdict': verdict})
    for extra in ('thermals', 'pour', 'hatchspacing', 'spacing'):
        if extra in attributes:
            out.append({'setting': 'Fusion only: ' + extra, 'kicad': None, 'fusion': attributes[extra],
                        'fusion_source': 'polygonpour ' + extra, 'verdict': 'no_kicad_counterpart'})
    return out


def _ring_distance(a, b):
    """Largest distance between two drawn outlines, 0 when they are the same ring."""
    if len(a) < 3 or len(b) < 3:
        return math.inf
    return float(Polygon(a).exterior.hausdorff_distance(Polygon(b).exterior))


def match_pours(kicad, pours, names, frame):
    """Pair each KiCad pour with the Fusion pour of the same layer, net and outline."""
    dx, dy = frame
    remaining = list(range(len(pours)))
    pairs, missing = [], []
    for zone in kicad['zones']:
        for layer in zone['layers']:
            best = None
            for index in remaining:
                pour = pours[index]
                if names.get(pour['layer']) != layer or pour['net'] != zone['net'] or not zone['outlines']:
                    continue
                moved = [(x + dx, dy - y) for x, y in pour['outline']]
                distance = _ring_distance(zone['outlines'][0], moved)
                if best is None or distance < best[1]:
                    best = (index, distance)
            if best is None:
                missing.append({'layer': layer, 'net': zone['net'], 'zone': zone['uuid']})
                continue
            remaining.remove(best[0])
            pairs.append((zone, layer, pours[best[0]], best[1]))
    extra = [{'layer': names.get(pours[i]['layer'], pours[i]['layer']), 'net': pours[i]['net']} for i in remaining]
    return pairs, missing, extra


# --- features -----------------------------------------------------------------------

def shape_geometry(spec):
    """A probe shape: rect [cx, cy, w, h], circle [cx, cy, d], box [x0, y0, x1, y1],
    segment [x1, y1, x2, y2, width], path {points, width, closed} or polygon [[x, y], ...]."""
    if 'rect' in spec:
        cx, cy, w, h = spec['rect']
        return box(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    if 'box' in spec:
        return box(*spec['box'])
    if 'circle' in spec:
        cx, cy, d = spec['circle']
        return Point(cx, cy).buffer(d / 2, quad_segs=64)
    if 'segment' in spec:
        x1, y1, x2, y2, width = spec['segment']
        line = LineString([(x1, y1), (x2, y2)])
        return line.buffer(width / 2, quad_segs=32) if width else line
    if 'path' in spec:
        points = [tuple(p) for p in spec['path']['points']]
        if spec['path'].get('closed'):
            points = points + points[:1]
        return LineString(points).buffer(spec['path']['width'] / 2, quad_segs=32)
    if 'polygon' in spec:
        return Polygon(spec['polygon'])
    raise PourFillError('unknown probe shape: %s' % sorted(spec))


def _fill(fills, layer, net):
    return fills.get((layer, net), EMPTY)


def _round(value, places=4):
    return None if value is None else round(float(value), places)


def measure(fills, spec):
    """Evaluate one probe on one engine's fills: ``{name: (value, unit)}``.

    Units decide how two engines' values are compared: ``mm`` and ``mm2`` within
    a tolerance, ``fraction`` within a fraction, ``count`` and ``bool`` exactly.
    """
    kind = spec['kind']
    copper = _fill(fills, spec['layer'], spec['net']) if 'net' in spec else None
    if kind == 'present':
        region = shape_geometry(spec['region'])
        area = copper.intersection(region).area
        return {'copper': (area > MIN_COPPER_MM2, 'bool'), 'area_mm2': (_round(area), 'mm2'),
                'covered': (_round(area / region.area, 3), 'fraction')}
    if kind == 'clearance':
        shape = shape_geometry(spec['shape'])
        inset = float(spec.get('inset_mm', 0))
        if copper.is_empty:
            return {'distance_mm': (None, 'mm')}
        if inset:
            return {'distance_mm': (_round(copper.distance(shape.buffer(-inset)) - inset), 'mm')}
        return {'distance_mm': (_round(copper.distance(shape)), 'mm')}
    if kind == 'section':
        line = LineString([tuple(spec['from']), tuple(spec['to'])])
        cut = copper.intersection(line)
        pieces = [g for g in getattr(cut, 'geoms', [cut]) if g.length > 1e-6]
        return {'copper_mm': (_round(sum(g.length for g in pieces)), 'mm'), 'pieces': (len(pieces), 'count')}
    if kind == 'relief':
        pad, gap = shape_geometry(spec['pad']), float(spec['gap_mm'])
        band = pad.buffer(0.75 * gap, quad_segs=32).difference(pad.buffer(0.25 * gap, quad_segs=32))
        inside = copper.intersection(band)
        covered = inside.area / band.area
        spokes = [g for g in _parts(inside) if g.area > 1e-4]
        widths = [g.area / (0.5 * gap) for g in spokes]
        edge = shapely.get_coordinates(shapely.segmentize(pad.exterior, SAMPLE_MM))
        if copper.is_empty:
            reach = None
        else:
            reach = float(shapely.distance(shapely.points(edge), copper).max())
        solid = covered > 0.9
        return {'connected': (bool(spokes), 'bool'),
                'spokes': (0 if solid else len(spokes), 'count'),
                'spoke_width_mm': (None if solid or not widths else _round(min(widths)), 'mm'),
                'covered': (_round(covered, 3), 'fraction'),
                'gap_mm': (_round(reach), 'mm')}
    if kind == 'net_gap':
        a, b = _fill(fills, spec['layer'], spec['nets'][0]), _fill(fills, spec['layer'], spec['nets'][1])
        if 'region' in spec:
            region = shape_geometry(spec['region'])
            a, b = a.intersection(region), b.intersection(region)
        if a.is_empty or b.is_empty:
            return {'distance_mm': (None, 'mm')}
        return {'distance_mm': (_round(a.distance(b)), 'mm')}
    if kind == 'connected':
        first, second = Point(spec['points'][0]), Point(spec['points'][1])
        joined = any(part.distance(first) <= 1e-6 and part.distance(second) <= 1e-6
                     for part in _parts(copper))
        return {'connected': (joined, 'bool')}
    raise PourFillError('unknown probe kind: %s' % kind)


def _keys(spec):
    if spec['kind'] == 'net_gap':
        return [(spec['layer'], net) for net in spec['nets']]
    return [(spec['layer'], spec['net'])]


def _verdict(kicad, fusion, unit, tolerances):
    if kicad is None or fusion is None:
        return 'same' if kicad is None and fusion is None else 'differs'
    if unit in ('bool', 'count'):
        return 'same' if kicad == fusion else 'differs'
    delta = abs(kicad - fusion)
    if unit == 'mm':
        return 'same' if delta <= tolerances['feature_mm'] else 'differs'
    if unit == 'mm2':
        return 'same' if delta <= max(2 * MIN_COPPER_MM2, tolerances['area_pct'] / 100 * max(kicad, fusion)) else 'differs'
    return 'same' if delta <= tolerances['fraction'] else 'differs'


def summarise(fills, features):
    """One engine's fill described feature by feature (no comparison).

    ``intended`` is the design intent the board description states for a value,
    where it states one; ``as_intended`` is that value met within 0.02 mm (0.02
    for a fraction, exactly for a count or a yes/no).
    """
    out = []
    for feature in features:
        rows = []
        for spec in feature['measures']:
            for name, (value, unit) in measure(fills, spec).items():
                row = {'measure': spec['name'], 'value_name': name, 'unit': unit, 'value': value}
                if name in spec.get('intended', {}):
                    want = spec['intended'][name]
                    row['intended'] = want
                    if value is None or want is None:
                        row['as_intended'] = value is None and want is None
                    elif unit in ('bool', 'count'):
                        row['as_intended'] = value == want
                    else:
                        row['as_intended'] = abs(value - want) <= 0.02
                rows.append(row)
        out.append({'id': feature['id'], 'title': feature['title'], 'values': rows})
    return out


def layer_summary(fills, islands):
    """Area and island count per layer and net of one engine's fill."""
    return [{'layer': layer, 'net': net, 'area_mm2': round(fills[(layer, net)].area, 4),
             'islands': len(_parts(fills[(layer, net)])), 'saved_rings': islands.get((layer, net), 0)}
            for layer, net in sorted(fills)]


# --- the comparison -------------------------------------------------------------------

def difference_pieces(a, b, limit=6):
    """The largest connected pieces of copper that only one engine has.

    ``thickness_mm`` is twice the area over the perimeter: about the width of a
    long sliver, and half the side of a compact piece.  It separates a
    hair-thin band along an edge from a piece of copper that is really missing.
    """
    out = []
    for side, geometry in (('kicad', a.difference(b)), ('fusion', b.difference(a))):
        for piece in _parts(geometry):
            if piece.area < 1e-4:
                continue
            x0, y0, x1, y1 = piece.bounds
            out.append({'only_in': side, 'area_mm2': round(piece.area, 4),
                        'thickness_mm': round(2 * piece.area / piece.length, 4),
                        'at': [round(piece.centroid.x, 3), round(piece.centroid.y, 3)],
                        'box': [round(v, 3) for v in (x0, y0, x1, y1)]})
    out.sort(key=lambda piece: -piece['area_mm2'])
    return out[:limit]


def compare_fills(kicad_fills, fusion_fills_, stored, tolerances, step=SAMPLE_MM):
    """Per layer and net: both areas, the symmetric difference, the edge distance."""
    rows = []
    for key in sorted(set(kicad_fills) | set(fusion_fills_) | set(stored)):
        layer, net = key
        a, b = kicad_fills.get(key, EMPTY), fusion_fills_.get(key, EMPTY)
        row = {'layer': layer, 'net': net, 'kicad_area_mm2': round(a.area, 4),
               'kicad_islands': len(_parts(a))}
        if key in stored and not any(stored[key]):
            row.update(fusion_area_mm2=None, status='not_verified',
                       reason='the Fusion file stores no computed fill for this pour')
            rows.append(row)
            continue
        larger = max(a.area, b.area)
        difference = a.symmetric_difference(b).area
        edges = edge_distance(a, b, step, tolerances['edge_mm'])
        row.update(
            fusion_area_mm2=round(b.area, 4), fusion_islands=len(_parts(b)),
            area_difference_mm2=round(b.area - a.area, 4),
            area_difference_pct=round(100 * (b.area - a.area) / larger, 3) if larger else 0.0,
            symmetric_difference_mm2=round(difference, 4),
            symmetric_difference_pct=round(100 * difference / larger, 3) if larger else 0.0,
            only_kicad_mm2=round(a.difference(b).area, 4), only_fusion_mm2=round(b.difference(a).area, 4),
            kicad_island_areas_mm2=[round(p.area, 4) for p in _parts(a)],
            fusion_island_areas_mm2=[round(p.area, 4) for p in _parts(b)],
            largest_differences=difference_pieces(a, b),
            edge_distance_mm=edges)
        reasons = []
        if key not in stored:
            reasons.append('KiCad fills this layer and net; the Fusion file has no pour there')
        elif not all(stored[key]):
            reasons.append('one pour of this layer and net stores no fill')
        if a.is_empty != b.is_empty:
            reasons.append('filled by one engine only')
        if larger and row['symmetric_difference_pct'] > tolerances['area_pct']:
            reasons.append('symmetric difference %.3f %% of the larger area, tolerance %.3f %%'
                           % (row['symmetric_difference_pct'], tolerances['area_pct']))
        if edges is not None and edges['max'] > tolerances['edge_mm']:
            reasons.append('largest edge distance %.4f mm, tolerance %.4f mm' % (edges['max'], tolerances['edge_mm']))
        row['status'] = 'differs' if reasons else 'within_tolerance'
        if reasons:
            row['reason'] = '; '.join(reasons)
        rows.append(row)
    return rows


def compare_features(kicad_fills, fusion_fills_, stored, features, tolerances):
    out = []
    for feature in features:
        rows, states = [], set()
        for spec in feature['measures']:
            unfilled = [key for key in _keys(spec) if key in stored and not any(stored[key])]
            left = measure(kicad_fills, spec)
            right = None if unfilled else measure(fusion_fills_, spec)
            for name, (value, unit) in left.items():
                if right is None:
                    row = {'measure': spec['name'], 'value_name': name, 'unit': unit, 'kicad': value,
                           'fusion': None, 'verdict': 'not_verified'}
                else:
                    other = right[name][0]
                    row = {'measure': spec['name'], 'value_name': name, 'unit': unit, 'kicad': value,
                           'fusion': other, 'verdict': _verdict(value, other, unit, tolerances)}
                    if unit in ('mm', 'mm2', 'fraction') and value is not None and other is not None:
                        row['delta'] = round(other - value, 4)
                states.add(row['verdict'])
                rows.append(row)
        verdict = 'differs' if 'differs' in states else 'not_verified' if 'not_verified' in states else 'same'
        out.append({'id': feature['id'], 'title': feature['title'], 'verdict': verdict, 'values': rows})
    return out


def compare(kicad_path, fusion_path, *, frame=(0.0, 0.0), features=None, exported=None, tolerances=None,
            step=SAMPLE_MM):
    """The whole comparison as a report dict; ``report['exit_code']`` is the verdict."""
    tolerances = dict(TOLERANCES, **(tolerances or {}))
    kicad = kicad_board(kicad_path)
    root, kind = fusion_document(fusion_path)
    pours = fusion_pours(root)
    names = layer_names(root, kicad['copper'])
    rules = fusion_rules(root)
    fills, stored, islands = fusion_fills(pours, names, frame)

    pairs, missing, extra = match_pours(kicad, pours, names, frame)
    pour_rows = []
    for zone, layer, pour, moved in pairs:
        rows = settings_rows(zone, pour, rules, kicad['rules'])
        pour_rows.append({'layer': layer, 'net': zone['net'], 'zone': zone['uuid'],
                          'outline_distance_mm': None if math.isinf(moved) else round(moved, 6),
                          'outline': 'same' if moved <= OUTLINE_MM else 'moved',
                          'fill_stored': pour['shapes'] is not None,
                          'stored_shapes': len(pour['shapes'] or ()),
                          'fusion_attributes': pour['attributes'], 'settings': rows})

    returned = None
    if exported is not None:
        before_root, _ = fusion_document(exported)
        before = fusion_pours(before_root)
        key = lambda p: (p['layer'], p['net'], tuple(p['outline']))
        after = {key(p): p for p in pours}
        changes = []
        for pour in before:
            now = after.pop(key(pour), None)
            if now is None:
                changes.append({'layer': pour['layer'], 'net': pour['net'], 'change': 'pour or its outline is gone'})
                continue
            for name in sorted(set(pour['attributes']) | set(now['attributes'])):
                old, new = pour['attributes'].get(name), now['attributes'].get(name)
                if old != new:
                    changes.append({'layer': pour['layer'], 'net': pour['net'], 'attribute': name,
                                    'exported': old, 'returned': new,
                                    'change': 'added by Fusion' if old is None else 'changed'})
        for pour in after.values():
            changes.append({'layer': pour['layer'], 'net': pour['net'], 'change': 'pour not in the exported file'})
        before_rules = fusion_rules(before_root)
        rule_changes = [{'rule': name, 'exported': before_rules.get(name), 'returned': rules.get(name)}
                        for name in sorted(set(before_rules) | set(rules))
                        if before_rules.get(name) != rules.get(name)]
        returned = {'exported': {'path': str(exported), 'sha256': _sha(exported)},
                    'pour_changes': changes, 'rule_changes': rule_changes}

    layer_rows = compare_fills(kicad['fills'], fills, stored, tolerances, step)
    feature_rows = compare_features(kicad['fills'], fills, stored, features['features'], tolerances) \
        if features else []

    findings = []
    for item in missing:
        findings.append('KiCad pour on %s / %s has no pour in the Fusion file' % (item['layer'], item['net']))
    for item in extra:
        findings.append('Fusion pour on %s / %s has no pour in the KiCad board' % (item['layer'], item['net']))
    for row in pour_rows:
        if row['outline'] != 'same':
            findings.append('pour outline on %s / %s is %.4f mm away from the KiCad outline in the stated frame'
                            % (row['layer'], row['net'], row['outline_distance_mm'] or math.inf))
        for setting in row['settings']:
            if setting['verdict'] == 'differs':
                findings.append('%s of the pour on %s / %s: KiCad %s, Fusion file %s'
                                % (setting['setting'], row['layer'], row['net'], setting['kicad'], setting['fusion']))
    if returned:
        for change in returned['pour_changes']:
            if change['change'] != 'added by Fusion':
                findings.append('returned pour on layer %s / %s: %s%s' % (
                    change['layer'], change['net'], change['change'],
                    ' (%s: %s -> %s)' % (change['attribute'], change['exported'], change['returned'])
                    if 'attribute' in change else ''))
        for change in returned['rule_changes']:
            findings.append('design rule %s changed: %s -> %s' % (change['rule'], change['exported'], change['returned']))
    for row in layer_rows:
        if row['status'] == 'differs':
            findings.append('fill on %s / %s: %s' % (row['layer'], row['net'], row['reason']))
    for feature in feature_rows:
        if feature['verdict'] == 'differs':
            names_ = sorted({'%s %s' % (v['measure'], v['value_name']) for v in feature['values']
                             if v['verdict'] == 'differs'})
            findings.append('feature %s: %s' % (feature['id'], '; '.join(names_)))

    unverified = [row for row in layer_rows if row['status'] == 'not_verified']
    compared = [row for row in layer_rows if row['status'] != 'not_verified']
    if not pours:
        unverified_reason = 'the Fusion file has no pour at all'
    elif not compared:
        unverified_reason = 'the Fusion file stores no computed fill (it was not filled and saved by Fusion)'
    elif unverified:
        unverified_reason = '%d of %d layer and net pairs store no computed fill' % (len(unverified), len(layer_rows))
    else:
        unverified_reason = None

    if findings:
        status, code = 'differs', EXIT_FINDINGS
    elif unverified_reason:
        status, code = 'not_verified', EXIT_NOT_VERIFIED
    else:
        status, code = 'within_tolerance', EXIT_OK
    return {
        'schema_version': 1,
        'inputs': {'kicad': {'path': kicad['path'], 'sha256': kicad['sha256']},
                   'fusion': {'path': str(fusion_path), 'sha256': _sha(fusion_path), 'container': kind},
                   'features': features.get('source') if features else None},
        'frame_mm': list(frame), 'tolerances': tolerances, 'sample_mm': step,
        'layer_map': names,
        'fusion_fill': {'pours': len(pours), 'pours_with_stored_fill': sum(p['shapes'] is not None for p in pours),
                        'stored_shapes': sum(len(p['shapes'] or ()) for p in pours),
                        'source': 'polygonfilldetails/polygonshape, read from the file'},
        'pours': pour_rows, 'pours_only_in_kicad': missing, 'pours_only_in_fusion': extra,
        'returned_against_exported': returned,
        'kicad_rules': kicad['rules'],
        'layers': layer_rows, 'features': feature_rows,
        'findings': findings, 'not_verified': unverified_reason,
        'status': status, 'exit_code': code,
    }


# --- output -----------------------------------------------------------------------------

def _cell(value):
    if value is None:
        return '-'
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, float):
        return ('%.4f' % value).rstrip('0').rstrip('.')
    return str(value)


def _table(header, rows):
    lines = ['| ' + ' | '.join(header) + ' |', '|' + '|'.join(' --- ' for _ in header) + '|']
    lines.extend('| ' + ' | '.join(_cell(c) for c in row) + ' |' for row in rows)
    return '\n'.join(lines)


def markdown(report):
    """The report as a page a person reads: verdict, layers, settings, features."""
    out = ['# Pour fill: KiCad against the fill stored in the Fusion file', '']
    out.append('Verdict: **%s** (exit %d).' % (report['status'].replace('_', ' '), report['exit_code']))
    if report['not_verified']:
        out.append('Not verified: %s.' % report['not_verified'])
    out.append('')
    out.append('- KiCad board: `%s` sha256 `%s`' % (Path(report['inputs']['kicad']['path']).name,
                                                    report['inputs']['kicad']['sha256']))
    out.append('- Fusion file: `%s` (%s) sha256 `%s`' % (Path(report['inputs']['fusion']['path']).name,
                                                         report['inputs']['fusion']['container'],
                                                         report['inputs']['fusion']['sha256']))
    fill = report['fusion_fill']
    out.append('- Fusion pours: %d, with a stored fill: %d (%d shapes; %s)'
               % (fill['pours'], fill['pours_with_stored_fill'], fill['stored_shapes'], fill['source']))
    tolerances = report['tolerances']
    out.append('- Frame: Fusion (x, y) is KiCad (x + %s, %s - y). Tolerances: edge %s mm, symmetric '
               'difference %s %% of the larger area, feature lengths %s mm, fractions %s; counts and yes/no exact.'
               % (_cell(float(report['frame_mm'][0])), _cell(float(report['frame_mm'][1])),
                  _cell(tolerances['edge_mm']), _cell(tolerances['area_pct']),
                  _cell(tolerances['feature_mm']), _cell(tolerances['fraction'])))
    out += ['', '## Per layer and net', '']
    rows = []
    for row in report['layers']:
        edges = row.get('edge_distance_mm') or {}
        rows.append([row['layer'], row['net'], row['kicad_area_mm2'], row.get('fusion_area_mm2'),
                     row.get('area_difference_pct'), row.get('symmetric_difference_mm2'),
                     row.get('symmetric_difference_pct'), edges.get('max'), edges.get('p95'), edges.get('p50'),
                     edges.get('beyond_pct'),
                     row['kicad_islands'], row.get('fusion_islands'), row['status'].replace('_', ' ')])
    out.append(_table(['layer', 'net', 'KiCad mm2', 'Fusion mm2', 'area diff %', 'sym. diff mm2', 'sym. diff %',
                       'edge max mm', 'edge p95 mm', 'edge p50 mm', 'edge beyond tol. %', 'KiCad islands',
                       'Fusion islands', 'verdict'], rows))
    rows = [[row['layer'], row['net'], piece['only_in'], piece['area_mm2'], piece['thickness_mm'],
             piece['at'][0], piece['at'][1]]
            for row in report['layers'] for piece in row.get('largest_differences', [])]
    if rows:
        out += ['', '## Largest pieces of copper only one engine has', '',
                'KiCad board coordinates. Thickness is twice the area over the perimeter.', '',
                _table(['layer', 'net', 'only in', 'area mm2', 'thickness mm', 'x', 'y'], rows)]
    out += ['', '## Pour settings in the Fusion file, in KiCad terms', '']
    rows = []
    for pour in report['pours']:
        for setting in pour['settings']:
            rows.append([pour['layer'], pour['net'], setting['setting'], setting['kicad'], setting['fusion'],
                         setting['fusion_source'], setting['verdict'].replace('_', ' ')])
    out.append(_table(['layer', 'net', 'setting', 'KiCad', 'Fusion file', 'read from', 'verdict'], rows))
    rows = [[p['layer'], p['net'], p['outline'], p['outline_distance_mm'], p['fill_stored'], p['stored_shapes']]
            for p in report['pours']]
    out += ['', _table(['layer', 'net', 'drawn outline', 'outline distance mm', 'fill stored', 'stored shapes'], rows)]
    returned = report.get('returned_against_exported')
    if returned:
        out += ['', '## Returned file against the exported file', '']
        rows = [[c['layer'], c['net'], c.get('attribute'), c.get('exported'), c.get('returned'), c['change']]
                for c in returned['pour_changes']]
        rows += [['-', '-', 'rule ' + c['rule'], c['exported'], c['returned'], 'changed'] for c in returned['rule_changes']]
        out.append(_table(['Fusion layer', 'net', 'attribute', 'exported', 'returned', 'change'], rows)
                   if rows else 'No pour attribute and no design rule differs.')
    if report['features']:
        out += ['', '## Features', '']
        rows = []
        for feature in report['features']:
            for index, value in enumerate(feature['values']):
                rows.append([feature['id'] if not index else '', feature['title'] if not index else '',
                             value['measure'], value['value_name'], value['kicad'], value['fusion'],
                             value.get('delta'), value['verdict'].replace('_', ' ')])
        out.append(_table(['id', 'feature', 'probe', 'value', 'KiCad', 'Fusion', 'delta', 'verdict'], rows))
        out += ['', _table(['id', 'feature', 'verdict'],
                           [[f['id'], f['title'], f['verdict'].replace('_', ' ')] for f in report['features']])]
    if report['findings']:
        out += ['', '## Findings', ''] + ['- ' + finding for finding in report['findings']]
    return '\n'.join(out) + '\n'


def load_features(path):
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise PourFillError('%s is not a readable features file: %s' % (path, error)) from None
    if not isinstance(data, dict) or not isinstance(data.get('features'), list):
        raise PourFillError('%s is not a features file' % path)
    data['source'] = {'path': str(path), 'sha256': _sha(path)}
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('kicad', type=Path, help='the filled KiCad board')
    parser.add_argument('fusion', type=Path, help='the Fusion file: .f3z, .fbrd or .brd')
    parser.add_argument('--export-report', type=Path, help='the export report holding frame_mm')
    parser.add_argument('--frame-mm', type=float, nargs=2, metavar=('DX', 'DY'))
    parser.add_argument('--features', type=Path)
    parser.add_argument('--exported', type=Path, help='the file that was given to Fusion')
    parser.add_argument('--tol-edge-mm', type=float, default=TOLERANCES['edge_mm'])
    parser.add_argument('--tol-area-pct', type=float, default=TOLERANCES['area_pct'])
    parser.add_argument('--tol-feature-mm', type=float, default=TOLERANCES['feature_mm'])
    parser.add_argument('--json', type=Path)
    parser.add_argument('--markdown', type=Path)
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return EXIT_OK if stop.code == 0 else EXIT_TOOLING
    try:
        if args.export_report and args.frame_mm:
            raise PourFillError('give --export-report or --frame-mm, not both')
        frame = (0.0, 0.0)
        if args.frame_mm:
            frame = tuple(args.frame_mm)
        elif args.export_report:
            try:
                recorded = json.loads(args.export_report.read_text(encoding='utf-8'))
                frame = tuple(float(v) for v in (recorded.get('frame_mm') or recorded['board']['frame_mm']))
            except (OSError, ValueError, KeyError, TypeError) as error:
                raise PourFillError('%s holds no frame_mm: %s' % (args.export_report, error)) from None
            if len(frame) != 2:
                raise PourFillError('%s: frame_mm is not two numbers' % args.export_report)
        for value in (args.tol_edge_mm, args.tol_area_pct, args.tol_feature_mm):
            if not (math.isfinite(value) and value >= 0):
                raise PourFillError('a tolerance must be a finite number, zero or more')
        features = load_features(args.features) if args.features else None
        report = compare(args.kicad, args.fusion, frame=frame, features=features, exported=args.exported,
                         tolerances={'edge_mm': args.tol_edge_mm, 'area_pct': args.tol_area_pct,
                                     'feature_mm': args.tol_feature_mm})
        text = markdown(report)
        for path, content in ((args.json, json.dumps(report, indent=2) + '\n'), (args.markdown, text)):
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding='utf-8')
    except (PourFillError, OSError, KeyError, TypeError) as error:
        print(json.dumps({'error': '%s: %s' % (type(error).__name__, error)}), file=sys.stderr)
        return EXIT_TOOLING
    sys.stdout.write(text)
    return report['exit_code']


if __name__ == '__main__':
    sys.exit(main())

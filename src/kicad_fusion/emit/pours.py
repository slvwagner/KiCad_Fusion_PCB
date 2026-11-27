"""Rebuild the copper pours the EAGLE importer drops.

Fusion 9.7 and the Fusion-dialect EAGLE writer store a pour as
``<polygonpour>`` inside its ``<signal name="...">``.  KiCad 10's EAGLE
importer reads everything around it but writes no zone at all: the
converted board loses every plane, every GND pad on it reads as an
open ratsnest link, and a router run over that board hand-routes
copper the pour already owns (measured 2026-11-01 on a real routed
convert: two full-board pours -- Top plus a Fusion-dialect Bottom
layer -- became zero zones, and every pour-connected pad read as an
open ratsnest link).

The zone the importer never wrote is rebuilt from the source, not
guessed:

- the signal name of the pour's ``<signal>`` ancestor becomes the zone
  net, in the modern file's string form (``(net "GND")``) -- measured
  2026-11-01: KiCad 10 assigns numeric net codes at load, binds a zone's
  ``(net <n>)`` (legacy) against nothing in a name-referenced board and
  reads the zone as unassigned, which an unfilled island-less pour then
  erases at refill;
- the pour layer maps by EAGLE number onto the KiCad stack (1 ->
  ``F.Cu``, 16 -> ``B.Cu``, 2..15 -> ``In1..In15``);
- the FIRST ``<polygonoutlineobjects>`` that is a direct child of the
  pour is the zone outline (its vertices are the drawing; the
  ``<polygonfilldetails>`` block is the *computed* fill -- its
  ``<polygonshape>`` ring carries >1600 vertices for the same pour and
  is never the deliverable);
- ``width`` becomes ``min_thickness`` (the pour's own stroke rule), capped at ``thermalwidth``
  so KiCad keeps the thermal spokes Fusion draws (``zone_min_width``), and
  ``thermalwidth`` becomes ``thermal_bridge_width``;
- the outline's **y is negated**: Eagle/Fusion is a y-down frame and the
  importer flips every other coordinate into KiCad's y-up frame -- an
  unflipped pour lands almost entirely off the board and the filler
  keeps only the sliver below the flip line (measured 2026-11-01:
  142 mm^2 of fill out of a ~6750 mm^2 board, and an empty fill on the
  flipped side).

Zones are written unfilled: ``boards.verify`` and every downstream
save refill them against rebuilt connectivity, which is the only fill
that tells the truth about joins.

  pours.rebuild(import_source_brd, out_board) -> report dict
"""
import math
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from ..ir.sexpr import Node, Q, parse, dumps

# EAGLE copper number -> KiCad layer id (after normalize_for_kicad the
# table is the standard 1..16 stack; 304-style Fusion numbers are gone).
COPPER_LAYER = {1: 'F.Cu'}
for _n in range(2, 16):                                   # 2..15 -> In1..In14
    COPPER_LAYER[_n] = f'In{_n - 1}.Cu'
COPPER_LAYER[16] = 'B.Cu'


class PourError(ValueError):
    pass


#: Largest angle one straight piece of a curved pour edge may span.
ARC_STEP_DEG = 5.0


def _arc_points(p1, p2, curve):
    """Points strictly between p1 and p2 on the arc of signed sweep ``curve`` degrees
    (counter-clockwise positive, Fusion's frame), at most ``ARC_STEP_DEG`` apart."""
    sweep = math.radians(curve)
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    chord = math.hypot(dx, dy)
    if chord == 0 or abs(sweep) < 1e-9:
        return []
    h = (chord / 2) / math.tan(sweep / 2)
    cx, cy = (p1[0] + p2[0]) / 2 - dy / chord * h, (p1[1] + p2[1]) / 2 + dx / chord * h
    r, a0 = math.hypot(p1[0] - cx, p1[1] - cy), math.atan2(p1[1] - cy, p1[0] - cx)
    steps = max(1, int(math.ceil(abs(curve) / ARC_STEP_DEG)))
    return [(cx + r * math.cos(a0 + sweep * i / steps), cy + r * math.sin(a0 + sweep * i / steps))
            for i in range(1, steps)]


def _vertices(ring):
    """Outline ring, y negated into KiCad's y-up frame (see module doc).

    A vertex's ``curve`` bends the edge to the next vertex into an arc; it is written as
    straight pieces of at most ``ARC_STEP_DEG`` along that arc, not as one straight edge."""
    raw = [(float(v.get('x')), float(v.get('y')), float(v.get('curve') or 0))
           for v in ring.findall('vertex')]
    points = []
    for i, (x, y, curve) in enumerate(raw):
        points.append((x, y))
        if curve and len(raw) > 1:
            nx, ny, _ = raw[(i + 1) % len(raw)]
            points.extend(_arc_points((x, y), (nx, ny), curve))
    return [[repr(round(x, 6)), repr(round(-y, 6))] for x, y in points]


#: What a pour gets when its source leaves a value out. Each use is reported in the pour's
#: ``defaulted`` list, never applied silently. Width and thermal width follow EAGLE's own polygon
#: defaults (10 mil stroke); thermal gap 0.5 mm and clearance 0 are the values KiCad's own zone
#: defaults would otherwise give; rank 6 is the lowest EAGLE rank (KiCad priority 0).
DEFAULT_POUR_WIDTH_MM = 0.254
DEFAULT_THERMAL_WIDTH_MM = 0.5
DEFAULT_THERMAL_GAP_MM = 0.5
DEFAULT_POUR_CLEARANCE_MM = 0.0
DEFAULT_POUR_RANK = 6


def _length_mm(text):
    text = str(text)
    return float(text[:-3]) * 0.0254 if text.endswith('mil') else float(text.removesuffix('mm'))


def pour_settings(pour, rules):
    """The zone settings of one ``<polygonpour>`` (``rules``: the board's design-rule params),
    with ``defaulted``: every setting the source did not state and a named default filled."""
    defaulted = []
    def given(name, default, where=None):
        raw = (where if where is not None else pour).get(name)
        if raw in (None, ''):
            defaulted.append(name)
            return default
        return raw
    thermal = given('thermalwidth', None)
    width = float(given('width', DEFAULT_POUR_WIDTH_MM))
    gap = given('slThermalIsolate', None, rules)
    return dict(
        min_thickness=repr(min(width, float(thermal))) if thermal is not None else repr(width),
        thermal_width=thermal if thermal is not None else repr(DEFAULT_THERMAL_WIDTH_MM),
        thermal_gap=_length_mm(gap) if gap is not None else DEFAULT_THERMAL_GAP_MM,
        clearance=float(given('isolate', DEFAULT_POUR_CLEARANCE_MM)),
        priority=6 - int(given('rank', DEFAULT_POUR_RANK)),
        island_removal_mode=1 if pour.get('orphans', 'no') == 'yes' else 0,
        defaulted=defaulted)


def zone_min_width(pour):
    """KiCad ``min_thickness`` for a Fusion pour: its ``width``, but never more than its
    ``thermalwidth``. Fusion draws thermal spokes of ``thermalwidth`` even when that is narrower
    than ``width``; KiCad drops every spoke narrower than the zone's minimum width, and the pad
    is then unconnected. Measured (2026-11-25): width 0.3048 with thermalwidth 0.1524 left an
    SMD GND pad open after refill; min_thickness 0.1524 connected it, nothing else changed."""
    width = float(pour.get('width') or DEFAULT_POUR_WIDTH_MM)
    thermal = pour.get('thermalwidth')
    return repr(min(width, float(thermal))) if thermal else repr(width)


def read_pours(brd_path):
    """Every ``<polygonpour>`` in the board: net, layer, outline, widths."""
    root = ET.parse(brd_path).getroot()
    params={p.get('name'):p.get('value') for p in root.findall('.//designrules/param')}
    pours = []
    for signal in root.iter('signal'):
        net = signal.get('name') or ''
        for pour in signal.findall('polygonpour'):
            layer = int(pour.get('layer'))
            if layer not in COPPER_LAYER:
                raise PourError(f'pour layer {layer} is outside the standard '
                                f'1..16 stack -- normalize the board first')
            outline = pour.findall('polygonoutlineobjects')
            if not outline:
                raise PourError(f'pour on {net}/{layer} has no outline '
                                f'objects -- nothing to rebuild from')
            pts = _vertices(outline[0])
            if len(pts) < 3:
                continue                                  # degenerate: skip
            pours.append({
                'net': net,
                'eagle_layer': layer,
                'kicad_layer': COPPER_LAYER[layer],
                'pts': pts,
                **pour_settings(pour, params),
            })
    return pours


def _zone(pour):
    """One pour as a Node -- quoted strings are ``Q`` leaves, the rest atoms."""
    def node(tag, *items):
        return Node([tag] + list(items))

    return node('zone',
            node('net', Q(pour['net'])),
            node('layers', Q(pour['kicad_layer'])),
            node('name', Q('')),
            node('uuid', Q(str(uuid.uuid4()))),
            node('hatch', 'edge', 0.5),
            node('priority', pour['priority']),
            node('connect_pads', node('clearance', pour['clearance'])),
            node('min_thickness', float(pour['min_thickness']) or 0.254),
            node('filled_areas_thickness', 'no'),
            node('fill',
                 node('island_removal_mode', pour['island_removal_mode']),
                 node('thermal_gap', pour['thermal_gap']),
                 node('thermal_bridge_width', float(pour['thermal_width']) or 0.5)),
            node('polygon', node('pts',
                 *[node('xy', x, y) for x, y in pour['pts']])))


def rebuild(brd_path, board_path):
    """Inject a pour zone for every source ``<polygonpour>``.

    ``brd_path`` is the normalized EAGLE board fed to the importer (the
    ``*.import-source.brd`` beside the output), ``board_path`` the
    imported KiCad board.  Zones are appended to the board after the
    net table; refilling is the caller's job.  Returns a report dict.
    """
    pours = read_pours(brd_path)
    tree = parse(Path(board_path).read_text(encoding='utf-8'))

    zone_idx = next((i for i, child in enumerate(tree)
                     if isinstance(child, Node) and child.tag == 'zone'),
                    next((i for i, child in enumerate(tree)
                          if isinstance(child, Node) and child.tag == 'net'),
                         len(tree)))
    new_zones = []
    for pour in pours:
        tree.insert(zone_idx, _zone(pour))
        zone_idx += 1
        new_zones.append({'net': pour['net'],
                          'layer': pour['kicad_layer'],
                          'vertices': len(pour['pts']),
                          'defaulted': pour['defaulted']})
    Path(board_path).write_text(dumps(tree), encoding='utf-8')
    return {'pours': new_zones}

"""Copper geometry from a KiCad board file, read-only, for the audit detectors.

Adopted from the predecessor repository's audit trio (see
vendor/PROVENANCE.md): their detectors ran on their native XML copper
(``native_geometry.copper``); this reader gives the same object vocabulary
from a `.kicad_pcb` s-expression so the three detection laws ported without
rewrite. It parses the file and writes nothing; it imports no geometry
library — the detectors build shapes, this only reads.

Object vocabulary (kept aligned with the source's ``copper()``):
- ``wire`` — one segment: ``start``/``end`` points, ``width``, ``layer``,
  ``net``;
- ``via`` — centre ``x,y``, outer ``size``, ``drill`` and ``net``, projected
  ONCE PER COPPER LAYER (the source's ``copper()`` emits a via per physical
  layer, so layer-keyed detectors see the same world);
- ``pad`` — absolute centre ``x,y``, size ``w,h``, ``shape`` name,
  composition ``degrees`` (footprint + pad rotation, CCW), ``drill``,
  ``net``, footprint ``reference`` and pad ``name`` (the transform the
  source did upstream in ``pad_records`` happens here);
- ``fill`` — one refilled zone island: ``points`` plus ``holes`` (each a
  point ring), ``net``, ``layer``.

Two laws kept from the source's reader: curved copper is refused explicitly
(an arc segment cannot be measured by these polygonal detectors and must not
be dropped silently — the reader raises naming the count), and a zone fill
island with a curved boundary edge is refused the same way. Zero-length
segments are dropped at the reader: they connect nothing geometrically.

Net is read as a NAME: ``(net 1 "GND")`` and ``(net "GND")`` both yield
"GND" (nets are name-valued in this repo's boards, measured earlier); zones
prefer ``net_name``.
"""
import math
from pathlib import Path

from ..ir import sexpr

WIRE, VIA, PAD, FILL = 'wire', 'via', 'pad', 'fill'


def _number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _xy_at(node, tag):
    at = sexpr.child(node, tag)
    if at is None:
        raise sexpr.SExprError(tag + ' coordinates missing')
    vals = sexpr.atoms(at)
    if len(vals) < 2:
        raise sexpr.SExprError(tag + ' needs x y')
    x = _number(vals[0])
    y = _number(vals[1])
    if x is None or y is None:
        raise sexpr.SExprError(tag + ' coordinates are not numbers')
    rotation = _number(vals[2]) if len(vals) > 2 else None
    return (x, y), rotation


def _net_name(node, *, net_table=None):
    """The net NAME of an object: ``(net 1 "GND")``/(net "GND") -> "GND"."""
    net_name = sexpr.value(node, 'net_name')
    if net_name is not None:
        return str(net_name)
    n = sexpr.child(node, 'net')
    if n is not None:
        refs = sexpr.atoms(n)
        if refs:
            numeric = _number(refs[0])
            if len(refs) >= 2 and numeric is not None:
                return net_table.get(int(numeric), '') if net_table is not None else str(refs[1])
            if numeric is None or numeric != 0:
                return str(refs[0])
    if net_table is not None:
        numeric = _number(sexpr.value(node, 'net'))
        if numeric is not None:
            return net_table.get(int(numeric), '')
    return ''


def _net_table(tree):
    """The board's `(net <number> "<name>")` table; a name-only board needs
    none (its net atoms already name the net)."""
    table = {}
    for n in sexpr.children(tree, 'net'):
        refs = sexpr.atoms(n)
        if len(refs) >= 2:
            numeric = _number(refs[0])
            key = int(numeric) if numeric is not None else refs[0]
            table[key] = str(refs[1])
    return table


def copper(tree):
    """Copper objects from a parsed ``kicad_pcb`` tree (read-only)."""
    table = _net_table(tree)
    expanded = []
    arcs = 0
    first_arc = None
    for track in sexpr.children(tree, 'segment'):
        width = _number(sexpr.value(track, 'width'))
        if width is None:
            raise sexpr.SExprError('a track segment has no numeric width')
        (start, _), (end, _) = _xy_at(track, 'start'), _xy_at(track, 'end')
        if start == end:
            continue
        uuid = sexpr.value(track, 'uuid')
        expanded.append(dict(kind=WIRE, net=_net_name(track, net_table=table),
                             layer=str(sexpr.value(track, 'layer', 'F.Cu')),
                             width=width, start=start, end=end,
                             uuid=str(uuid) if uuid is not None else None))
    for arc in sexpr.children(tree, 'arc'):
        arcs += 1
        if first_arc is None:
            at = sexpr.child(arc, 'start')
            first_arc = (str(sexpr.atoms(at)[0]), str(sexpr.atoms(at)[1])) if at else None
    if arcs:
        raise ValueError(
            f'{arcs} curved track segment(s) cannot be measured by these '
            f'polygonal detectors (first arc at {first_arc}); refusing to '
            'drop copper silently')
    for zone in sexpr.children(tree, 'zone'):
        net = _net_name(zone, net_table=table)
        for poly in sexpr.children(zone, 'filled_polygon'):
            layer = str(sexpr.value(poly, 'layer', 'F.Cu'))
            pts_node = sexpr.child(poly, 'pts')
            if pts_node is None:
                continue
            points, curved = [], False
            for child in pts_node:
                if not isinstance(child, sexpr.Node):
                    continue
                if child.tag == 'xy':
                    x = _number(str(sexpr.atoms(child)[0]))
                    y = _number(str(sexpr.atoms(child)[1]))
                    if x is None or y is None:
                        raise sexpr.SExprError('a fill vertex is not a number')
                    points.append((x, y))
                elif child.tag in ('arc', 'curve'):
                    curved = True
                    break
            if curved:
                raise ValueError(
                    f'a refilled zone island (net {net!r}, layer {layer}) '
                    'carries a curved boundary edge; these detectors measure '
                    'rectilinear fills, refusing to shrink an island silently')
            if len(points) < 3:
                continue
            holes = []
            for holes_node in sexpr.children(poly, 'holes'):
                for hole in sexpr.children(holes_node, 'hole'):
                    hole_pts = sexpr.child(hole, 'pts')
                    if hole_pts is None:
                        continue
                    holes.append([(_number(str(sexpr.atoms(xy)[0])),
                                   _number(str(sexpr.atoms(xy)[1])))
                                  for xy in hole_pts
                                  if isinstance(xy, sexpr.Node) and xy.tag == 'xy'
                                  and _number(str(sexpr.atoms(xy)[0])) is not None])
            expanded.append(dict(kind=FILL, net=net, layer=layer,
                                 points=points, holes=holes))
    for footprint in sexpr.children(tree, 'footprint'):
        at = sexpr.child(footprint, 'at')
        (fx, fy), frot = _xy_at(footprint, 'at') if at is not None else ((0.0, 0.0), None)
        frot = frot if frot is not None else 0.0
        reference = ''
        for prop in sexpr.children(footprint, 'property'):
            if str(sexpr.atoms(prop)[0]) == 'Reference' and len(sexpr.atoms(prop)) > 1:
                reference = str(sexpr.atoms(prop)[1])
        for pad in sexpr.children(footprint, 'pad'):
            pad_at = sexpr.child(pad, 'at')
            (px, py), prot = _xy_at(pad, 'at') if pad_at is not None else ((0.0, 0.0), None)
            prot = prot if prot is not None else 0.0
            # KiCad's y-down frame (see autoroute.maze.pad_position): the y-up
            # rotation mirrored every pad of a part at 90/270 degrees.  The
            # pad angle in the file already includes the footprint's rotation.
            a = math.radians(frot)
            ax = fx + px * math.cos(a) + py * math.sin(a)
            ay = fy - px * math.sin(a) + py * math.cos(a)
            degrees = prot % 360
            size = sexpr.child(pad, 'size')
            vals = sexpr.atoms(size) if size is not None else []
            w = _number(vals[0]) if vals else None
            h = _number(vals[1]) if len(vals) > 1 else w
            # The shape is the pad node's third atom -- (pad NUMBER TYPE SHAPE ...);
            # there is no (shape ...) child, so the old read fell back to 'rect'
            # for every pad and a 0.4 mm round BGA land became a square
            # (measured: the escape planner refused the designer's own dogbone
            # sites).  review/boarddata.py learned the same law for drawing.
            atoms = sexpr.atoms(pad)
            shape = str(atoms[2]) if len(atoms) > 2 else 'rect'
            rr_node = sexpr.child(pad, 'roundrect_rratio')
            rratio = _number(sexpr.atoms(rr_node)[0]) if rr_node is not None else 0.25
            drill_n = sexpr.child(pad, 'drill')
            drill = _number(sexpr.atoms(drill_n)[0]) if drill_n is not None else 0.0
            layers_node = sexpr.child(pad, 'layers')
            tokens = sexpr.atoms(layers_node) if layers_node is not None else ['F.Cu']
            layer = next((t for t in tokens if t.endswith('.Cu')), 'F.Cu')
            if layer not in ('F.Cu', 'B.Cu') and not layer.endswith('.Cu'):
                layer = 'F.Cu'
            pad_names = sexpr.atoms(pad)
            expanded.append(dict(kind=PAD, net=_net_name(pad, net_table=table),
                                 x=ax, y=ay, w=w, h=h, pad_shape=shape, rratio=rratio,
                                 degrees=degrees, drill=drill if drill else 0.0,
                                 reference=reference, layer=layer,
                                 name=str(pad_names[0]) if pad_names else '',
                                 layers=list(tokens)))
    for via in sexpr.children(tree, 'via'):
        (x, y), _ = _xy_at(via, 'at')
        size = _number(sexpr.value(via, 'size'))
        drill = sexpr.child(via, 'drill')
        drill_n = _number(sexpr.atoms(drill)[0]) if drill is not None else None
        layers_node = sexpr.child(via, 'layers')
        layer_names = sexpr.atoms(layers_node) if layers_node is not None else ['F.Cu', 'B.Cu']
        for layer in layer_names:
            uuid = sexpr.value(via, 'uuid')
            expanded.append(dict(kind=VIA, net=_net_name(via, net_table=table),
                                 x=x, y=y, size=size, drill=drill_n,
                                 layer=str(layer), layers=list(layer_names),
                                 uuid=str(uuid) if uuid is not None else None))
    return expanded


def read_copper(board_path):
    """Copper objects from a `.kicad_pcb` file path (read-only)."""
    text = Path(board_path).read_text(encoding='utf-8')
    return copper(sexpr.parse(text))
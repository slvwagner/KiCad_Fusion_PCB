"""Copy the routing of a returned Fusion board onto a KiCad board that has the same parts and outline.

For a board an owner routed in Fusion while the KiCad project stays the design record. The
KiCad EAGLE importer is not used: it drops through vias without a word (``docs/findings.md``,
"The Eagle importer keeps everything except the pour") and writes a whole new board. Here
the KiCad board keeps every footprint, pad net and rule; only copper is added:

- signal ``wire`` on a mapped copper layer -> ``segment`` (``arc`` when it has a ``curve``);
- ``via`` -> through ``via``; a via without ``diameter`` gets the diameter Fusion derives
  from the board's own rules: drill + 2 x clamp(drill x ``rvViaOuter``, ``rlMinViaOuter``,
  ``rlMaxViaOuter``), and the report says it was derived;
- ``polygonpour`` on a mapped layer -> unfilled ``zone`` (outline = the pour's first direct
  ``polygonoutlineobjects``, as ``emit.pours``; minimum width capped at the thermal spoke width,
  ``pours.zone_min_width``), refilling is the caller's job.

A board that already carries routing is refused unless ``--replace``: then every board-level
track, arc, via and copper zone is removed first (rule areas stay) and the counts are reported.

The frame comes from the outline (``emit.fusion_board.frame``): the board outlines must be
the same segments, otherwise nothing is written. Copper on a layer that is not mapped
(e.g. an inner layer outside a 2-layer stack) is **not** carried over and is listed per
layer and net as a finding; so are airwires (layer 19, unrouted) and nets that the KiCad
board does not have (a pour on such a net is written on that net name and reported).
Fusion net ``N`` binds to the KiCad net ``N`` or the one ending in ``/N``, with ``/``
inside ``N`` written as KiCad's ``{slash}``.

    python -m kicad_fusion.emit.fusion_routing_return DESIGN.f3z BOARD.kicad_pcb OUT.kicad_pcb \
        --layer F.Cu=1 --layer B.Cu=304 [--replace]

Exit codes: 0 written, nothing left behind; 5 written with findings (unmapped copper,
unrouted airwires, unknown nets); 2 bad input (frame mismatch, board already routed without
``--replace``).
"""
import argparse
import json
import math
import sys
import uuid
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from ..ir.sexpr import Node, Q, children, child, dumps, parse
from .fusion import FusionArchive
from .fusion_board import frame
from .pours import _zone, zone_min_width

UNROUTED = '19'


def _mm(text):
    text = str(text)
    if text.endswith('mil'):
        return float(text[:-3]) * 0.0254
    return float(text.removesuffix('mm'))


def _n(v):
    return f'{v:.6f}'.rstrip('0').rstrip('.')


def via_diameter(drill, rules):
    ring = min(max(drill * float(rules.get('rvViaOuter', '0.25')), _mm(rules.get('rlMinViaOuter', '0.2mm'))),
               _mm(rules.get('rlMaxViaOuter', '0.5mm')))
    return drill + 2 * ring


def _arc_mid(p1, p2, curve):
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    c = math.hypot(dx, dy)
    h = (c / 2) / math.tan(math.radians(curve) / 2)
    cx, cy = (p1[0] + p2[0]) / 2 - dy / c * h, (p1[1] + p2[1]) / 2 + dx / c * h
    r, a0 = math.hypot(p1[0] - cx, p1[1] - cy), math.atan2(p1[1] - cy, p1[0] - cx)
    am = a0 + math.radians(curve) / 2
    return cx + r * math.cos(am), cy + r * math.sin(am)


#: Public names for the helpers other return paths share.
kicad_number = _n
arc_mid = _arc_mid


def _is_rule_area(zone):
    return child(zone, 'keepout') is not None


def transfer(native_board, kicad_text, layer_map, replace=False):
    """Return (new board text, report). ``layer_map`` is {kicad layer: fusion layer number}.

    A board that already carries routing is refused unless ``replace``: then every board-level
    track, arc, via and copper zone is removed first (rule areas stay) and the count is reported.
    """
    tree = parse(kicad_text)
    existing = [n for kind in ('segment', 'arc', 'via', 'zone') for n in children(tree, kind)
                if not (kind == 'zone' and _is_rule_area(n))]
    if existing and not replace:
        raise ValueError('the KiCad board already carries copper; give an unrouted board or replace=True')
    replaced = dict(__import__('collections').Counter(str(n[0]) for n in existing))
    for n in existing:
        tree.remove(n)
    dx, dy = frame(native_board, tree)
    to_kicad = lambda x, y: (round(float(x) + dx, 6), round(dy - float(y), 6))
    by_fusion = {str(v): k for k, v in layer_map.items()}
    # A through via spans the board's first to last copper layer in its layerSetup numbering
    # (a 64-layer dialect numbers the bottom layer 304 but writes through vias as 1-64); a
    # design without a layerSetup falls back to the layer map's top and bottom numbers.
    from ..ir.eagle_compat import through_extent as stack_extent
    through_extent = stack_extent(native_board)
    if through_extent is None:
        if 'F.Cu' not in layer_map or 'B.Cu' not in layer_map:
            raise ValueError('the layer map must name the Fusion numbers of F.Cu and B.Cu')
        through_extent = '%s-%s' % (layer_map['F.Cu'], layer_map['B.Cu'])
    board = native_board.find('drawing/board')
    rules = {p.get('name'): p.get('value') for p in board.iter('param')}
    names = set()
    for fp in children(tree, 'footprint'):
        for pad in children(fp, 'pad'):
            net = child(pad, 'net')
            if net is not None:
                names.add(str(net[-1]))

    def kicad_net(name):
        name = name.replace('/', '{slash}')        # KiCad's escape for '/' inside a label name
        hit = [n for n in names if n == name or n.endswith('/' + name)]
        return hit[0] if len(hit) == 1 else None

    written, left, unrouted, unknown, derived = Counter(), Counter(), Counter(), set(), Counter()
    zones = []
    for signal in board.find('signals'):
        fname = signal.get('name')
        net = kicad_net(fname)
        copper = [c for c in signal if c.tag in ('wire', 'via', 'polygonpour', 'polygon')]
        if copper and net is None:
            unknown.add(fname)
        for c in copper:
            layer = c.get('layer')
            if c.tag == 'wire' and layer == UNROUTED:
                unrouted[fname] += 1
                continue
            if c.tag in ('wire', 'polygonpour', 'polygon') and layer not in by_fusion:
                left[(layer, fname, c.tag)] += 1
                continue
            name = Q(net or fname)
            if c.tag == 'wire':
                p1, p2 = (float(c.get('x1')), float(c.get('y1'))), (float(c.get('x2')), float(c.get('y2')))
                common = [Node(['width', _n(float(c.get('width')))]), Node(['layer', Q(by_fusion[layer])]),
                          Node(['net', name]), Node(['uuid', Q(str(uuid.uuid4()))])]
                curve = float(c.get('curve', 0) or 0)
                if abs(curve) > 1e-9:
                    m = _arc_mid(p1, p2, curve)
                    tree.append(Node(['arc', Node(['start', *map(_n, to_kicad(*p1))]), Node(['mid', *map(_n, to_kicad(*m))]),
                                      Node(['end', *map(_n, to_kicad(*p2))]), *common]))
                    written['arc'] += 1
                else:
                    tree.append(Node(['segment', Node(['start', *map(_n, to_kicad(*p1))]), Node(['end', *map(_n, to_kicad(*p2))]), *common]))
                    written['segment'] += 1
            elif c.tag == 'via':
                # A through via spans exactly the board's top to bottom copper layer, in
                # Fusion's numbering for this board. Any other extent (blind, buried) or a
                # missing one is not written as a through via: it is left over, as a finding.
                extent = c.get('extent')
                if extent is None or extent != through_extent:
                    left[('via-extent ' + str(extent), fname, 'via')] += 1
                    continue
                drill = float(c.get('drill'))
                if c.get('diameter') is not None:
                    dia = float(c.get('diameter'))
                else:
                    dia = via_diameter(drill, rules); derived[(_n(drill), _n(dia))] += 1
                tree.append(Node(['via', Node(['at', *map(_n, to_kicad(c.get('x'), c.get('y')))]), Node(['size', _n(dia)]),
                                  Node(['drill', _n(drill)]), Node(['layers', Q('F.Cu'), Q('B.Cu')]), Node(['net', name]),
                                  Node(['uuid', Q(str(uuid.uuid4()))])]))
                written['via'] += 1
            else:
                ring = c.find('polygonoutlineobjects') if c.tag == 'polygonpour' else c
                verts = ring.findall('vertex') if ring is not None else []
                if len(verts) < 3:
                    left[(layer, fname, c.tag + ' (no outline)')] += 1
                    continue
                if any(v.get('curve') for v in verts):
                    left[(layer, fname, c.tag + ' curved edges written straight')] += 1
                pts = [list(map(repr, to_kicad(v.get('x'), v.get('y')))) for v in verts]
                pour = dict(net=net or fname, kicad_layer=by_fusion[layer], pts=pts,
                            min_thickness=zone_min_width(c), thermal_width=c.get('thermalwidth') or '0.5',
                            thermal_gap=_mm(rules['slThermalIsolate']) if rules.get('slThermalIsolate') else 0.5,
                            clearance=float(c.get('isolate', '0')), priority=6 - int(c.get('rank', '6')),
                            island_removal_mode=1 if c.get('orphans', 'no') == 'yes' else 0)
                tree.append(_zone(pour)); zones.append(dict(net=pour['net'], layer=pour['kicad_layer'], vertices=len(pts)))
                written['zone'] += 1
    findings = []
    for (layer, net, tag), k in sorted(left.items()):
        findings.append(dict(kind='copper_not_carried', layer=layer, net=net, element=tag, count=k))
    for net, k in sorted(unrouted.items()):
        findings.append(dict(kind='unrouted_airwire', net=net, count=k))
    for net in sorted(unknown):
        findings.append(dict(kind='net_not_on_kicad_pads', net=net))
    report = dict(frame_mm=[dx, dy], layers=layer_map, replaced_existing=replaced, written=dict(written), zones=zones,
                  derived_via_diameters=[dict(drill=d, diameter=s, count=k) for (d, s), k in derived.items()],
                  findings=findings, zones_filled=False)
    return dumps(tree) + '\n', report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('design'); p.add_argument('board'); p.add_argument('output')
    p.add_argument('--layer', action='append', required=True, help='KICAD=FUSION, e.g. F.Cu=1')
    p.add_argument('--replace', action='store_true', help='remove the existing routing of the board first')
    a = p.parse_args(argv)
    try:
        out = Path(a.output)
        if out.exists():
            raise ValueError('output exists')
        layer_map = dict(item.split('=', 1) for item in a.layer)
        with FusionArchive(a.design) as archive:
            native = ET.fromstring(archive.board_bytes())
        text, report = transfer(native, Path(a.board).read_text(encoding='utf-8-sig'), layer_map, a.replace)
        out.write_text(text, encoding='utf-8')
        print(json.dumps(report, indent=2))
        return 5 if report['findings'] else 0
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())

"""Terminal track-end audit: which ends rely on copper overlap, not anchors.

Adopted from the predecessor repository's `audit_routing_endpoints.py` (see
vendor/PROVENANCE.md), re-based onto `verify/copper.py`. The law: a route is
finished at an exact anchor — a pad/via centre or an exact T junction on a
receiving centreline. A terminal end that lands inside another track's
copper without touching anything exactly is a finding (`track_edge_overlap`),
and a terminal end that lands on a pad or via away from its centre is a
finding (`off_centre_pad` / `off_centre_via`).

Terminal ends only: shared vertices between tracks are internal junctions
and are excluded from the review; an end with no anchor and no overlap may
be a legal filled-plane connection and is counted, not called open — this is
neither DRC nor an open-net count, and `connection_findings` reviews those
ends against the fills.
"""
import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from shapely.geometry import LineString, Point

from ..ir import sexpr
from .copper import WIRE, VIA, PAD, read_copper
from .pad_anchors import pad_polygon, via_shape

TOLERANCE_MM = 0.0001


def anchor_label(obj):
    if obj['kind'] == PAD:
        return f"{obj['reference']}.{obj['name']}"
    return f"VIA@({obj['x']:g},{obj['y']:g})"


def anchor_shape(obj):
    return pad_polygon(obj) if obj['kind'] == PAD else via_shape(obj)


def audit(objects, tolerance=TOLERANCE_MM):
    """The terminal-end audit over a copper object list."""
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError('Positive finite coordinate tolerance required')
    groups = defaultdict(list)
    for obj in objects:
        if obj['kind'] in (WIRE, VIA, PAD):
            groups[(obj['layer'], obj['net'])].append(obj)
    findings = []
    unchecked = 0
    checked = 0
    for (layer, net), group in groups.items():
        wires = [o for o in group if o['kind'] == WIRE]
        anchors = [(o, anchor_shape(o)) for o in group if o['kind'] != WIRE]
        lines = {id(o): LineString([o['start'], o['end']]) for o in wires}
        shapes = {id(o): lines[id(o)].buffer(o['width'] / 2, 4) for o in wires}
        ends = {id(o): [o['start'], o['end']] for o in wires}
        for wire in wires:
            width = wire['width']
            for end_index, xy in enumerate(ends[id(wire)], 1):
                # Consecutive segments' internal vertices are not terminations.
                if any(math.dist(xy, point) <= tolerance
                       for other in wires if other is not wire
                       for point in ends[id(other)]):
                    continue  # a shared vertex: internal junction, not a terminal
                checked += 1
                point = Point(xy)
                row = dict(net=net, layer=layer, end=end_index,
                           endpoint_mm=[xy[0], xy[1]], wire_width=width)
                contacts = [(o, shape) for o, shape in anchors
                            if point.distance(shape) <= width / 2 + tolerance]
                if contacts:
                    anchor, _shape = min(
                        contacts, key=lambda pair: point.distance(
                            Point((pair[0]['x'], pair[0]['y']))))
                    kind_label = 'pad' if anchor['kind'] == PAD else 'via'
                    distance = point.distance(Point((anchor['x'], anchor['y'])))
                    if distance > tolerance:
                        findings.append(dict(
                            row, kind='off_centre_' + kind_label,
                            target=anchor_label(anchor),
                            target_mm=[anchor['x'], anchor['y']],
                            offset_mm=distance))
                    continue
                if any(point.distance(lines[id(other)]) <= tolerance
                       for other in wires if other is not wire):
                    continue  # exact T junction on a receiving centreline
                overlaps = [(other, shapes[id(other)]) for other in wires
                            if other is not wire
                            and point.distance(shapes[id(other)]) <= width / 2 + tolerance]
                if overlaps:
                    # membership is judged on the outline; the reported offset
                    # is the centreline distance (the source's measurement).
                    other, _outline = min(overlaps,
                                          key=lambda pair: point.distance(lines[id(pair[0])]))
                    target = lines[id(other)].interpolate(lines[id(other)].project(point))
                    findings.append(dict(
                        row, kind='track_edge_overlap',
                        target='track ({},{})..({},{})'.format(
                            *other['start'], *other['end']),
                        target_mm=[target.x, target.y],
                        offset_mm=point.distance(lines[id(other)])))
                else:
                    unchecked += 1  # may be a legal filled-plane connection
    return dict(coordinate_tolerance_mm=tolerance,
                terminal_ends_checked=checked,
                ends_without_explicit_anchor=unchecked,
                finding_counts=dict(Counter(f['kind'] for f in findings)),
                findings=findings,
                scope='Terminal ends only; through-routing and shared internal vertices '
                      'are excluded. Unmatched ends may terminate in filled planes — '
                      'connection_findings reviews those against the fills. Findings '
                      'require review; pad-edge exceptions may be intentional. This is '
                      'neither DRC nor an open-net count.')


def findings(report):
    return report['findings']


def _cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('board', type=Path)
    parser.add_argument('--tolerance', type=float, default=TOLERANCE_MM)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    report = audit(read_copper(args.board), tolerance=args.tolerance)
    report.update(source=str(args.board),
                  source_sha256=hashlib.sha256(args.board.read_bytes()).hexdigest())
    text = json.dumps(report, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(text, encoding='utf-8')
    else:
        print(text)
    print('Terminal-end review:', dict(report['finding_counts']),
          '; not a connectivity/DRC result')
    return 5 if report['findings'] else 0


if __name__ == '__main__':
    raise SystemExit(_cli())
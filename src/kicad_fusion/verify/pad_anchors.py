"""Pad/via anchor audit: which terminals carry an EXPLICIT track attachment.

Adopted from the predecessor repository's `audit_pad_anchors.py` (see
vendor/PROVENANCE.md), re-based onto this repository's copper reader
(`verify/copper.py`). The law is unchanged — at every pad and via, measure
the same-net same-layer track attachments and distinguish honest states:

- `centre_endpoint` — a track ENDPOINT at the anchor's centre within the
  coordinate tolerance (the routing-finish standard);
- `centre_on_trace_without_endpoint` — a track's centreline passes through
  the centre without an endpoint there (through-routing; a legal anchor);
- `copper_contact_without_centre_endpoint` — copper touches the anchor's
  shape but no centreline reaches the centre ("merely touching a pad edge,
  via ring or another trace's width is insufficient routing finish" — this
  repo's endpoint law, measured independently);
- `no_explicit_track_contact` — nothing touches; the anchor may be fed by a
  fill or be unconnected — both are separate questions this audit does not
  answer.

Scope, kept honest as the source put it: pours, net completeness and
intentional pad-edge exceptions are NOT this check's verdict; its counts are
anchor/layer observations, not an airwire count or a DRC pass. A pad whose
centre is fed only by a fill is reported in `no_explicit_track_contact`
with its contact facts; the filled-plane question belongs to
`connection_findings`. No CAD is changed.

Pads whose centre is not anchored in one of the middle two states are the
finding class of this detector: they are exactly the attachment cases that
must be reviewed before the board is called finished.
"""
import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon

from ..ir import sexpr
from .copper import WIRE, VIA, PAD, read_copper

TOLERANCE_MM = 0.0001  # 0.1 um; also accommodates exported-coordinate rounding


def pad_polygon(pad):
    """The pad's outline polygon in absolute mm: the size box rotated CCW by
    the composed footprint+pad rotation. A circle pad is its disc. Custom
    and trapezoid shapes fall back to their nominal box — their true outline
    lives in the footprint primitives, which this reader does not carry."""
    if not pad.get('w') or not pad.get('h'):
        raise ValueError(f"pad {pad['reference']}.{pad['name']} has no numeric size")
    if pad['pad_shape'] == 'circle':
        return Point(pad['x'], pad['y']).buffer(pad['w'] / 2, 16)
    cx, cy = pad['x'], pad['y']
    # Rounded corners, KiCad's law (padstack.cpp RoundRectRadius, 10.0.6):
    # radius = min(w, h) * ratio, ratio clipped to [0, 0.5]; an oval is the
    # fully-rounded case.  The box with square corners over-claims copper at
    # every corner -- enough to refuse a dogbone between round BGA lands.
    radius = 0.0
    if pad['pad_shape'] == 'roundrect':
        radius = min(pad['w'], pad['h']) * max(0.0, min(0.5, pad.get('rratio', 0.25)))
    elif pad['pad_shape'] == 'oval':
        radius = min(pad['w'], pad['h']) / 2
    a = math.radians(pad.get('degrees') or 0.0)
    cos, sin = math.cos(a), math.sin(a)
    # KiCad's y-down frame: a positive angle turns counter-clockwise on screen
    hw, hh = pad['w'] / 2 - radius, pad['h'] / 2 - radius
    core = Polygon([(cx + dx * cos + dy * sin, cy - dx * sin + dy * cos)
                    for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))])
    if radius <= 0:
        return core
    if hw <= 1e-9 and hh <= 1e-9:
        return Point(cx, cy).buffer(radius, 16)
    if hw <= 1e-9 or hh <= 1e-9:
        # a stadium: the segment between its two end-cap centres, buffered
        ends = [(max(hw, 0.0), max(hh, 0.0)), (-max(hw, 0.0), -max(hh, 0.0))]
        return LineString([(cx + dx * cos + dy * sin, cy - dx * sin + dy * cos)
                           for dx, dy in ends]).buffer(radius, 16)
    return core.buffer(radius, 16)


def via_shape(via):
    """The via's copper annulus: outer circle minus the drill."""
    outer = Point(via['x'], via['y']).buffer((via['size'] or 0.0) / 2, 16)
    inner = Point(via['x'], via['y']).buffer((via['drill'] or 0.0) / 2, 16)
    if inner.is_empty or inner.area <= 0:
        return outer
    return outer.difference(inner)


def audit(objects, tolerance=TOLERANCE_MM):
    """The anchor audit over a copper object list (from `copper.read_copper`
    or `copper.copper`). Returns the report; raises on a non-auditable board
    (an anchor with no usable size)."""
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError('Positive finite coordinate tolerance required')
    wires = defaultdict(list)  # (net, layer) -> geometry records
    anchors = []
    for obj in objects:
        if obj['kind'] == WIRE:
            line = LineString([obj['start'], obj['end']])
            wires[(obj['net'], obj['layer'])].append(
                dict(points=[obj['start'], obj['end']], line=line,
                     shape=line.buffer(obj['width'] / 2, 4), raw=obj))
        elif obj['kind'] == PAD:
            anchors.append((f"{obj['reference']}.{obj['name']}", PAD,
                            obj['net'], obj['layer'], (obj['x'], obj['y']),
                            pad_polygon(obj)))
        elif obj['kind'] == VIA:
            anchors.append((f"VIA@({obj['x']:g},{obj['y']:g})", VIA,
                            obj['net'], obj['layer'], (obj['x'], obj['y']),
                            via_shape(obj)))
    if not anchors:
        raise ValueError('no pads or vias on this board — an audit needs '
                         'anchors; refusing to report an empty observation')
    rows = []
    for label, kind, net, layer, centre, shape in anchors:
        point = Point(centre)
        contacts = []
        for record in wires[(net, layer)]:
            if shape.distance(record['shape']) > tolerance:
                continue
            contacts.append(dict(
                endpoints_mm=record['points'],
                endpoint_offsets_mm=[point.distance(Point(pt)) for pt in record['points']],
                centreline_offset_mm=point.distance(record['line'])))
        if contacts and min(min(c['endpoint_offsets_mm']) for c in contacts) <= tolerance:
            status = 'centre_endpoint'
        elif contacts and min(c['centreline_offset_mm'] for c in contacts) <= tolerance:
            status = 'centre_on_trace_without_endpoint'
        elif contacts:
            status = 'copper_contact_without_centre_endpoint'
        else:
            status = 'no_explicit_track_contact'
        rows.append(dict(anchor=label, kind=kind, net=net, layer=layer,
                         centre_mm=list(centre), status=status,
                         nearest_endpoint_offset_mm=(
                             min(min(c['endpoint_offsets_mm']) for c in contacts)
                             if contacts else None),
                         contacts=contacts))
    middle = ('centre_on_trace_without_endpoint', 'copper_contact_without_centre_endpoint')
    pad_rows = [r for r in rows if r['kind'] == PAD]
    return dict(coordinate_tolerance_mm=tolerance,
                anchor_count=len(rows),
                pad_status_counts=dict(Counter(r['status'] for r in pad_rows)),
                via_status_counts=dict(Counter(
                    r['status'] for r in rows if r['kind'] == VIA)),
                pads_without_centre_endpoint=[r for r in pad_rows
                                              if r['status'] in middle],
                anchors=rows,
                scope='Measures same-net, same-layer track geometry against placed pad/via '
                      'centres: endpoints, centrelines and outline contact, at the '
                      'coordinate tolerance. Fills are invisible here (read '
                      'connection_findings for the fill-aware review); counts are '
                      'anchor/layer observations, not airwire counts or a DRC pass.')


def findings(report):
    """The finding rows (the middle two attachment states)."""
    return report['pads_without_centre_endpoint']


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
    pad_counts = report['pad_status_counts']
    print('Pad anchor states:', dict(pad_counts))
    print('Via anchor states:', dict(report['via_status_counts']))
    return 5 if report['pads_without_centre_endpoint'] else 0


if __name__ == '__main__':
    raise SystemExit(_cli())
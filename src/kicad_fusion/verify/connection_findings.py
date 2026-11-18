"""Connection findings: loose ends, suspicious pad attachments — review only.

Adopted from the predecessor repository's `connection_findings.py` (see
vendor/PROVENANCE.md), re-based onto `verify/copper.py`. The vocabulary:

- `junction_contact` — copper touches a via or another track away from any
  exact anchor. A connection-point or precision review, never a removable
  stub: `auto_delete_allowed=False` on every finding (the source's law).
- `missed_pad` — a loose track end near a same-net pad (within
  NEAR_PAD mm). A missed-connection hypothesis, explicitly not permission
  to delete or reconnect copper.
- `wire_stub` — a free end with no pad, via, junction or fill at that
  point. Review for obsolete copper versus an unfinished connection;
  automatic deletion is disabled.
- `pad_anchor` — copper overlaps a pad but no explicit track endpoint lands
  at its centre within the coordinate tolerance (the pad-anchor audit's
  middle state, with fill contact resolved here).

Findings are advisory review rows with id/bounds/references in the review
findings envelope; pad attachment rows describe every pad's measured state
(centred / off-centre contact / saved-plane contact / no explicit contact).
This is source-geometry review, not electrical connectivity: a fresh fill
is not proof of main-plane connectivity, and the native refill checks stay
authoritative.

Deltas from the source, deliberate: the saved EAGLE `contactref` rule (a
pad with no contact and no nearby end is only a finding when the source
netlist shows multiple contacts) is not portable to KiCad's netlist — pads
with `no_explicit_contact` are reported in the attachment rows, not as
findings; rotated-pad diagnostics are unnecessary (the reader composes all
rotations); fills come from the board's own refilled zones
(`verify/copper.py`), so `missing_fill_cache` becomes a parse refusal, not
a report row.
"""
import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from ..ir import sexpr
from .copper import WIRE, VIA, PAD, FILL, read_copper
from .pad_anchors import pad_polygon
from .endpoints import anchor_label

CENTER_TOLERANCE = 0.0001  # 0.1 um, the source's value
NEAR_PAD = 0.75            # the source's loose-end-to-pad search radius


def fills_of(objects):
    """(net, layer) -> unioned fill geometry (with holes), from FILL rows.

    The rings are constructed as KiCad writes them — the refilled rings of
    this repo's boards carry repeated and retraced vertices and are not
    strictly OGC-simple; the predecessor's measured reader built them as-is
    and `unary_union` over them matched the engine's connectivity exactly
    (docs/findings.md, the fill-island graph law). So validity is gated at
    the BOOLEAN (a union/distance that fails raises with the island
    named), not at the construct — an OGC refusal here would reject the
    repository's own board."""
    grouped = defaultdict(list)
    for obj in objects:
        if obj['kind'] == FILL:
            surface = Polygon(obj['points'],
                              holes=[ring for ring in obj['holes'] if ring])
            grouped[(obj['net'], obj['layer'])].append(surface)
    out = {}
    for key, polys in grouped.items():
        try:
            out[key] = unary_union(polys) if len(polys) > 1 else polys[0]
        except Exception as error:  # a boolean that cannot be computed
            raise ValueError(
                'the refilled-zone boolean for net/layer %r failed: %s' % (key, error))
    return out


def classify_pad(pad, wire_records, fill=None, tolerance=CENTER_TOLERANCE):
    """A pad's explicit-contact state as the source's `classify_pad` measured
    it: centred / off_centre_contact / saved_plane_contact / no_explicit_contact.
    `wire_records` is the layer's (index, obj, points, line, shape) 5-tuples."""
    centre = Point((pad['x'], pad['y']))
    shape = pad_polygon(pad)
    nearest = None
    error = None
    if wire_records:
        endpoints = [pt for record in wire_records for pt in record[2]]
        nearest = min(endpoints, key=lambda p: math.dist(p, (pad['x'], pad['y'])))
        error = math.dist(nearest, (pad['x'], pad['y']))
    contact = any(shape.distance(record[4]) <= 1e-9 for record in wire_records)
    plane = fill is not None and fill.intersects(shape)
    status = ('centred' if error is not None and error <= tolerance
              else 'off_centre_contact' if contact
              else 'saved_plane_contact' if plane
              else 'no_explicit_contact')
    return dict(status=status, centre_mm=[pad['x'], pad['y']],
                nearest_endpoint_mm=[nearest[0], nearest[1]] if nearest else None,
                endpoint_error_mm=error, copper_contact=contact,
                saved_plane_contact=plane)


def redundant_via_tail(wire_index, layer_wires, via_xy, radius):
    """Suppress a centred tail INTO this via when a separate centred EXIT
    wire exists at the same centre. The whole authored stroke (with its
    round cap) must fit inside the via pad envelope — the source's proof
    law; this edits no CAD."""
    source = next((row for row in layer_wires if row[0] == wire_index), None)
    if source is None:
        return None
    # records are (index, obj, points, line, shape); the shape is unused here
    index, wire_obj, points = source[:3]
    if not points:
        return None
    if min(math.dist(pt, via_xy) for pt in points) > CENTER_TOLERANCE:
        return None
    half_width = wire_obj['width'] / 2
    if max(math.dist(pt, via_xy) for pt in points) + half_width > radius + 1e-9:
        return None
    for other_index, other_obj, other_points, *_rest in layer_wires:
        if other_index == wire_index:
            continue
        if min(math.dist(pt, via_xy) for pt in other_points) <= CENTER_TOLERANCE \
                and max(math.dist(pt, via_xy) for pt in other_points) > radius + CENTER_TOLERANCE:
            return other_index
    return None


def analyze(objects, tolerance=CENTER_TOLERANCE):
    """The review over a copper object list. Returns findings + pad
    attachment rows, in the review findings envelope."""
    fills = fills_of(objects)
    findings = []
    anchor_rows = []
    suppressed = Counter()
    suppressed_contacts = []
    seen = set()
    counter = 0

    def add(kind, net, layer, points, refs, description, metrics, pad=None):
        nonlocal counter
        key = hashlib.sha256(json.dumps([kind, net, layer, points, refs],
                                        sort_keys=True).encode()).hexdigest()[:20]
        if key in seen:
            return
        seen.add(key)
        line = LineString(points) if len(points) > 1 else Point(points[0]).buffer(0.2)
        focus = line.buffer(0.6)
        if pad is not None:
            focus = focus.union(pad_polygon(pad).buffer(0.3))
        row = dict(
            id=kind + '-' + key, kind=kind, status='open', severity='review',
            advisory=True, references=sorted(set(refs)),
            side='bottom' if layer == 'B.Cu' else 'top',
            title=net + (f" · {pad['reference']}.{pad['name']}" if pad else ''),
            description=description,
            bounds=[focus.bounds[0], focus.bounds[1], focus.bounds[2], focus.bounds[3]],
            connection=dict(net=net, layer=layer, **metrics))
        findings.append(row)

    groups = defaultdict(list)
    for obj in objects:
        if obj['kind'] in (WIRE, VIA, PAD):
            groups[(obj['layer'], obj['net'])].append(obj)
    for (layer, net), group in groups.items():
        wires = [o for o in group if o['kind'] == WIRE]
        pad_rows = [o for o in group if o['kind'] == PAD]
        via_rows = [o for o in group if o['kind'] == VIA]
        wire_records = [(index, obj, [obj['start'], obj['end']], line,
                         line.buffer(obj['width'] / 2, 4))
                        for index, (obj) in enumerate(wires)
                        for line in [LineString([obj['start'], obj['end']])]]
        ends = {id(obj): [obj['start'], obj['end']] for obj in wires}
        fill = fills.get((net, layer))
        for index, obj, points, line, shape in wire_records:
            width = obj['width']
            for end_index, xy in enumerate(ends[id(obj)], 1):
                if any(math.dist(xy, other_point) <= tolerance
                       for other_obj in wires if other_obj is not obj
                       for other_point in ends[id(other_obj)]):
                    continue  # shared vertex: anchored junction, not a loose end
                point = Point(xy)
                if fill is not None and fill.distance(point) <= 1e-9:
                    suppressed['endpoint_on_saved_fill'] += 1
                    continue
                via_contacts = []
                for via in via_rows:
                    error = math.dist(xy, (via['x'], via['y']))
                    radius = (via['size'] or 0.0) / 2
                    if error <= radius + width / 2 + 1e-9:
                        via_contacts.append((via, error, radius))
                if via_contacts:
                    via, error, radius = min(via_contacts, key=lambda v: v[1])
                    if error <= tolerance:
                        suppressed['endpoint_at_via_precision'] += 1
                        continue
                    tail = redundant_via_tail(index, wire_records,
                                              (via['x'], via['y']), radius)
                    if tail is not None:
                        suppressed['redundant_centred_via_tail'] += 1
                        suppressed_contacts.append(dict(
                            reason='redundant_centred_via_tail', net=net, layer=layer,
                            endpoint_mm=list(xy), via_center_mm=[via['x'], via['y']],
                            offset_mm=error, via_radius_mm=radius, cad_changed=False))
                        continue
                    add('junction_contact', net, layer, [xy, (via['x'], via['y'])],
                        [], 'Track copper touches a via away from its centre. Preserve '
                        'and inspect this attachment; do not delete it as a stub.',
                        dict(offset_mm=error, contact_type='via',
                             auto_delete_allowed=False))
                    continue
                track_contacts = []
                for other_index, other_obj, other_points, other_line, other_shape in wire_records:
                    if other_index == index:
                        continue
                    reach = other_obj['width'] / 2 + width / 2 + 1e-9
                    if point.distance(other_line) <= reach:
                        projection = other_line.interpolate(other_line.project(point))
                        track_contacts.append(((projection.x, projection.y),
                                               point.distance(projection), other_obj))
                if track_contacts:
                    xy_target, error, other_obj = min(track_contacts, key=lambda r: r[1])
                    add('junction_contact', net, layer, [xy, xy_target], [],
                        'Track copper touches another track without an explicit '
                        'shared centreline vertex. This is a connection-point or '
                        'precision review, not a removable stub.',
                        dict(offset_mm=error, contact_type='track',
                             precision_only=error <= tolerance,
                             auto_delete_allowed=False))
                    continue
                same_pads = pad_rows
                nearest = min(same_pads, key=lambda p: math.dist(xy, (p['x'], p['y']))) \
                    if same_pads else None
                # The source's anchor skip is STRUCTURAL: an end AT the pad's
                # centre node is anchored; an end merely inside or near the
                # outline still reviews (their missed_pad law — copper overlap
                # is not proof the pad is hit).
                if nearest is not None \
                        and math.dist(xy, (nearest['x'], nearest['y'])) <= tolerance:
                    continue
                gap = pad_polygon(nearest).distance(point) if nearest is not None else None
                if nearest is not None and gap <= NEAR_PAD:
                    add('missed_pad', net, layer, [xy, (nearest['x'], nearest['y'])],
                        [nearest['reference']],
                        'Loose track end near a same-net pad. This may be a missed '
                        'connection, not redundant copper. Intent and native '
                        'connectivity must be checked before reconnecting or deleting.',
                        dict(pad_gap_mm=gap, offset_mm=math.dist(xy, (nearest['x'], nearest['y'])),
                             auto_delete_allowed=False), nearest)
                else:
                    other_end = points[1] if end_index == 1 else points[0]
                    add('wire_stub', net, layer, [xy, other_end], [],
                        'Explicit track has a free end with no pad, via, authored '
                        'junction or saved fill at that point. Review for obsolete '
                        'copper versus an unfinished connection; automatic deletion '
                        'is disabled.',
                        dict(segment_length_mm=line.length, auto_delete_allowed=False))
        for pad in pad_rows:
            row = classify_pad(pad, wire_records, fill, tolerance=tolerance)
            row.update(reference=pad['reference'], pad=pad['name'], net=net, layer=layer)
            anchor_rows.append(row)
            if row['status'] == 'off_centre_contact':
                add('pad_anchor', net, layer,
                    [(pad['x'], pad['y']), tuple(row['nearest_endpoint_mm'])],
                    [pad['reference']],
                    'Copper overlaps this pad, but no explicit track endpoint lands '
                    'at its transformed centre within 0.1 µm. This is a '
                    'connection-point review, not proof of an electrical open.',
                    dict(offset_mm=row['endpoint_error_mm'],
                         tolerance_mm=tolerance, copper_contact=True), pad)
    return dict(schema_version=1, findings=findings, pad_attachments=anchor_rows,
                counts=dict(Counter(f['kind'] for f in findings)),
                suppressed=dict(suppressed), suppressed_contacts=suppressed_contacts,
                coordinate_tolerance_mm=tolerance, near_pad_search_mm=NEAR_PAD,
                scope='Source-geometry review only. Saved fill contact is not proof of '
                      'main-plane connectivity; native refill checks remain '
                      'authoritative. Off-centre and near-pad findings must not be '
                      'automatically deleted.')


def findings(report):
    return report['findings']


def _cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('board', type=Path)
    parser.add_argument('--tolerance', type=float, default=CENTER_TOLERANCE)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    report = analyze(read_copper(args.board), tolerance=args.tolerance)
    report.update(source=str(args.board),
                  source_sha256=hashlib.sha256(args.board.read_bytes()).hexdigest())
    text = json.dumps(report, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(text, encoding='utf-8')
    else:
        print(text)
    print('Connection review:', dict(report['counts']),
          '; review findings, not a connectivity/DRC result')
    return 5 if report['findings'] else 0


if __name__ == '__main__':
    raise SystemExit(_cli())
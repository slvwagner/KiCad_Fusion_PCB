"""Filled net groups: the terminal groups from explicit copper PLUS saved fills.

Adopted from the predecessor repository's ``filled_connectivity.py`` (see
``vendor/PROVENANCE.md``); the reconciliation idea ("credit ours + their
law", the 2026-11-01 adoption list): our campaign's GND island joins were
measured by hand — this port turns the same mechanism into a maintained
read-only instrument over :meth:`verify.copper` and the fills artifact
(``verify/fills.export`` format: net/layer/outline/holes).

The vocabulary, faithful:

- a GROUP is a set of same-net copper/fill shapes joined by direct touch
  (2 µm, the source's measured touch tolerance) within one layer, plus
  cross-layer unification where a physical object spans layers: a through
  pad is one object at every face it reaches, and a via's two projected
  rows are one via (the reader projects vias once per layer — its measured
  law);
- a group is ranked by (pad count, member count); the group holding the
  net's pads is the terminal group;
- a group WITHOUT any pad member is an UNSTITCHED group: a candidate
  ground island (the sibling's plane-island repair law) — it names its
  position and area, never auto-places a via: the stitch decision belongs
  to the planner and the reviewer.

Electrical connectivity proof stays with the engine (BuildConnectivity /
DRC): touching saved fills is EVIDENCE of a join, not a substitute for the
engine's own verdict — the fill-island graph law (docs/findings.md).
"""
import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree

from ..ir import sexpr
from .copper import WIRE, VIA, PAD, FILL, copper
from .pad_anchors import pad_polygon

TOUCH_TOL = 2e-6


def rows_of(objects):
    """Copper rows carrying their shapes (the planner's own build)."""
    out = []
    for o in objects:
        if o['kind'] == WIRE:
            shape = LineString([o['start'], o['end']]).buffer(o['width'] / 2, 4)
        elif o['kind'] == VIA:
            shape = Point(o['x'], o['y']).buffer(o['size'] / 2, 24)
        elif o['kind'] == PAD:
            shape = pad_polygon(o)
        else:
            shape = Polygon(o['points'], holes=[h for h in o['holes'] if h])
        row = dict(o)
        row['shape'] = shape
        out.append(row)
    return out


def fills_of(fills_path):
    """The fills artifact's islands as group rows."""
    rows = []
    data = json.loads(Path(fills_path).read_text(encoding='utf-8'))
    islands = data.get('islands', data if isinstance(data, list) else [])
    for i, island in enumerate(islands):
        rows.append(dict(kind=FILL, net=island['net'], layer=island['layer'],
                         shape=Polygon(island['outline'],
                                       holes=[h for h in island.get('holes', []) if h]),
                         label='%s:fill%d' % (island['net'], i)))
    return rows


def _spans_all_copper(row):
    return row['kind'] == PAD and '*.Cu' in row.get('layers', [])


def groups(board_path=None, fills_path=None, *, objects=None, fills=None):
    """The board's copper + saved fills, partitioned per net into terminal
    groups (pass either a board path or prebuilt objects).  Unrouted or
    partial boards work the same: the groups simply say so."""
    objects = objects if objects is not None else copper(
        sexpr.parse(Path(board_path).read_text(encoding='utf-8')))
    if fills is None and fills_path is not None:
        if any(o['kind'] == FILL for o in objects):
            # two pour truths is the failure class this family exists to
            # catch: the board's own saved fills and the artifact must
            # never both be believed at once
            raise ValueError('the board already carries saved fill polygons;'
                             ' pass `fills`, not a fills artifact path')
        fills = fills_of(fills_path)
    obs = rows_of(objects) + (fills if fills is not None else [])
    by_net = defaultdict(list)
    for o in obs:
        by_net[o['net']].append(o)
    out = {}
    for net, rows in sorted(by_net.items()):
        parent = list(range(len(rows)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def union(i, j):
            parent[find(i)] = find(j)

        same_net = rows
        for layer in {o['layer'] for o in rows}:
            indices = [i for i, o in enumerate(same_net)
                       if o['layer'] == layer or _spans_all_copper(o)]
            if len(indices) < 2:
                continue
            tree = STRtree([same_net[i]['shape'] for i in indices])
            for i in indices:
                for j in tree.query(same_net[i]['shape'].buffer(TOUCH_TOL)):
                    k = indices[j]
                    if same_net[i]['shape'].distance(same_net[k]['shape']) <= TOUCH_TOL:
                        union(i, k)
        seen = {}
        for i, o in enumerate(rows):
            if o['kind'] not in (VIA, PAD):
                continue
            # a physical object that reaches several faces is ONE member:
            # the reader projects a via once per layer and a *.Cu pad spans
            # the stack -- unify those projections into one group member
            key = (('via', round(o['x'], 4), round(o['y'], 4))
                   if o['kind'] == VIA else
                   (o['reference'], o['name']))
            if key in seen:
                union(i, seen[key])
            seen[key] = i
        grouped = defaultdict(list)
        for i, o in enumerate(rows):
            grouped[find(i)].append(o)
        out[net] = sorted(grouped.values(),
                          key=lambda g: (sum(o['kind'] == PAD for o in g), len(g)),
                          reverse=True)
    return out


def unstitched(board_path=None, fills_path=None, *, nets=None, net_groups=None):
    """Groups with no pad member: candidate islands for the stitch decision.

    Position = the fill group's hull centroid; area for scale.  Reporting
    only — the stitch itself is the planner's and the reviewer's call
    (the plane-island repair law)."""
    net_groups = net_groups if net_groups is not None else \
        groups(board_path, fills_path)
    out = []
    for net, gs in sorted(net_groups.items()):
        if nets is not None and net not in nets:
            continue
        for g in gs:
            if any(o['kind'] == PAD for o in g):
                continue
            from shapely.ops import unary_union
            hull = unary_union([o['shape'] for o in g]).convex_hull
            out.append({'net': net, 'members': len(g),
                        'position_mm': [round(hull.centroid.x, 4),
                                        round(hull.centroid.y, 4)],
                        'area_mm2': round(hull.area, 4)})
    return out


def source_connectivity(board_path=None, fills_path=None, *, net, source_pad, net_groups=None):
    """Locate every copper group relative to an explicitly named source pad.

    Unlike ``unstitched``, this includes floating groups that contain pads.
    Filled polygons are real conductive members; no local via is required for
    a pad already in the source-connected group. Separate same-net polygons
    are not connected merely because their zone/net names match. Read-only;
    fresh native refill and DRC remain the electrical referee.
    """
    mapping=net_groups if net_groups is not None else groups(board_path,fills_path)
    gs=mapping.get(net,[])
    label=lambda row:row['reference']+'.'+str(row['name'])
    roots=[i for i,g in enumerate(gs) if any(o['kind']==PAD and label(o)==source_pad for o in g)]
    if len(roots)!=1:raise ValueError('Source pad must identify exactly one copper group on the requested net')
    connected=[];disconnected=[];rows=[]
    for i,g in enumerate(gs):
        pads=sorted({label(o) for o in g if o['kind']==PAD})
        fills=[]
        for o in g:
            if o['kind']!=FILL:continue
            shape=o['shape']
            fills.append(dict(layer=o['layer'],area_mm2=round(shape.area,6),
                bounds_mm=list(shape.bounds),outline_mm=[list(p) for p in shape.exterior.coords],
                holes_mm=[[list(p) for p in ring.coords] for ring in shape.interiors]))
        is_connected=i==roots[0]
        (connected if is_connected else disconnected).extend(pads)
        rows.append(dict(group=i,connected_to_source=is_connected,pads=pads,
            layers=sorted({o['layer'] for o in g}),fill_islands=fills,
            via_count=len({(o['x'],o['y']) for o in g if o['kind']==VIA})))
    return dict(net=net,source_pad=source_pad,groups=rows,
        connected_pads=sorted(connected),disconnected_pads=sorted(disconnected),
        disconnected_groups=[r['group'] for r in rows if not r['connected_to_source']],
        native_verification='not_verified',
        scope='Saved-fill copper connectivity evidence; fresh native refill/DRC required. No vias proposed or added.')


def _cli():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('board', type=Path)
    ap.add_argument('--fills', type=Path,
                    help='fills artifact for a board without embedded fills; otherwise use saved board fills')
    ap.add_argument('--net', action='append',
                    help='limit the unstitched report to named nets')
    ap.add_argument('--source-pad', help='report connectivity to REF.PAD; requires exactly one --net')
    args = ap.parse_args()
    if args.source_pad and len(args.net or [])!=1:ap.error('--source-pad requires exactly one --net')
    groups_map = groups(args.board, args.fills)
    summary = {net: [{"pad_group": any(o['kind'] == PAD for o in g),
                      "sizes": len(g)} for g in gs]
               for net, gs in sorted(groups_map.items())}
    report={'schema_version': 1,
                      'board_sha256': hashlib.sha256(
                          args.board.read_bytes()).hexdigest(),
                      'fills_sha256': hashlib.sha256(
                          args.fills.read_bytes()).hexdigest() if args.fills else None,
                      'groups': summary,
                      'unstitched': unstitched(net_groups=groups_map,
                                               nets=set(args.net) if args.net else None),
                      }
    if args.source_pad:
        report['source_connectivity']=source_connectivity(net=args.net[0],source_pad=args.source_pad,net_groups=groups_map)
    print(json.dumps(report, indent=2) + '\n')
    if args.source_pad:return 5 if report['source_connectivity']['disconnected_groups'] else 6
    return 0


if __name__ == '__main__':
    raise SystemExit(_cli())

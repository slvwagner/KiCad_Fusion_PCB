"""Per-ball exterior access: does each package pad's copper leave the package?

A connected ball whose copper never exits the package outline is unreachable
by any later stage -- the routing lesson behind the per-ball gate (see
``skills/bga-fanout/references/verified-escape-strategy.md``).  The model is
nodes joined where their copper *actually meets*:

- two tracks on a net touch anywhere along a segment, not only at endpoints
  -- endpoint-only counting is the join the source missed first
- a via counts at its centre on every layer it spans
- a pad counts by its real rotated shape, never its bounding box
- a zone fill joins as *its outline vertices*: the fill itself has no
  position, and counting "the zone" as outside was the construction that made
  every ball look connected -- the witness must be a real point

A pad 'has access' when its connected component holds a witness point outside
the package's courtyard box on the pad's own net.  A pad whose net carries no
copper beyond itself is reported 'single' -- isolated, not trapped.

Access is a property of the board as parsed; it never edits anything.
"""

import math
from dataclasses import dataclass

from ..ir.sexpr import child, children, parse
from pathlib import Path

from .maze import BoardModel, _dist_to_pad, _inside_poly, _seg_point, _seg_seg

__all__ = ['access_map', 'Access']


@dataclass(frozen=True)
class Access:
    """One pad's verdict: 'access' | 'trapped' | 'single', plus the witness."""
    label: str
    net: str
    state: str
    witness: tuple = None   # the exterior point that proves 'access'


class _UnionFind:
    def __init__(self):
        self.parent = {}

    def find(self, x):
        root = x
        while self.parent.setdefault(root, root) != root:
            root = self.parent[root]
        while self.parent[x] != root:
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb, key=repr)] = min(ra, rb, key=repr)


def _track_obj(track, index):
    return ('track', index)


def _via_obj(via, index):
    return ('via', index)


def _pad_obj(pad, index):
    return ('pad', index)


def _zone_obj(fill, index, ring):
    return ('zone', index, ring)


def _build_graph(model):
    """Union every same-net contact the copper actually makes."""
    uf = _UnionFind()
    tracks = model.tracks
    vias = model.vias
    pads = model.pads
    fills = []
    for fill in model.fills:
        for ring, poly in enumerate(fill.polygons):
            fills.append((_zone_obj(fill, len(fills), ring), fill, poly))

    def same_net(a, b):
        return a and a == b

    ti = list(enumerate(tracks))
    vi = list(enumerate(vias))
    pi = list(enumerate(pads))

    # track <-> track: any contact along both segments (the T-junction)
    for (i, ta), (j, tb) in ((a, b) for a in ti for b in ti if a[0] < b[0]):
        if ta.layer != tb.layer or not same_net(ta.net, tb.net):
            continue
        if _seg_seg(ta.a, ta.b, tb.a, tb.b) <= \
                ta.width / 2 + tb.width / 2 + 1e-6:
            uf.union(_track_obj(ta, i), _track_obj(tb, j))
    # via <-> track: the track crosses the via's copper
    for (i, via) in vi:
        for (j, track) in ti:
            if track.layer not in ('F.Cu', 'B.Cu') and track.layer not in \
                    model.layers or not same_net(via.net, track.net):
                continue
            if _seg_point(track.a, track.b, (via.x, via.y)) <= \
                    via.radius + track.width / 2 + 1e-6:
                uf.union(_via_obj(via, i), _track_obj(track, j))
    # via <-> via, via <-> pad
    for (i, va), (j, vb) in ((a, b) for a in vi for b in vi if a[0] < b[0]):
        if same_net(va.net, vb.net) and \
                math.hypot(va.x - vb.x, va.y - vb.y) <= \
                va.radius + vb.radius + 1e-6:
            uf.union(_via_obj(va, i), _via_obj(vb, j))
    for (i, via) in vi:
        for (j, pad) in pi:
            if same_net(via.net, pad.net) and _dist_to_pad((via.x, via.y), pad) \
                    <= via.radius + 1e-6:
                uf.union(_via_obj(via, i), _pad_obj(pad, j))
    # pad <-> track: endpoint inside, or the segment crosses the pad's land
    for (i, pad) in pi:
        for (j, track) in ti:
            if track.layer not in pad.layers or not same_net(pad.net, track.net):
                continue
            if _seg_track_pad(track, pad):
                uf.union(_pad_obj(pad, i), _track_obj(track, j))
    # everything <-> zone fills: the pour joins what it touches
    for handle, fill, poly in fills:
        for (i, track) in ti:
            if track.layer != fill.layer or not same_net(fill.net, track.net):
                continue
            if _seg_touches_poly(track.a, track.b, poly, track.width / 2):
                uf.union(handle, _track_obj(track, i))
        for (i, via) in vi:
            if fill.layer not in model.layers or not same_net(fill.net,
                                                              via.net):
                continue
            if _point_touches_poly((via.x, via.y), poly, via.radius):
                uf.union(handle, _via_obj(via, i))
        for (i, pad) in pi:
            if fill.layer not in pad.layers or not same_net(fill.net, pad.net):
                continue
            if _point_touches_poly((pad.x, pad.y), poly, 0.0) or any(
                    _point_touches_poly(corner, poly, 0.0)
                    for corner in _pad_corners(pad)):
                uf.union(handle, _pad_obj(pad, i))
    return uf, tracks, vias, pads, fills


def _seg_track_pad(track, pad):
    half = track.width / 2
    if _dist_to_pad(track.a, pad) <= half + 1e-6 or \
            _dist_to_pad(track.b, pad) <= half + 1e-6:
        return True
    return _seg_crosses_pad(track.a, track.b, pad, half)


def _seg_crosses_pad(a, b, pad, margin):
    from .maze import _seg_to_pad
    return _seg_to_pad(a, b, pad) <= margin + 1e-6


def _pad_corners(pad):
    hx, hy = pad.size_x / 2, pad.size_y / 2
    rad = math.radians(pad.rot)
    c, s = math.cos(rad), math.sin(rad)
    # y-down, the inverse of maze._unrotate (the frame _dist_to_pad measures in)
    return [(pad.x + dx * c + dy * s, pad.y - dx * s + dy * c)
            for dx, dy in ((hx, hy), (hx, -hy), (-hx, -hy), (-hx, hy))]


def _seg_touches_poly(a, b, poly, margin):
    if _inside_poly(a, poly) or _inside_poly(b, poly):
        return True
    n = len(poly)
    for i in range(n):
        if _seg_seg(a, b, poly[i], poly[(i + 1) % n]) <= margin + 1e-6:
            return True
    return False


def _point_touches_poly(p, poly, margin):
    if _inside_poly(p, poly):
        return True
    n = len(poly)
    return any(_seg_point(poly[i], poly[(i + 1) % n], p) <= margin + 1e-6
               for i in range(n))


def _witnesses(model, component, tracks, vias, fills):
    """Real exterior points of a connected component: vertices, via centres,
    zone outline vertices -- never the zone as a whole."""
    points = []
    for handle in component:
        kind = handle[0]
        if kind == 'track':
            track = tracks[handle[1]]
            points.append(track.a)
            points.append(track.b)
        elif kind == 'via':
            via = vias[handle[1]]
            points.append((via.x, via.y))
        elif kind == 'zone':
            _, fill, poly = fills[handle[1]]
            points.extend(poly)
    return points


def access_map(root):
    """Map every package pad: 'access', 'trapped' or 'single'.

    ``root`` is a parsed board tree (or a path).  Returns
    ``{reference: {pad_label: Access}}``.  A footprint with no courtyard box
    uses its own pads' extent, with pad centres excluded as witnesses -- a pad
    cannot witness its own escape.
    """
    if isinstance(root, (str, Path)):
        root = parse(Path(root).read_text(encoding='utf-8'))
    model = BoardModel(root, _dummy_profiles())
    uf, tracks, vias, pads, fills = _build_graph(model)

    by_ref = {}
    for index, pad in enumerate(pads):
        if '.' not in pad.label:
            continue
        ref = pad.label.rsplit('.', 1)[0]
        by_ref.setdefault(ref, []).append((index, pad))

    result = {}
    for ref, own in by_ref.items():
        box = model.packages.get(ref)
        verdict = {}
        for index, pad in own:
            root_id = uf.find(_pad_obj(pad, index))
            component = [handle for handle in uf.parent
                         if uf.find(handle) == root_id]
            others = [h for h in component if h != _pad_obj(pad, index)]
            if not others and not pad.net:
                verdict[pad.label] = Access(pad.label, pad.net, 'single')
                continue
            points = [point for point in
                      _witnesses(model, others, tracks, vias, fills)]
            witness = None
            if box is not None and points:
                x0, y0, x1, y1 = box
                outside = [p for p in points
                           if p[0] < x0 - 1e-6 or p[0] > x1 + 1e-6 or
                           p[1] < y0 - 1e-6 or p[1] > y1 + 1e-6]
                witness = outside[0] if outside else None
            elif points:
                witness = points[0]
            state = 'access' if witness is not None else \
                ('trapped' if others else 'single')
            verdict[pad.label] = Access(pad.label, pad.net, state, witness)
        result[ref] = verdict
    return result


def _dummy_profiles():
    """Access joins copper by contact; the rules only frame the geometry."""
    from .maze import Profile
    return {'Default': Profile(track_width=0.125, clearance=0.125,
                               hole_clearance=0.125, drill_clearance=0.125,
                               via_drill=0.4, via_diameter=0.8)}

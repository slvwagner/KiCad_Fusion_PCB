"""Short-link maze routing over a sexpr board, judged by the engine.

Scope, stated honestly (corrected 2026-11-01): this is a SHORT-LINK search
-- the BGA escape and single-link problem it was built for, where one route
covers a few tens of cells between two endpoints already nearby.  It is NOT
the general board router; for a board-wide open worklist the package's
general path is Freerouting (``autoroute/freerouting.py``: DSN out, session
in, with :mod:`autoroute.boards`' measured export/verify gates), with this
maze kept for escape-shaped links and local repairs between explicit
copper.  Measured in the cartridge campaign: three same-layer F-stub links
the maze either never seeded in truth (the runner mislabelled the DRC
items' layers) or routed at grid-lattice cost where Freerouting's own
search would have closed the whole worklist in one pass.

Re-implementation of a project router (ported under ``vendor/PROVENANCE.md``):
the routing profile, layers, keepouts and terminal pairs are parameters, and
the geometry is standard-library only -- the package's no-numpy/no-shapely
rule is load-bearing (Freerouting carries the bulk; this stays for the
short-link class).  The hardening lessons the source earned in real runs
are constructions here, each named in place:

- pads are true-rotation rounded rectangles (corner radius honoured), never
  axis-aligned boxes -- the corridor between four round lands is wider than
  the bounding boxes claim
- hole clearance applies only where the pad is actually drilled
- a same-net via still keeps clearance to a same-net SMD pad -- a shared net
  is not a spacing licence
- intersections are strict sign-change crossings; collinear neighbours are not
  a crossing
- a route is anchored to the real terminal centre by a stub, never left one
  cell away; endpoints get an anchor box of choices, not one exact cell
- the search grid's origin is anchored on the terminal's own lattice, so a
  fine channel between pads cannot fall between cells
- densest endpoint first, so long runs do not fill the space a dense cluster
  needs
- a via rejected at its transition cell relocates to the nearest legal
  lattice position (ring search, both legs re-checked exactly) before the
  route is refused: track-clear cells near an SMD land are common, and the
  raster alone cannot see one cell away (measured: 81% of a 0.7 mm lattice
  is legal via space while every transition attempt died)
- zones are never obstacles: explicit copper is the only geometry the search
  respects, and refilling is the engine's job after acceptance
- every accepted candidate is re-checked exactly against full-precision
  copper, and a route that does not lower the engine's unconnected count is
  removed again (:func:`repair`)

Scale honesty: the raster is correctness-first and lazy (cells are tested on
demand against a bucket index), but there is no numpy-style bulk sharding, so
very large boards want windowed calls -- that is a stated limit, not a hidden
one.
"""

import heapq
import json
import math
import shutil
import tempfile
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path

from ..ir.sexpr import Node, child, children, dumps, parse
from . import AutorouteError

__all__ = ['Profile', 'Terminal', 'BoardModel', 'Route', 'connect',
           'density_order', 'repair']

_EPS = 1e-5  # comparisons are strict inside this margin; KiCad measures 4 decimals


# --------------------------------------------------------------------------
# geometry: exact, stdlib, and honest about what a shape is

def _seg_point(a, b, p):
    """Distance from point ``p`` to segment ``ab``."""
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 < 1e-24:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def _orientation(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _crosses(a, b, c, d):
    """Strict sign-change crossing: proper intersection only.

    Collinear neighbours touching a line are not a crossing -- the source
    taught that a strict sign test is the difference between "disjoint
    parallels" and "crossed", and an endpoint-only test misses real ones.
    """
    o1 = _orientation(a, b, c)
    o2 = _orientation(a, b, d)
    o3 = _orientation(c, d, a)
    o4 = _orientation(c, d, b)
    return (o1 * o2 < -1e-24) and (o3 * o4 < -1e-24)


def _seg_seg(a, b, c, d):
    """Minimum distance between segments ``ab`` and ``cd``."""
    if _crosses(a, b, c, d):
        return 0.0
    return min(_seg_point(a, b, c), _seg_point(a, b, d),
               _seg_point(c, d, a), _seg_point(c, d, b))


def _inside_poly(p, poly):
    """Even-odd point-in-polygon test."""
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > p[1]) != (yj > p[1]) and \
                p[0] < (xj - xi) * (p[1] - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _seg_poly(a, b, poly):
    """Minimum distance from segment ``ab`` to polygon ``poly``'s boundary,
    or 0 when the segment enters it."""
    if _inside_poly(a, poly) or _inside_poly(b, poly):
        return 0.0
    n = len(poly)
    best = math.inf
    for i in range(n):
        c, d = poly[i], poly[(i + 1) % n]
        if _crosses(a, b, c, d):
            return 0.0
        best = min(best, _seg_seg(a, b, c, d))
    return best


def _point_poly_dist(p, poly):
    if _inside_poly(p, poly):
        return 0.0
    n = len(poly)
    return min(_seg_point(poly[i], poly[(i + 1) % n], p) for i in range(n))


def _rect_dist_point(p, hx, hy):
    """Distance from point to an axis-aligned filled rect centred at origin."""
    dx = abs(p[0]) - hx
    dy = abs(p[1]) - hy
    outside = math.hypot(max(dx, 0.0), max(dy, 0.0))
    return outside if outside > 0 else max(dx, dy)


def _rr_dist_point(p, hx, hy, r):
    """Distance from a point to a rounded rect centred at origin.

    Exact by construction: the rounded rect is the inner rect (shrunk by the
    corner radius) dilated by the radius -- a bounding box under-measures the
    corners and a round pad's corner is the only place the escape corridor is
    real (the source measured 0.366 mm where a box model claimed 0.283).
    """
    r = min(r, hx, hy)
    return max(_rect_dist_point(p, hx - r, hy - r) - r, 0.0)


def _seg_rect_dist(a, b, hx, hy):
    """Segment to filled axis-aligned rect centred at origin."""
    if _rect_dist_point(a, hx, hy) <= 0 or _rect_dist_point(b, hx, hy) <= 0:
        return 0.0
    corners = [(hx, hy), (hx, -hy), (-hx, -hy), (-hx, hy)]
    best = math.inf
    for i in range(4):
        if _crosses(a, b, corners[i], corners[(i + 1) % 4]):
            return 0.0
        best = min(best, _seg_seg(a, b, corners[i], corners[(i + 1) % 4]))
    return best


def _rr_dist_seg(a, b, hx, hy, r):
    r = min(r, hx, hy)
    return max(_seg_rect_dist(a, b, hx - r, hy - r) - r, 0.0)


def _unrotate(dx, dy, degrees):
    """World delta -> pad-local frame.  The frame is the exact one the host
    geometry uses; a mirrored frame under-measures the far side of a rotated
    pad (the source measured its own 0.374 against the engine's 0.3028 and
    fixed the sign -- the wrong mirror is how a legal via read as clean)."""
    rad = math.radians(degrees)
    c, s = math.cos(rad), math.sin(rad)
    return (dx * c - dy * s, dy * c + dx * s)


def _dist_to_pad(p, pad):
    dx, dy = _unrotate(p[0] - pad.x, p[1] - pad.y, pad.rot)
    hx, hy = pad.size_x / 2, pad.size_y / 2
    if pad.shape == 'circle' or pad.shape == 'oval' and abs(hx - hy) < _EPS:
        return max(math.hypot(dx, dy) - hx, 0.0)
    if pad.shape == 'oval':
        if hx > hy:
            return _seg_point((dy * 0 + -(hx - hy), 0.0), (hx - hy, 0.0),
                              (dx, dy)) - hy
        return _seg_point((0.0, -(hy - hx)), (0.0, hy - hx), (dx, dy)) - hx
    if pad.shape == 'roundrect' or pad.rratio:
        return _rr_dist_point((dx, dy), hx, hy,
                              (pad.rratio or 0.25) * min(hx, hy) * 2)
    # rect and everything else: exact sharp rectangle
    return max(_rect_dist_point((dx, dy), hx, hy), 0.0)


def _seg_to_pad(a, b, pad):
    if _dist_to_pad(a, pad) <= 0 or _dist_to_pad(b, pad) <= 0:
        return 0.0
    # sample-free distance: rotate the segment once, then exact primitives
    a2 = _unrotate(a[0] - pad.x, a[1] - pad.y, pad.rot)
    b2 = _unrotate(b[0] - pad.x, b[1] - pad.y, pad.rot)
    hx, hy = pad.size_x / 2, pad.size_y / 2
    if pad.shape == 'circle':
        return max(_seg_point(a2, b2, (0.0, 0.0)) - hx, 0.0)
    if pad.shape == 'oval':
        if hx > hy:
            axis_a, axis_b = (-(hx - hy), 0.0), (hx - hy, 0.0)
        else:
            axis_a, axis_b = (0.0, -(hy - hx)), (0.0, hy - hx)
        return max(_seg_seg(a2, b2, axis_a, axis_b) - min(hx, hy), 0.0)
    if pad.shape == 'roundrect' or pad.rratio:
        return _rr_dist_seg(a2, b2, hx, hy,
                            (pad.rratio or 0.25) * min(hx, hy) * 2)
    return max(_seg_rect_dist(a2, b2, hx, hy), 0.0)


# --------------------------------------------------------------------------
# model: the board, its copper, its rules -- everything a parameter

@dataclass(frozen=True)
class Profile:
    """The rules a net is routed and judged by.

    Every number is millimetres and every one is a parameter: a class with a
    finer floor is a second entry, not a branch in the code.  ``via_cost_multi``
    prices a layer change in grid steps (the source's 12x kept vias rare until
    they were worth it); ``same_net_smd_via`` is the census rule -- a via keeps
    its clearance to a same-net SMD pad too.
    """
    track_width: float
    clearance: float
    hole_clearance: float
    drill_clearance: float
    via_drill: float
    via_diameter: float
    via_cost_multi: float = 12.0
    same_net_smd_via: float = None   # default: clearance
    edge_clearance: float = None     # copper to board edge; default: clearance
    grid_step: float = 0.1
    anchor_box: float = 0.25

    def __post_init__(self):
        for name in ('track_width', 'clearance', 'hole_clearance',
                     'drill_clearance', 'via_drill', 'via_diameter',
                     'grid_step', 'anchor_box'):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or not math.isfinite(value) \
                    or value < 0:
                raise ValueError(f'profile {name} must be a finite positive '
                                 f'number, got {value!r}')
        if self.track_width <= 0 or self.grid_step <= 0:
            raise ValueError('track width and grid step must be positive')
        if self.via_drill > 0 and self.via_diameter < self.via_drill:
            raise ValueError('via diameter smaller than its drill')


def drill_radius(drill):
    """The radius a pad's ``(drill ...)`` keeps clear: ``(drill D)`` -> D/2; an oval
    ``(drill oval W H)`` -> max(W, H)/2, conservative; no drill -> 0."""
    if drill is None:
        return 0.0
    sizes = []
    for token in drill[1:]:
        if isinstance(token, list):
            continue                       # (offset x y)
        try:
            sizes.append(float(token))
        except (TypeError, ValueError):
            continue                       # the word 'oval'
    return max(sizes) / 2 if sizes else 0.0


@dataclass(frozen=True)
class Pad:
    net: str
    layers: frozenset
    x: float
    y: float
    size_x: float
    size_y: float
    rot: float
    shape: str          # rect | roundrect | circle | oval
    rratio: float
    drill_r: float      # 0 for SMD -- hole clearance only where drilled
    label: str = ''


@dataclass(frozen=True)
class Track:
    net: str
    layer: str
    a: tuple
    b: tuple
    width: float


@dataclass(frozen=True)
class Via:
    net: str
    x: float
    y: float
    radius: float
    drill_r: float


@dataclass(frozen=True)
class Fill:
    net: str
    layer: str
    polygons: tuple     # tuple of polygon rings; copper evidence, not obstacle


@dataclass(frozen=True)
class Keepout:
    layers: frozenset
    polygons: tuple
    no_tracks: bool
    no_vias: bool


@dataclass(frozen=True)
class Terminal:
    """One end of a pair: real copper whose centre the route must reach."""
    x: float
    y: float
    layer: str
    pad: Pad = None     # the pad it anchors to, when there is one
    radius: float = 0.0 # a bare point needs clearance room around it too


@dataclass
class Route:
    """One accepted candidate: per-layer polylines plus via positions."""
    paths: list         # [(layer, [(x, y), ...])]
    vias: list          # [(x, y)]


def _num(node, tag, index=1, default=0.0):
    found = child(node, tag)
    if found is None or len(found) <= index:
        return default
    try:
        return float(found[index])
    except (TypeError, ValueError):
        return default


def _layer_set(node):
    found = child(node, 'layers')
    return frozenset(str(a) for a in found[1:] if found is not None
                     for a in found[1:])


def _net_ref(node, nets):
    """The net name a ``(net ...)`` node points at.

    KiCad normally references nets by code -- ``(net 7 "GND")`` in pads,
    ``(net 7)`` on copper -- with the name in the board's net table.  Converted
    boards (the E: trial's, produced through a foreign-tool import) write the
    name inline instead: ``(net "GND")``.  Both are a net; refusing the second
    would refuse real copper, so both are read here.
    """
    if node is None or len(node) < 2:
        return ''
    try:
        return nets.get(int(node[1]), '')
    except (TypeError, ValueError):
        return str(node[1]).strip('"')


class BoardModel:
    """A parsed ``.kicad_pcb``: copper, outline, keepouts and rules for search.

    Nets are classed through ``class_of`` (default class ``'Default'``); a
    class name with no :class:`Profile` is a refusal, not a guess.  The model
    is immutable from the caller's side: candidates are accumulated and only
    materialized by :meth:`write_route`.
    """

    def __init__(self, root, profiles, class_of=None, zones_are_obstacles=False):
        if root.tag != 'kicad_pcb':
            raise AutorouteError(f'not a KiCad board: root is <{root.tag}>')
        self.root = root
        self.profiles = dict(profiles)
        self.class_of = dict(class_of or {})
        for cls in set(self.class_of.values()):
            if cls not in self.profiles:
                raise AutorouteError(f'netclass {cls!r} has no profile')
        if 'Default' not in self.profiles:
            raise AutorouteError("no 'Default' profile")
        self.zone_obstacles = bool(zones_are_obstacles)

        # Names unquoted, as _net_ref reads pads: a table entry kept as
        # '"NET"' made a written track a foreign net to its own pads and to
        # every later link of that net (measured: a bundle line blocked its
        # own fanout on an inline-net board).
        self.nets = {int(n[1]): str(n[2]).strip('"') for n in children(root, 'net')
                     if len(n) > 2}
        # Copper faces for wildcard expansion, declared by the board's own
        # (layers) table -- needed BEFORE _parse, where pads with a "*.Cu"
        # scope become copper on these faces (a verbatim wildcard makes a
        # THT pad copper nowhere, and routes cross it into shorts).
        self._copper_table = frozenset(self._signal_layers())
        self.pads, self.tracks, self.vias = [], [], []
        self.fills, self.keepouts, self.outline = [], [], []
        self.outline_error = 0.0
        self.packages = {}
        self._parse(root)
        # Net codes.  A converted board may carry no net table at all, naming
        # every net inline -- but KiCad's own file format routes connectivity
        # through integer codes, and copper written with a bare name resolves
        # nowhere.  Any net the model actually saw gets a stable code here
        # (table codes first, then first-seen order); write_route declares the
        # entry the file needs and always writes the coded form.
        self._codes = dict(self.nets)
        self._names = {name: code for code, name in self._codes.items()}
        seen = (  [t.net for t in self.tracks] + [v.net for v in self.vias]
                + [f.net for f in self.fills] + [p.net for p in self.pads])
        next_code = max(self._codes, default=0) + 1
        for name in seen:
            if name and name not in self._names:
                self._names[name] = next_code
                next_code += 1

        # Routable layers are COPPER layers only.  Deriving them from the
        # union of every element's layers admits pad side-layers (B.Paste,
        # B.Mask) and zone wildcards ("*.Cu") -- and a segment written on one
        # of those is a file KiCad asserts on when loading (the intermittent
        # crash the full-batch run kept hitting).  The (layers) table's
        # signal/power entries are the source of truth; the element union is
        # only the fallback for a board with no table at all.
        declared = [l for l in self._signal_layers()]
        if declared:
            self.layers = declared
        else:
            self.layers = sorted(
                {t.layer for t in self.tracks} |
                {l for p in self.pads for l in p.layers} |
                {f.layer for f in self.fills})
            self.layers = [l for l in self.layers
                           if l.endswith('Cu') and not l.startswith('*')]
        self._bucket_size = 4.0
        self._index = self._build_index()

    # -- parsing --------------------------------------------------------

    def _signal_layers(self):
        layers_node = child(self.root, 'layers')
        result = []
        if layers_node:
            for entry in layers_node[1:]:
                if isinstance(entry, Node) and len(entry) >= 3 and \
                        str(entry[2]) in ('signal', 'power', 'mixed'):
                    result.append(str(entry[1]).strip('"'))
        return result

    def _parse(self, root):
        for footprint in children(root, 'footprint'):
            at = child(footprint, 'at')
            ref = None
            for prop in children(footprint, 'property'):
                if len(prop) > 2 and str(prop[1]).strip('"') == 'Reference':
                    ref = str(prop[2]).strip('"')
            fx, fy = (float(at[1]), float(at[2])) if at else (0.0, 0.0)
            frot = float(at[3]) if at and len(at) > 3 else 0.0
            box = None
            corners = []
            for rect in children(footprint, 'fp_rect'):
                layer = child(rect, 'layer')
                if layer and 'CrtYd' in str(layer[1]):
                    # every courtyard rectangle counts, rotated with the footprint like
                    # its pads (pad_position): the box spans all their corners
                    start, end = child(rect, 'start'), child(rect, 'end')
                    x0, y0, x1, y1 = float(start[1]), float(start[2]), float(end[1]), float(end[2])
                    corners += [pad_position(fx, fy, frot, x, y) for x in (x0, x1) for y in (y0, y1)]
            if corners:
                xs, ys = [c[0] for c in corners], [c[1] for c in corners]
                box = (min(xs), min(ys), max(xs), max(ys))
            for pad in children(footprint, 'pad'):
                pat = child(pad, 'at')
                if pat is None:
                    continue
                # Pad position is local to the footprint: rotate the offset by
                # the footprint's own angle before translating -- in KiCad's
                # y-DOWN frame, where a positive angle turns counter-clockwise
                # on screen (x' = x cos + y sin, y' = -x sin + y cos).  The
                # y-up form agrees only at 0 and 180 degrees; at 90/270 every
                # pad landed mirrored and routes crossed real pads (measured
                # against the engine's own pad positions, worker op "pads").
                # The pad's own angle in the file already includes the
                # footprint's rotation (KiCad 6 and later): it is not added again.
                pad_points = pad_position(fx, fy, frot, float(pat[1]), float(pat[2]))
                px, py = pad_points
                prot = float(pat[3]) if len(pat) > 3 else 0.0
                size = child(pad, 'size')
                drill = child(pad, 'drill')
                drill_r = drill_radius(drill)
                net = _net_ref(child(pad, 'net'), self.nets)
                rratio = 0.0
                rr = child(pad, 'roundrect_rratio')
                if rr is not None and len(rr) > 1:
                    rratio = float(rr[1])
                layer_node = child(pad, 'layers')
                layers = frozenset(str(a).strip('"') for a in layer_node[1:]) \
                    if layer_node else frozenset()
                # A THT pad's copper scope may be the wildcard "*.Cu" --
                # KiCad's literal spelling for "all copper faces".  Keeping
                # the wildcard verbatim makes `layer not in pad.layers` true
                # on every concrete layer, so the pad vanishes as an obstacle
                # on both faces (measured 2026-11-01 on an Eagle-converted
                # board whose every pad is ".Cu .Mask" scoped: routes crossed
                # foreign THT pads clean into shorts -- the exact failure
                # the two-truths gate then caught).  Expand the wildcard to
                # the copper layers the board's own (layers) table declares.
                if '*.Cu' in layers:
                    layers = layers | self._copper_table
                label = f'{ref}.{str(pad[1]).strip(chr(34))}' if ref else \
                    str(pad[1]).strip(chr(34))
                self.pads.append(Pad(
                    net=net, layers=layers, x=px, y=py,
                    size_x=float(size[1]) if size else 0.0,
                    size_y=float(size[2]) if size and len(size) > 2 else 0.0,
                    rot=prot % 360.0,
                    shape=str(pad[3]) if len(pad) > 3 else 'rect',
                    rratio=rratio, drill_r=drill_r, label=label))
            if ref:
                xs = [p.x for p in self.pads]
                ys = [p.y for p in self.pads]
                own = [p for p in self.pads if p.label.startswith(f'{ref}.')]
                own_x = [p.x for p in own]
                own_y = [p.y for p in own]
                if box:
                    self.packages[ref] = box
                elif own:
                    self.packages[ref] = (min(own_x) - 1, min(own_y) - 1,
                                          max(own_x) + 1, max(own_y) + 1)
        for seg in children(root, 'segment'):
            start, end = child(seg, 'start'), child(seg, 'end')
            self.tracks.append(Track(
                net=_net_ref(child(seg, 'net'), self.nets),
                layer=str(child(seg, 'layer')[1]).strip('"'),
                a=(float(start[1]), float(start[2])),
                b=(float(end[1]), float(end[2])),
                width=float(child(seg, 'width')[1])))
        for via in children(root, 'via'):
            at = child(via, 'at')
            self.vias.append(Via(
                net=_net_ref(child(via, 'net'), self.nets),
                x=float(at[1]), y=float(at[2]),
                radius=float(child(via, 'size')[1]) / 2,
                drill_r=float(child(via, 'drill')[1]) / 2))
        def add_keepout(zone):
            keepout = child(zone, 'keepout')
            polygons = []
            for poly in children(zone, 'polygon'):
                pts = child(poly, 'pts')
                ring = [(float(xy[1]), float(xy[2]))
                        for xy in children(pts, 'xy')]
                polygons.append(tuple(ring))
            no_tracks = any('not_allowed' in str(v) for v in
                            (child(keepout, 'tracks') or []))
            no_vias = any('not_allowed' in str(v) for v in
                          (child(keepout, 'vias') or []))
            # Zone scope: older files carry a single (layer), newer a
            # (layers) list; a "*.Cu" wildcard means every copper face --
            # kept verbatim it matches no concrete layer and the keepout
            # vanishes for the search (same trap as the pads').
            scope = set()
            for tag in ('layer', 'layers'):
                node = child(zone, tag)
                if node is not None:
                    scope |= {str(a).strip('"') for a in node[1:]}
            # KiCad compresses a both-faces scope to the literal "F&B.Cu"
            # (the engine rewrites it when it saves a zone) -- expand that
            # form as well as the "*.Cu" wildcard, or the keepout again
            # matches no concrete layer and vanishes for the search.
            expanded = set()
            compressed = set()
            for token in scope:
                if token.endswith('.Cu') and '&' in token:
                    face = token[:-len('.Cu')]
                    expanded |= {p + '.Cu' for p in face.split('&')
                                 if p and p != '*'}
                    compressed.add(token)
            scope |= expanded
            scope -= compressed
            if '*.Cu' in scope:
                scope |= self._copper_table
            scope.discard('*.Cu')
            self.keepouts.append(Keepout(
                layers=frozenset(scope),
                polygons=tuple(polygons),
                no_tracks=no_tracks, no_vias=no_vias))

        # Keepout zones live at board level AND inside footprints -- a
        # footprint's private keepout is geometry a via must not enter, and a
        # model that sees only board zones will place one right through it
        # (the trial's items_not_allowed finding was exactly that).
        # IMPORTANT: a zone's outline coordinates are ABSOLUTE board
        # coordinates even inside footprints (KiCad keeps zone outlines in
        # board coords everywhere -- unlike pads/graphics, which are
        # footprint-local).  Adding the footprint anchor to them teleports
        # the outline to twice the anchor (measured 2026-11-01: every
        # fiducial keepout parsed at 2x the anchor on y, invisible to the
        # search, and routes crossed a live keepout into an engine
        # items_not_allowed verdict) -- footprint zones go through with NO
        # offset or rotation, exactly like board zones.
        for footprint in children(root, 'footprint'):
            for zone in children(footprint, 'zone'):
                if child(zone, 'keepout') is not None:
                    add_keepout(zone)

        for zone in children(root, 'zone'):
            net_code = _net_ref(child(zone, 'net'), self.nets)
            layer = child(zone, 'layer')
            layer_name = str(layer[1]).strip('"') if layer else ''
            keepout = child(zone, 'keepout')
            if keepout is not None:
                add_keepout(zone)
                continue
            for fill in children(zone, 'filled_polygon'):
                pts = child(fill, 'pts')
                self.fills.append(Fill(
                    net=net_code,
                    layer=layer_name,
                    polygons=(tuple((float(xy[1]), float(xy[2]))
                                    for xy in children(pts, 'xy')),)))
        for line in children(root, 'gr_line'):
            layer = child(line, 'layer')
            if layer and 'Edge.Cuts' in str(layer[1]):
                start, end = child(line, 'start'), child(line, 'end')
                self.outline.append(((float(start[1]), float(start[2])),
                                     (float(end[1]), float(end[2]))))
        # Arcs, circles, rectangles and polygons are outline too.  Reading
        # only gr_line left a rounded corner open, and the parity inside-test
        # then called a whole band of the board "outside" (measured: every
        # bundle line within 2 mm of y=-15 refused on a board with one
        # 2 mm-radius corner).
        for tag in ('gr_arc', 'gr_circle', 'gr_rect', 'gr_poly'):
            for shape in children(root, tag):
                layer = child(shape, 'layer')
                if layer and 'Edge.Cuts' in str(layer[1]):
                    self.outline.extend(_edge_segments(tag, shape))
                    if tag in ('gr_arc', 'gr_circle'):
                        self.outline_error = ARC_TOLERANCE_MM

    # -- rules ----------------------------------------------------------

    def profile_of(self, net):
        return self.profiles[self.class_of.get(net, 'Default')]

    def required(self, net_a, net_b, via_vs_smd=False):
        """The clearance two nets demand; same-net via->SMD keeps its own."""
        if net_a and net_a == net_b:
            profile = self.profile_of(net_a)
            if via_vs_smd:
                return (profile.same_net_smd_via
                        if profile.same_net_smd_via is not None
                        else profile.clearance)
            return 0.0
        gap = self.profile_of(net_a).clearance
        if net_b:
            gap = max(gap, self.profile_of(net_b).clearance)
        return gap

    # -- spatial index (buckets; the raster is lazy) --------------------

    def _build_index(self):
        size = self._bucket_size
        index = {}

        def keys(minx, miny, maxx, maxy):
            for ix in range(math.floor(minx / size),
                            math.floor(maxx / size) + 1):
                for iy in range(math.floor(miny / size),
                                math.floor(maxy / size) + 1):
                    yield (ix, iy)

        for track in self.tracks:
            margin = track.width / 2
            for key in keys(min(track.a[0], track.b[0]) - margin,
                            min(track.a[1], track.b[1]) - margin,
                            max(track.a[0], track.b[0]) + margin,
                            max(track.a[1], track.b[1]) + margin):
                index.setdefault(key, []).append(('track', track))
        for pad in self.pads:
            reach = math.hypot(pad.size_x, pad.size_y) / 2 + pad.drill_r
            for key in keys(pad.x - reach, pad.y - reach,
                            pad.x + reach, pad.y + reach):
                index.setdefault(key, []).append(('pad', pad))
        for via in self.vias:
            reach = max(via.radius, via.drill_r)
            for key in keys(via.x - reach, via.y - reach,
                            via.x + reach, via.y + reach):
                index.setdefault(key, []).append(('via', via))
        return index

    def _near(self, x, y, margin):
        size = self._bucket_size
        found = []
        for ix in range(math.floor((x - margin) / size),
                        math.floor((x + margin) / size) + 1):
            for iy in range(math.floor((y - margin) / size),
                            math.floor((y + margin) / size) + 1):
                found.extend(self._index.get((ix, iy), ()))
        return found

    # -- exact clearance: the verifier, not the raster ------------------

    def _outline_margin(self):
        # the board's own copper-to-edge rule (min_copper_edge_clearance), not the signal
        # clearance; a profile without one falls back to the clearance as before
        profile = self.profiles['Default']
        clearance = profile.clearance if profile.edge_clearance is None else profile.edge_clearance
        return clearance + self.outline_error

    def point_clear(self, net, layer, x, y, width):
        """Is a track-centre point legal?  Exact, against full copper."""
        margin_needed = width / 2
        edge_margin = margin_needed + self._outline_margin()
        for a, b in self.outline:
            if _seg_point(a, b, (x, y)) < edge_margin - _EPS:
                return False
        for kind, obj in self._near(x, y, width + 2 * self._outline_margin() + 1):
            if kind == 'track':
                if obj.layer != layer:
                    continue
                gap = self.required(net, obj.net)
                if gap == 0.0:
                    continue
                if _seg_point(obj.a, obj.b, (x, y)) < obj.width / 2 + \
                        margin_needed + gap - _EPS:
                    return False
            elif kind == 'pad':
                if layer not in obj.layers:
                    continue
                gap = self.required(net, obj.net)
                if gap == 0.0:
                    continue
                if _dist_to_pad((x, y), obj) < margin_needed + gap - _EPS:
                    return False
                if obj.drill_r > 0:
                    if math.hypot(x - obj.x, y - obj.y) < obj.drill_r + \
                            margin_needed + self.profile_of(net).hole_clearance - _EPS:
                        return False
            elif kind == 'via':
                gap = self.required(net, obj.net)
                if gap > 0.0 and math.hypot(x - obj.x, y - obj.y) < \
                        obj.radius + margin_needed + gap - _EPS:
                    return False
                # hole clearance is to *other* nets' holes: a track runs into
                # its own via (measured: 127 engine-accepted candidates refused
                # because a track met its own net's via)
                if gap > 0.0 and math.hypot(x - obj.x, y - obj.y) < obj.drill_r + \
                        margin_needed + self.profile_of(net).hole_clearance - _EPS:
                    return False
        for keepout in self.keepouts:
            if keepout.no_tracks and (not keepout.layers or layer in keepout.layers):
                for poly in keepout.polygons:
                    if _inside_poly((x, y), poly):
                        return False
        return True

    def point_blockers(self, net, layer, x, y, width):
        """What makes a track-centre point illegal: ``[(kind, obj)]``.

        The same tests as :meth:`point_clear`, collecting instead of stopping
        -- the diagnosis of a caged terminal names the copper, it does not
        just say "blocked".  ``kind`` is track / pad / via / keepout / edge.
        """
        found = []
        half = width / 2
        if any(_seg_point(a, b, (x, y)) < half + self._outline_margin() - _EPS
               for a, b in self.outline):
            found.append(('edge', None))
        for kind, obj in self._near(x, y, width + 2 * self._outline_margin() + 1):
            if kind == 'track':
                gap = self.required(net, obj.net)
                if obj.layer == layer and gap and \
                        _seg_point(obj.a, obj.b, (x, y)) < obj.width / 2 + half + gap - _EPS:
                    found.append((kind, obj))
            elif kind == 'pad':
                if layer not in obj.layers:
                    continue
                gap = self.required(net, obj.net)
                hole = obj.drill_r > 0 and math.hypot(x - obj.x, y - obj.y) < \
                    obj.drill_r + half + self.profile_of(net).hole_clearance - _EPS
                if (gap and _dist_to_pad((x, y), obj) < half + gap - _EPS) or hole:
                    found.append((kind, obj))
            elif kind == 'via':
                gap = self.required(net, obj.net)
                d = math.hypot(x - obj.x, y - obj.y)
                if gap and (d < obj.radius + half + gap - _EPS or
                            d < obj.drill_r + half + self.profile_of(net).hole_clearance - _EPS):
                    found.append((kind, obj))
        for keepout in self.keepouts:
            if keepout.no_tracks and (not keepout.layers or layer in keepout.layers) and \
                    any(_inside_poly((x, y), poly) for poly in keepout.polygons):
                found.append(('keepout', keepout))
        return found

    def without_nets(self, nets):
        """A copy of this model with ``nets``' tracks and vias removed (pads stay)."""
        import copy
        other = copy.copy(self)
        nets = set(nets)
        other.tracks = [t for t in self.tracks if t.net not in nets]
        other.vias = [v for v in self.vias if v.net not in nets]
        other._index = other._build_index()
        return other

    def segment_clear(self, net, layer, a, b, width):
        """Exact swept-segment clearance: the real check, not the raster's."""
        half = width / 2
        edge_margin = half + self._outline_margin()
        for c, d in self.outline:
            if _seg_seg(a, b, c, d) < edge_margin - _EPS:
                return False
            if _inside_poly_outlines(a, self.outline) is False or \
                    _inside_poly_outlines(b, self.outline) is False:
                return False
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        reach = math.dist(a, b) / 2 + half + 2 * self._outline_margin() + 1
        for kind, obj in self._near(mid[0], mid[1], reach):
            if kind == 'track':
                if obj.layer != layer:
                    continue
                gap = self.required(net, obj.net)
                if gap == 0.0:
                    continue
                # crossing the centreline is the strict test; distance otherwise
                if _crosses(a, b, obj.a, obj.b):
                    return False
                if _seg_seg(a, b, obj.a, obj.b) < half + obj.width / 2 + gap - _EPS:
                    return False
            elif kind == 'pad':
                if layer not in obj.layers:
                    continue
                gap = self.required(net, obj.net)
                if gap == 0.0:
                    continue
                if _seg_to_pad(a, b, obj) < half + gap - _EPS:
                    return False
                if obj.drill_r > 0 and self.profile_of(net).hole_clearance > 0:
                    if _seg_point(a, b, (obj.x, obj.y)) < obj.drill_r + \
                            half + self.profile_of(net).hole_clearance - _EPS:
                        return False
            elif kind == 'via':
                gap = self.required(net, obj.net)
                if gap > 0.0 and _seg_point(a, b, (obj.x, obj.y)) < \
                        obj.radius + half + gap - _EPS:
                    return False
                if gap > 0.0 and _seg_point(a, b, (obj.x, obj.y)) < obj.drill_r + half + \
                        self.profile_of(net).hole_clearance - _EPS:
                    return False
        for keepout in self.keepouts:
            if keepout.no_tracks and (not keepout.layers or layer in keepout.layers):
                for poly in keepout.polygons:
                    if _seg_poly(a, b, poly) < half - _EPS:
                        return False
        return True

    def via_clear(self, net, x, y):
        """A new via at ``(x, y)``: legal on every layer, drills included."""
        profile = self.profile_of(net)
        if profile.via_diameter <= 0 or profile.via_drill <= 0:
            return False
        radius = profile.via_diameter / 2
        for a, b in self.outline:
            if _seg_point(a, b, (x, y)) < radius + self._outline_margin() - _EPS:
                return False
        for kind, obj in self._near(x, y, radius + 2 * profile.clearance + 2):
            if kind == 'track':
                gap = self.required(net, obj.net)
                if gap == 0.0:
                    continue
                if _seg_point(obj.a, obj.b, (x, y)) < obj.width / 2 + \
                        radius + gap - _EPS:
                    return False
            elif kind == 'pad':
                gap = self.required(net, obj.net,
                                    via_vs_smd=obj.drill_r == 0.0)
                if gap > 0.0 and _dist_to_pad((x, y), obj) < radius + gap - _EPS:
                    return False
                if obj.drill_r > 0 and math.hypot(x - obj.x, y - obj.y) < \
                        obj.drill_r + radius + profile.hole_clearance - _EPS:
                    return False
            elif kind == 'via':
                gap = self.required(net, obj.net)
                if gap > 0.0 and math.hypot(x - obj.x, y - obj.y) < \
                        obj.radius + radius + gap - _EPS:
                    return False
                # drill-to-drill is its own class -- the source's pass C added
                # four of these only because the class had never been checked
                if math.hypot(x - obj.x, y - obj.y) < profile.via_drill / 2 + \
                        obj.drill_r + profile.drill_clearance - _EPS:
                    return False
        for keepout in self.keepouts:
            if keepout.no_vias:
                for poly in keepout.polygons:
                    if _point_poly_dist((x, y), poly) < radius - _EPS:
                        return False
        return True

    # -- writing an accepted route ---------------------------------------

    def write_route(self, root, route, net, width):
        """Append a route to a board tree as segments and vias.

        Net codes follow the board's own table; a net the table does not know
        is a tooling error, never an invented code.
        """
        if net not in self._names:
            raise AutorouteError(f'net {net!r} was not seen on this board')
        code_value = self._names[net]
        if code_value not in self._codes:
            # First write of a net the board only ever named inline: the file
            # needs a table entry before coded copper can reference it -- and
            # "before" is literal: a declaration appended after the segments
            # that use it is not found by KiCad's loader (it asserts on open).
            # Insert beside the existing declarations, or right after the
            # (layers) table on a board that has none.
            where = next((i for i in range(len(root) - 1, -1, -1)
                          if getattr(root[i], 'tag', None) == 'net'), None)
            if where is None:
                where = next((i for i, n in enumerate(root)
                              if getattr(n, 'tag', None) == 'layers'), 0)
            root.insert(where + 1, Node(['net', str(code_value), f'"{net}"']))
            self._codes[code_value] = net
        code = str(code_value)
        for layer, points in route.paths:
            for a, b in zip(points, points[1:]):
                if math.dist(a, b) < 1e-6:
                    continue
                root.append(Node(['segment',
                                  Node(['start', _fmt(a[0]), _fmt(a[1])]),
                                  Node(['end', _fmt(b[0]), _fmt(b[1])]),
                                  Node(['width', _fmt(width)]),
                                  Node(['layer', f'"{layer}"']),
                                  Node(['net', code])]))
        profile = self.profile_of(net)
        # A through-via spans the outer COPPER layers from the board's own
        # (layers) table -- not whatever names float through self.layers,
        # where a "*.Cu" zone wildcard would land first alphabetically and
        # write a via KiCad refuses to load (assert on open, caught on the
        # placement trial).
        outer = [l for l in self._signal_layers()]
        first, last = (outer[0], outer[-1]) if outer else ('F.Cu', 'B.Cu')
        for x, y in route.vias:
            root.append(Node(['via',
                              Node(['at', _fmt(x), _fmt(y)]),
                              Node(['size', _fmt(profile.via_diameter)]),
                              Node(['drill', _fmt(profile.via_drill)]),
                              Node(['layers', f'"{first}"', f'"{last}"']),
                              Node(['net', code])]))


def _fmt(value):
    return f'{value:.4f}'.rstrip('0').rstrip('.') or '0'


def pad_position(fx, fy, frot, dx, dy):
    """A pad's board position from its footprint's (at) and its own local offset.

    KiCad's board frame is y-down; a footprint angle turns counter-clockwise on
    screen, so the local offset turns as ``x cos + y sin, -x sin + y cos``.
    """
    c, s = math.cos(math.radians(frot)), math.sin(math.radians(frot))
    return fx + dx * c + dy * s, fy - dx * s + dy * c


def _xy(node, tag):
    found = child(node, tag)
    return (float(found[1]), float(found[2])) if found is not None else None


#: Largest gap between a curved board edge and the straight pieces that stand for it.
ARC_TOLERANCE_MM = 0.001


def _curve_steps(radius, sweep, max_step_deg=10.0):
    """Chord count bounded by both angular step and maximum radial error."""
    step = math.radians(max_step_deg)
    if not math.isfinite(step) or step <= 0:
        raise ValueError('curve angular step must be finite and positive')
    if radius > ARC_TOLERANCE_MM:
        # asin avoids cancellation in acos(1 - tolerance / radius).
        step = min(step, 4 * math.asin(math.sqrt(ARC_TOLERANCE_MM / (2 * radius))))
    return max(2, int(math.ceil(abs(sweep) / step)))


def _arc_points(a, m, b, max_step_deg=10.0):
    """Points along the circle through a, m, b (from a via m to b).

    The pieces are short enough that no chord lies more than ``ARC_TOLERANCE_MM`` from the
    arc (a fixed 10 degree step left 0.04 mm on a 10 mm radius, on either side of the edge
    depending on which way it curves)."""
    (ax, ay), (mx, my), (bx, by) = a, m, b
    d = 2 * (ax * (my - by) + mx * (by - ay) + bx * (ay - my))
    if abs(d) < 1e-12:
        return [a, b]
    ux = ((ax * ax + ay * ay) * (my - by) + (mx * mx + my * my) * (by - ay)
          + (bx * bx + by * by) * (ay - my)) / d
    uy = ((ax * ax + ay * ay) * (bx - mx) + (mx * mx + my * my) * (ax - bx)
          + (bx * bx + by * by) * (mx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    t0, tm, t1 = (math.atan2(p[1] - uy, p[0] - ux) for p in (a, m, b))
    two_pi = 2 * math.pi
    sweep = (t1 - t0) % two_pi
    if (tm - t0) % two_pi > sweep:       # the mid point says: the other way round
        sweep -= two_pi
    n = _curve_steps(r, sweep, max_step_deg)
    return [a] + [(ux + r * math.cos(t0 + sweep * i / n), uy + r * math.sin(t0 + sweep * i / n))
                  for i in range(1, n)] + [b]


def _edge_segments(tag, shape):
    """An Edge.Cuts shape as closed or open straight segments."""
    if tag == 'gr_arc':
        pts = _arc_points(_xy(shape, 'start'), _xy(shape, 'mid'), _xy(shape, 'end'))
    elif tag == 'gr_circle':
        (cx, cy), (ex, ey) = _xy(shape, 'center'), _xy(shape, 'end')
        r = math.hypot(ex - cx, ey - cy)
        n = _curve_steps(r, 2 * math.pi)
        pts = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n))
               for i in range(n)]
        pts.append(pts[0])
    elif tag == 'gr_rect':
        (x0, y0), (x1, y1) = _xy(shape, 'start'), _xy(shape, 'end')
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    else:
        ring = child(shape, 'pts')
        pts = [(float(xy[1]), float(xy[2])) for xy in children(ring, 'xy')] if ring else []
        pts = pts + pts[:1]
    return list(zip(pts, pts[1:]))


def _inside_poly_outlines(p, outline):
    """Inside test against an outline given as open segments."""
    x, y = p
    crossings = 0
    for (ax, ay), (bx, by) in outline:
        if (ay > y) != (by > y):
            cross_x = (bx - ax) * (y - ay) / (by - ay) + ax
            if x < cross_x:
                crossings += 1
    return crossings % 2 == 1


# --------------------------------------------------------------------------
# the search: A over (layer, cell), lazy raster, exact acceptance

_DIAG = math.sqrt(2.0)
_OFFSETS = ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
            (1, 1, _DIAG), (1, -1, _DIAG), (-1, 1, _DIAG), (-1, -1, _DIAG))


def _on_copper(model, terminal, layer, x, y, width):
    """A grid cell lies on the terminal's copper, not merely near it."""
    if layer != terminal.layer:
        return False
    if terminal.pad is not None:
        return _dist_to_pad((x, y), terminal.pad) <= width / 2 + _EPS
    return math.hypot(x - terminal.x, y - terminal.y) <= \
        max(terminal.radius, width / 2) + _EPS


def connect(model, net, starts, targets, *, step=None, max_seconds=None,
            layers=None, window=None):
    """Route ``starts`` to ``targets`` on one net, exactly verified.

    Seeds and goals are cells *on the terminal's copper within an anchor box*
    (a single exact cell can sit inside foreign copper; the box gives the
    honest alternatives).  The grid's origin is anchored on the first start's
    lattice, so its own cell always exists.  Every returned candidate has
    passed the exact per-segment and per-via checks -- but the caller still
    owes the engine the final word (:func:`repair`).

    Returns ``(route, diagnostics)``; ``route`` is ``None`` when no legal path
    exists, with the reason in ``diagnostics['result']``.

    ``window`` -- ``(min_x, min_y, max_x, max_y)`` -- bounds the search to a
    box instead of the whole outline.  A short link (a bundle fanout) has no
    business searching the board; measured: a 0.05 mm fanout over the full
    outline spent minutes per pin.  "No path" inside a window means no path
    *there*, and the caller says so.
    """
    profile = model.profile_of(net)
    width = profile.track_width
    step = step or profile.grid_step
    if not math.isfinite(step) or step <= 0:
        raise ValueError(f'grid step must be positive and finite: {step!r}')
    layers = list(layers or model.layers)
    if not layers:
        return None, {'result': 'no_layers'}
    layer_of = {name: index for index, name in enumerate(layers)}

    xs = [t.x for t in starts + targets] + \
         [v for a, b in model.outline for v in (a[0], b[0])]
    ys = [t.y for t in starts + targets] + \
         [v for a, b in model.outline for v in (a[1], b[1])]
    if not xs or not ys:
        return None, {'result': 'empty_window'}
    margin = profile.clearance + width + 2 * step
    min_x, max_x = min(xs) - margin, max(xs) + margin
    min_y, max_y = min(ys) - margin, max(ys) + margin
    if window is not None:
        min_x, max_x = max(min_x, window[0]), min(max_x, window[2])
        min_y, max_y = max(min_y, window[1]), min(max_y, window[3])
    # the terminal's lattice anchors the grid, so fine channels land on cells
    ox, oy = starts[0].x, starts[0].y

    def cell_of(x, y):
        return (round((x - ox) / step), round((y - oy) / step))

    def point_of(ix, iy):
        return (ox + ix * step, oy + iy * step)

    def on_board(ix, iy):
        x, y = point_of(ix, iy)
        return min_x - _EPS <= x <= max_x + _EPS and \
            min_y - _EPS <= y <= max_y + _EPS

    anchor = profile.anchor_box
    seeds, goals = [], set()
    for terminal in starts:
        if terminal.layer not in layer_of:
            continue
        radius = max(anchor, _pad_reach(terminal))
        centre = cell_of(terminal.x, terminal.y)
        span = math.ceil(radius / step) + 1
        for dix in range(-span, span + 1):
            for diy in range(-span, span + 1):
                ix, iy = centre[0] + dix, centre[1] + diy
                x, y = point_of(ix, iy)
                if abs(x - terminal.x) > radius + _EPS or \
                        abs(y - terminal.y) > radius + _EPS:
                    continue
                if _on_copper(model, terminal, terminal.layer, x, y, width):
                    seeds.append((layer_of[terminal.layer], ix, iy))
    for terminal in targets:
        if terminal.layer not in layer_of:
            continue
        radius = max(anchor, _pad_reach(terminal))
        centre = cell_of(terminal.x, terminal.y)
        span = math.ceil(radius / step) + 1
        for dix in range(-span, span + 1):
            for diy in range(-span, span + 1):
                ix, iy = centre[0] + dix, centre[1] + diy
                x, y = point_of(ix, iy)
                if abs(x - terminal.x) > radius + _EPS or \
                        abs(y - terminal.y) > radius + _EPS:
                    continue
                if _on_copper(model, terminal, terminal.layer, x, y, width):
                    goals.add((layer_of[terminal.layer], ix, iy))
    if not seeds or not goals:
        return None, {'result': 'no_source_or_target_grid_access',
                      'seeds': len(seeds), 'goals': len(goals)}

    free_cache = {}
    via_cache = {}

    def is_free(node):
        if node not in free_cache:
            layer_i, ix, iy = node
            if not on_board(ix, iy):
                free_cache[node] = False
            else:
                x, y = point_of(ix, iy)
                free_cache[node] = model.point_clear(
                    net, layers[layer_i], x, y, width)
        return free_cache[node]

    def via_ok(x, y):
        key = (round(x / step), round(y / step))
        if key not in via_cache:
            via_cache[key] = model.via_clear(net, x, y)
        return via_cache[key]

    def heuristic(node):
        _, ix, iy = node
        x, y = point_of(ix, iy)
        best = math.inf
        for terminal in targets:
            dx, dy = abs(x - terminal.x), abs(y - terminal.y)
            best = min(best, max(dx, dy) + (_DIAG - 1) * min(dx, dy))
        return best / step

    import time as _time
    began = _time.perf_counter()
    dist = {}
    parent = {}
    queue = []
    for node in set(seeds):
        if is_free(node):
            dist[node] = 0.0
            heapq.heappush(queue, (heuristic(node), node))
    end = None
    expanded = 0
    while queue:
        if max_seconds is not None and expanded % 512 == 0 and \
                _time.perf_counter() - began > max_seconds:
            return None, {'result': 'search_budget_exhausted',
                          'expanded': expanded}
        _, node = heapq.heappop(queue)
        layer_i, ix, iy = node
        cost = dist.get(node)
        if cost is None:
            continue
        expanded += 1
        if node in goals:
            end = node
            break
        x, y = point_of(ix, iy)
        for dix, diy, weight in _OFFSETS:
            nix, niy = ix + dix, iy + diy
            nxt = (layer_i, nix, niy)
            if not on_board(nix, niy):
                continue
            if not is_free(nxt):
                continue
            if dix and diy:
                # a narrow legal corridor can read blocked on both orthogonal
                # neighbours; the strict crossing test decides, not the raster
                px, py = point_of(nix, niy)
                if not model.segment_clear(net, layers[layer_i],
                                           (x, y), (px, py), width):
                    continue
            step_cost = weight
            new_cost = cost + step_cost
            if new_cost < dist.get(nxt, math.inf):
                dist[nxt] = new_cost
                parent[nxt] = (node, 'track')
                heapq.heappush(queue, (new_cost + heuristic(nxt), nxt))
        if via_ok(x, y):
            for other in range(len(layers)):
                if other == layer_i:
                    continue
                nxt = (other, ix, iy)
                if not is_free(nxt):
                    continue
                new_cost = cost + profile.via_cost_multi
                if new_cost < dist.get(nxt, math.inf):
                    dist[nxt] = new_cost
                    parent[nxt] = (node, 'via')
                    heapq.heappush(queue, (new_cost + heuristic(nxt), nxt))
    if end is None:
        return None, {'result': 'no_grid_path', 'expanded': expanded}

    # -- reconstruct: per-layer polylines, vias at transitions, stubs to the
    # real terminal centres (a cell near a pad is not a finished route)
    nodes = [end]
    hops = []
    while nodes[-1] in parent:
        prev, how = parent[nodes[-1]]
        hops.append(how)
        nodes.append(prev)
    nodes.reverse()
    hops.reverse()

    paths, vias = [], []
    current_layer = nodes[0][0]
    points = [point_of(nodes[0][1], nodes[0][2])]
    for index in range(1, len(nodes)):
        layer_i, ix, iy = nodes[index]
        x, y = point_of(ix, iy)
        if layer_i != current_layer:
            via = _relocate_via(model, net, x, y, layers[current_layer],
                                layers[layer_i], points, step, width)
            if via is None:
                return None, {'result': 'via_relocation_failed',
                              'transition': (x, y), 'expanded': expanded}
            paths.append((layers[current_layer], points + [via]))
            vias.append(via)
            points = [via, (x, y)]
            current_layer = layer_i
        elif math.dist(points[-1], (x, y)) > _EPS:
            points.append((x, y))
    paths.append((layers[current_layer], points))

    def anchor_to(points, layer_name, terminal, at_start):
        centre = (terminal.x, terminal.y)
        candidate = ([centre] + points) if at_start else (points + [centre])
        if model.segment_clear(net, layer_name, candidate[0], candidate[1],
                               width):
            return candidate
        # the straight stub may clip the pad's own neighbour corner; a short
        # two-point hook keeps the exact centre finish the doctrine demands
        first = points[0] if at_start else points[-1]
        mid = ((centre[0] + first[0]) / 2, (centre[1] + first[1]) / 2)
        hooked = ([centre, mid] + points) if at_start else (points + [mid, centre])
        return hooked

    def reached(terminals, layer_name, point):
        # The terminal whose copper this end of the route actually lies on:
        # with several starts or targets (a track end *or* the pad beside
        # it), the first or last in the list is not necessarily the one
        # reached, and a stub to the wrong centre is a stray connection.
        on = [t for t in terminals if t.layer == layer_name and
              _on_copper(model, t, layer_name, point[0], point[1], width)]
        return on[0] if on else None

    if starts:
        layer_name, pts = paths[0]
        term = reached(starts, layer_name, pts[0])
        if term is not None:
            paths[0] = (layer_name, anchor_to(pts, layer_name, term, True))
    if targets:
        layer_name, pts = paths[-1]
        term = reached(targets, layer_name, pts[-1]) if pts else None
        if term is not None:
            paths[-1] = (layer_name, anchor_to(pts, layer_name, term, False))

    simplified = []
    for layer_name, pts in paths:
        if len(pts) < 2:
            continue
        straight = _simplify(model, net, pts, layer_name, width)
        # 0/45/90-degree legs where the exact check allows; the ends (terminal
        # centres and via sites) never move
        simplified.append((layer_name, octilinear(straight, lambda a, b, l=layer_name:
                                                  model.segment_clear(net, l, a, b, width))))
    route = Route(paths=simplified, vias=vias)
    for layer_name, pts in simplified:
        for a, b in zip(pts, pts[1:]):
            if not model.segment_clear(net, layer_name, a, b, width):
                return None, {'result': 'exact_trace_clearance_rejected'}
    if any(not model.via_clear(net, x, y) for x, y in vias):
        return None, {'result': 'exact_via_clearance_rejected'}
    for a, b in combinations(vias, 2):
        if math.dist(a, b) < profile.via_drill + profile.drill_clearance - _EPS:
            return None, {'result': 'proposed_via_drill_spacing_rejected'}
    return route, {'result': 'candidate_added', 'expanded': expanded}


def _relocate_via(model, net, x, y, from_layer, to_layer, prev_points, step, width):
    """Move a transition via to the nearest legal lattice position.

    The raster search proposes vias only at the layer-transition cell; the
    exact check then refuses a route whose legal via sits one or two cells
    away (measured on the power rails: 81% of a 0.7 mm lattice is legal via
    space, yet +24V died with exact_via_clearance_rejected at every
    transition cell it tried).  Ring-search outward over the lattice for a
    cell where the via is legal AND both connecting legs are exactly clear
    -- the caller emits the relocated legs as polyline points, so the final
    exact gates still judge them.  ``None``: nothing legal within reach; the
    caller reports a search failure instead of emitting an illegal via.
    """
    if model.via_clear(net, x, y):
        return (x, y)
    prev = prev_points[-1] if prev_points else None
    radius = max(1, int(math.ceil((model.profile_of(net).via_diameter
                                   + 2 * model.required(net, net) + 1.0) / step)))
    for r in range(1, radius + 1):
        best = None
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                if max(abs(dx), abs(dy)) != r:
                    continue                       # ring order: nearest first
                cx, cy = x + dx * step, y + dy * step
                if not model.via_clear(net, cx, cy):
                    continue
                if prev is not None and \
                        not model.segment_clear(net, from_layer, prev,
                                                (cx, cy), width):
                    continue
                if not model.segment_clear(net, to_layer, (cx, cy), (x, y),
                                           width):
                    continue
                if best is None or (dx * dx + dy * dy) < (best[0] ** 2 + best[1] ** 2):
                    best = (dx, dy, cx, cy)
        if best is not None:
            return (best[2], best[3])
    return None


def _pad_reach(terminal):
    if terminal.pad is not None:
        return math.hypot(terminal.pad.size_x, terminal.pad.size_y) / 2
    return max(terminal.radius, 0.0)


def clean_points(points):
    """Drop repeated and collinear vertices."""
    pts = [points[0]]
    for p in points[1:]:
        if math.dist(p, pts[-1]) > 1e-6:
            pts.append(p)
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        (x0, y0), (x1, y1), (x2, y2) = out[-1], pts[i], pts[i + 1]
        if abs((x1 - x0) * (y2 - y1) - (y1 - y0) * (x2 - x1)) > 1e-6:
            out.append(pts[i])
    out.append(pts[-1])
    return out


def octilinear(points, clear=lambda a, b: True):
    """Every off-angle leg becomes a straight run plus a 45-degree run.

    The maze's simplifier returns any-angle legs; a designer's bus runs at
    0/45/90 degrees.  Each off-angle leg is replaced by its two knee
    variants (straight first, diagonal first), taking the first one
    ``clear(a, b)`` accepts for both new legs; a leg with no clear variant
    stays as it was.
    """
    out = [points[0]]
    for a, b in zip(points, points[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        adx, ady = abs(dx), abs(dy)
        if adx < 1e-6 or ady < 1e-6 or abs(adx - ady) < 1e-6:
            out.append(b)
            continue
        d = min(adx, ady)
        sx, sy = math.copysign(1, dx), math.copysign(1, dy)
        diag = (sx * d, sy * d)
        knees = [(b[0] - diag[0], b[1] - diag[1]), (a[0] + diag[0], a[1] + diag[1])]
        for knee in knees:
            if clear(a, knee) and clear(knee, b):
                out.extend([knee, b])
                break
        else:
            out.append(b)
    return clean_points(out)


def _simplify(model, net, points, layer_name, width):
    """Drop grid steps without losing endpoints, clearance or the 45-degree
    corners a staircase hides."""
    if len(points) <= 2:
        return points
    path = [points[0]]
    i = 0
    while i < len(points) - 1:
        j = len(points) - 1
        while j > i + 1:
            if _colclear(model, net, layer_name, points[i], points[j], width):
                break
            j -= 1
        path.append(points[j])
        i = j
    return _compact_collinear(path)


def _colclear(model, net, layer_name, a, b, width):
    return model.segment_clear(net, layer_name, a, b, width)


def _compact_collinear(points):
    """Remove collinear grid vertices, forward direction only."""
    out = []
    for point in points:
        while len(out) >= 2:
            a, b = out[-2], out[-1]
            abx, aby = b[0] - a[0], b[1] - a[1]
            bcx, bcy = point[0] - b[0], point[1] - b[1]
            cross = abx * bcy - aby * bcx
            length = math.dist(a, point)
            if length < 1e-12 or abs(cross) > 1e-9 * length or \
                    abx * bcx + aby * bcy < 0:
                break
            out.pop()
        out.append(point)
    return out


def density_order(model, pairs, radius=6.0):
    """Densest endpoint first: long easy runs must not fill a dense cluster's
    space.  Density is counted obstacles near the pair's tighter end."""
    def score(pair):
        ax, ay, bx, by = pair['a'].x, pair['a'].y, pair['b'].x, pair['b'].y
        return -max(len(model._near(ax, ay, radius)),
                    len(model._near(bx, by, radius)))
    return sorted(pairs, key=score)


def repair(board_path, out_path, pairs, *, profiles, class_of=None,
           measure=None, max_seconds_per_pair=30.0, layers=None,
           drc_budget=None):
    """Route open pairs with engine-verified acceptance.

    Acceptance has two halves, because either one alone lies.  The engine
    (refilled, connectivity rebuilt) must see the unconnected count fall --
    fills computed from stale connectivity call joined copper open, and pours
    cleared around new copper call open copper joined.  And the DRC object
    count must not rise past its baseline: a route that *connects* by crossing
    a foreign pad or entering a keepout is not progress, it is a violation.
    ``measure(path) -> {'unconnected': int, 'drc_objects': int}`` is
    injectable for tests; in production it is :func:`autoroute.boards.verify`.
    """
    from . import boards as boards_module
    measure = measure or boards_module.verify
    root = parse(Path(board_path).read_text(encoding='utf-8'))
    model = BoardModel(root, profiles, class_of)
    ordered = density_order(model, pairs)
    out_path = Path(out_path)
    out_path.write_text(dumps(root) + '\n', encoding='utf-8')
    # The project travels with the board: DRC judges by the design's own
    # rules, and a sibling board without its .kicad_pro is judged by
    # defaults (the "via_diameter swarm" the trail produced until the
    # project was copied beside it).
    board_pro = Path(board_path).with_suffix('.kicad_pro')
    out_pro = out_path.with_suffix('.kicad_pro')
    if board_pro.is_file() and not out_pro.is_file():
        shutil.copyfile(board_pro, out_pro)
    base = measure(out_path)
    current = base['unconnected'] if isinstance(base, dict) else base
    if drc_budget is None:
        drc_budget = base.get('drc_objects', -1) if isinstance(base, dict) else -1
    if drc_budget is not None and drc_budget < 0:
        drc_budget = None
    report = {'start': current, 'kept': [], 'failed': [], 'rejected': [],
              'drc_baseline': drc_budget}
    for pair in ordered:
        net = pair['a'].pad.net if pair['a'].pad is not None else None
        net = net or pair.get('net')
        if not net:
            report['failed'].append(('unknown_net', pair))
            continue
        route, diag = connect(model, net, [pair['a']], [pair['b']],
                              max_seconds=max_seconds_per_pair, layers=layers)
        if route is None:
            report['failed'].append((diag.get('result'), net))
            continue
        profile = model.profile_of(net)
        with tempfile.TemporaryDirectory() as tmp:
            trial_root = parse(out_path.read_text(encoding='utf-8'))
            trial = BoardModel(trial_root, profiles, class_of)
            trial.write_route(trial_root, route, net, profile.track_width)
            trial_path = Path(tmp) / 'trial.kicad_pcb'
            # the .kicad_pro beside the board carries its rules; a board
            # measured without its project is judged by defaults, not by
            # its design (the trial's via-diameter swarm was exactly that)
            for sibling in out_path.parent.glob('*.kicad_pro'):
                shutil.copyfile(sibling,
                                trial_path.with_suffix('.kicad_pro'))
            trial_path.write_text(dumps(trial_root) + '\n', encoding='utf-8')
            verdict = measure(trial_path)
            trial_text = trial_path.read_text(encoding='utf-8')
        count = verdict['unconnected'] if isinstance(verdict, dict) else verdict
        drc = verdict.get('drc_objects', -1) if isinstance(verdict, dict) else -1
        if count < current and (drc < 0 or drc <= drc_budget):
            out_path.write_text(trial_text, encoding='utf-8')
            root = parse(out_path.read_text(encoding='utf-8'))
            model = BoardModel(root, profiles, class_of)
            report['kept'].append(net)
            current = count
            drc_budget = max(drc_budget, drc) if drc >= 0 else drc_budget
        else:
            report['rejected'].append(
                (net, {'unconnected': count, 'drc_objects': drc})
                if isinstance(verdict, dict) else net)
    report['end'] = current
    return report

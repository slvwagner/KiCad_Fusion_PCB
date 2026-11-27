"""Route a signal group as one bundle: a shared trunk, parallel tracks, short fanouts.

This is how a person routes a bus (measured on a reference hand route: the
encoder groups run as tight parallel tracks on one face from connector to
connector, with short escapes at each end).  A net-by-net router does the
opposite -- every net picks its own path and the group sprawls.

The method, per group from :mod:`autoroute.groups`:

1. **Trunk ends.**  Outside each component's group pins, along the corridor,
   far enough that the whole bundle fits.
2. **Trunk path.**  The maze searches one *fat* track whose width is the whole
   bundle (``n`` tracks at the rule pitch ``width + clearance``) on one
   layer, so every track offset from its centreline keeps the rules the fat
   track kept.
3. **Tracks.**  The centreline is offset into ``n`` parallel polylines; nets
   take lines in the order their pins sit across the corridor, so the bundle
   does not cross itself.
4. **Fanouts.**  Each pin joins its line end with the short-link maze (both
   faces, vias allowed) -- the class of link the maze is built for.

Each net is written only when both fanouts succeed, and the whole group is
judged like any pass (``links._measure``): the engine's open count strictly
falls, non-silk DRC holds.  Rules come from the project; nothing is relaxed.

CLI: ``python -m kicad_fusion.autoroute.bundle <board> <profile.json> <work> <out_board>``.
"""

import json
import math
import shutil
import sys
import time
from pathlib import Path

from . import AutorouteError, boards, campaign, groups, links, maze, stack
from .. import telemetry

_BUNDLE = '__bundle__'


def offset_polyline(points, d):
    """``points`` shifted ``d`` to the left of travel, corners mitred."""
    if len(points) < 2:
        return list(points)
    normals = []
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        length = math.hypot(x1 - x0, y1 - y0) or 1.0
        normals.append((-(y1 - y0) / length, (x1 - x0) / length))
    out = [(points[0][0] + d * normals[0][0], points[0][1] + d * normals[0][1])]
    for i in range(1, len(points) - 1):
        (ax, ay), (bx, by) = normals[i - 1], normals[i]
        k = 1.0 + ax * bx + ay * by
        mx, my = ((ax + bx) / k, (ay + by) / k) if k > 1e-6 else (ax, ay)
        out.append((points[i][0] + d * mx, points[i][1] + d * my))
    out.append((points[-1][0] + d * normals[-1][0], points[-1][1] + d * normals[-1][1]))
    return out


# 0/45/90-degree legs and point cleaning live in the maze, so every maze
# route gets them (the bundle trunk was the first user).
_clean = clean_points = maze.clean_points
octilinear = maze.octilinear


def chamfer(points, cut, clear=lambda a, b: True):
    """Corners sharper than 45 degrees become two 45-degree bends.

    A bus bends in 45-degree steps, and a mitred parallel offset of a 90-degree
    corner pokes 41 % beyond a round-joined envelope.  Each such corner is cut
    ``cut`` back along both legs (at most half of either leg) when
    ``clear(a, b)`` accepts the three new legs; otherwise it stays.
    """
    pts = list(points)
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        a, b, c = out[-1], pts[i], pts[i + 1]
        u = (b[0] - a[0], b[1] - a[1])
        v = (c[0] - b[0], c[1] - b[1])
        lu, lv = math.hypot(*u), math.hypot(*v)
        if lu < 1e-9 or lv < 1e-9:
            out.append(b)
            continue
        turn = math.degrees(math.acos(max(-1.0, min(1.0, (u[0] * v[0] + u[1] * v[1]) / (lu * lv)))))
        if turn <= 45.0 + 1e-6:
            out.append(b)
            continue
        k = min(cut, lu / 2, lv / 2)
        p = (b[0] - u[0] / lu * k, b[1] - u[1] / lu * k)
        q = (b[0] + v[0] / lv * k, b[1] + v[1] / lv * k)
        if clear(a, p) and clear(p, q) and clear(q, c):
            out.extend([p, q])
        else:
            out.append(b)
    out.append(pts[-1])
    return clean_points(out)


def _trunk_end(pins, toward, half, margin, pad_reach=1.0, box=None):
    """The exit point only (see :func:`_exit`)."""
    return _exit(pins, toward, half, margin, pad_reach, box)[0]


def _exit(pins, toward, half, margin, pad_reach=1.0, box=None):
    """Where the bundle leaves a component: square off its pin field, toward the other end.

    A bundle leaves a pin row at right angles, through the thin side of the
    component's pad field (``box``: all its pads, not only the group's -- a
    trunk end between a connector's other pins is no exit).  Measured on the
    first run: leaving along the corridor direction put the trunk end inside a
    single-row connector's own pin row.  The thin axis wins when the other end
    lies beyond it; otherwise the other axis.
    """
    xs, ys = [p[0] for p in pins], [p[1] for p in pins]
    cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
    bx = box or (min(xs), min(ys), max(xs), max(ys))
    options = []
    for axis, (lo, hi), c, t in ((0, (bx[0], bx[2]), cx, toward[0]),
                                 (1, (bx[1], bx[3]), cy, toward[1])):
        sign = 1.0 if t >= c else -1.0
        edge = hi if sign > 0 else lo
        clear = pad_reach + half + margin
        target = edge + sign * clear
        beyond = (t - target) * sign > 0
        options.append((not beyond, hi - lo, axis, target))
    _blocked, _extent, axis, target = min(options)
    c = cx if axis == 0 else cy
    sign = 1.0 if target >= c else -1.0
    point = (target, cy) if axis == 0 else (cx, target)
    direction = (sign, 0.0) if axis == 0 else (0.0, sign)
    return point, direction


def exit_kind(centre, pins):
    """``'square'`` when the pins spread across the first leg, else ``'staircase'``."""
    (x0, y0), (x1, y1) = centre[0], centre[1]
    length = math.hypot(x1 - x0, y1 - y0) or 1.0
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    along = [(p[0] - x0) * ux + (p[1] - y0) * uy for p in pins.values()]
    across = [(p[0] - x0) * -uy + (p[1] - y0) * ux for p in pins.values()]
    return 'square' if max(across) - min(across) >= max(along) - min(along) else 'staircase'


def assign(centre, pins, pitch):
    """``{net: offset}`` -- which parallel line each net takes, from its pin.

    Two exits, told apart by how the pins spread against the first leg:

    - **square** (pins spread across the leg): the order across is the pins'
      order across, so each pin drops straight into its own line;
    - **staircase** (pins spread along the leg -- the bundle runs beside the
      row): the pin furthest along the travel takes the line nearest the row,
      the next pin the next line out, so every line starts under its own pin
      and no fanout crosses another line.  This is the hand-routed form
      measured on the reference route.

    Offsets are left of travel, ``pitch`` apart, centred on the trunk.
    """
    (x0, y0), (x1, y1) = centre[0], centre[1]
    length = math.hypot(x1 - x0, y1 - y0) or 1.0
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    nx, ny = -uy, ux
    along = {k: (p[0] - x0) * ux + (p[1] - y0) * uy for k, p in pins.items()}
    across = {k: (p[0] - x0) * nx + (p[1] - y0) * ny for k, p in pins.items()}
    n = len(pins)
    slots = [(i - (n - 1) / 2) * pitch for i in range(n)]
    if exit_kind(centre, pins) == 'square':
        ordered = sorted(pins, key=lambda k: across[k])
        return dict(zip(ordered, slots))
    row_side = 1.0 if sum(across.values()) >= 0 else -1.0
    ordered = sorted(pins, key=lambda k: -along[k])          # furthest along first
    nearest_first = sorted(slots, key=lambda s: -s * row_side)
    return dict(zip(ordered, nearest_first))


def trim_to_pin(line, pin, at_start, clear=None):
    """Start (or end) the line under its pin when the pin lies along its end leg.

    A staircase line begins where its pin drops onto it; the parallel lines
    of a square exit already end side by side and are left alone when the pin
    projects outside the leg.  Shortening stays inside the envelope the trunk
    was cleared in; *extending* back leaves it, so an extension is kept only
    when ``clear(a, b)`` accepts it (measured: at a BGA the "pins" are a ball
    field, and extensions ran across other nets' escapes -- "line blocked"
    for whole groups).  Otherwise the line ends at the trunk and the fanout
    bridges the rest.
    """
    pts = list(line) if at_start else list(reversed(line))
    if len(pts) < 2:
        return list(line)
    (x0, y0), (x1, y1) = pts[0], pts[1]
    length = math.hypot(x1 - x0, y1 - y0) or 1.0
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    t = (pin[0] - x0) * ux + (pin[1] - y0) * uy
    if 0.0 < t < length - 1e-6:
        pts[0] = (x0 + ux * t, y0 + uy * t)
    elif t < 0.0:
        back = (x0 + ux * t, y0 + uy * t)                     # extend back under the pin
        if clear is None or clear(back, (x0, y0)):
            pts[0] = back
    return pts if at_start else list(reversed(pts))


def _funnel(box, point, direction, width, clearance):
    """The square exit's convergence zone as one swept segment ``(a, b, width)``.

    From just outside the pin field's edge to the trunk end, ``width`` wide
    across the exit (the pins' spread).  Swept from ``clearance`` beyond the
    pad edge so the group's own lands are not inside it.
    """
    dx, dy = direction
    if dx:
        edge = box[2] if dx > 0 else box[0]
        start = (edge + dx * (clearance + width / 2), point[1])
    else:
        edge = box[3] if dy > 0 else box[1]
        start = (point[0], edge + dy * (clearance + width / 2))
    # a swept segment's round caps reach width/2 past each end
    if (point[0] - start[0]) * dx + (point[1] - start[1]) * dy <= 0:
        return None
    return (start, point, width)


def _pin_layers_first(model, group, layers):
    """Layers every group pad reaches first, in board order, then the rest.

    A bundle on a face its pins are not on needs a via per fanout between
    lines one pitch apart, which does not fit (measured: a top-face trunk to
    a bottom-only connector closed 1 of 6).  Among reachable layers the first
    that routes wins; length does not override reach.
    """
    members = set(group['order'])
    refs = set(group['refs'])
    pads = [p for p in model.pads if p.net in members and p.label.split('.')[0] in refs]
    # an escaped pin reaches every layer its via spans (through vias: all)
    reach = [l for l in layers if all(l in p.layers or '*.Cu' in p.layers
                                      or escape_vias(model, p) for p in pads)]
    return reach + [l for l in layers if l not in reach]


def plan_trunk(model, group, pins, width, pitch, layers, step, max_seconds, margins,
               clearance=0.2):
    """The fat centreline ``(layer, points, end_a, end_b)`` or ``None`` with reasons."""
    n = len(group['order'])
    half = ((n - 1) * pitch + width) / 2
    refs = group['refs']
    pa = [(x, y) for net in group['order'] for r, _n, x, y in pins[net] if r == refs[0]]
    pb = [(x, y) for net in group['order'] for r, _n, x, y in pins[net] if r == refs[-1]]
    ca = (sum(p[0] for p in pa) / len(pa), sum(p[1] for p in pa) / len(pa))
    cb = (sum(p[0] for p in pb) / len(pb), sum(p[1] for p in pb) / len(pb))
    def box(ref):
        # the real pad outlines (a connector land can be 6 mm long -- measured:
        # a box of pad centres put the trunk end on the lands themselves)
        edges = []
        for p in model.pads:
            if p.label.split('.')[0] != ref:
                continue
            t = math.radians(p.rot)
            hx = abs(p.size_x / 2 * math.cos(t)) + abs(p.size_y / 2 * math.sin(t))
            hy = abs(p.size_x / 2 * math.sin(t)) + abs(p.size_y / 2 * math.cos(t))
            edges.append((p.x - hx, p.y - hy, p.x + hx, p.y + hy))
        return (min(e[0] for e in edges), min(e[1] for e in edges),
                max(e[2] for e in edges), max(e[3] for e in edges))

    fat = model.profile_of(_BUNDLE).track_width

    def spread(pts, direction):
        # pin spread across the exit: the fanouts converge over that much
        along = [p[1] if direction[0] else p[0] for p in pts]
        return max(along) - min(along)

    tries, best = [], None
    def ends_for(shape, margin):
        ends = []
        for pts, toward, ref in ((pa, cb, refs[0]), (pb, ca, refs[-1])):
            _p, d = _exit(pts, toward, half, 0.0, clearance, box(ref))
            if shape == 'square':
                # leave square to the pin row: room for the fanouts to
                # converge at 45 degrees, then an exit leg
                room = max(0.0, (spread(pts, d) - 2 * half) / 2)
                point, d = _exit(pts, toward, half, margin + room, clearance, box(ref))
                ends.append((point, (point[0] + d[0] * (half + 1.0),
                                     point[1] + d[1] * (half + 1.0)),
                             _funnel(box(ref), point, d, spread(pts, d) + width, clearance)))
            else:
                # just outside the pins; the search picks the first leg,
                # often along the row (the staircase, :func:`assign`)
                point, d = _exit(pts, toward, half, margin, clearance, box(ref))
                ends.append((point, point, None))
        return ends

    # reach before shape before margin: a face the pins are on beats a
    # prettier exit on a face they are not on
    for layer in _pin_layers_first(model, group, layers):
        for shape in ('square', 'tight'):
            for margin in margins:
                (a, a2, fa), (b, b2, fb) = ends_for(shape, margin)
                # the fanouts of a square exit converge in a funnel between
                # the pins and the trunk; foreign copper there kills them
                # (measured: a second connector row inside the funnel)
                if any(f and not model.segment_clear(_BUNDLE, layer, f[0], f[1], f[2])
                       for f in (fa, fb)):
                    tries.append({'margin': margin, 'shape': shape, 'layer': layer,
                                  'result': 'funnel_blocked'})
                    continue
                if not ((a == a2 or model.segment_clear(_BUNDLE, layer, a, a2, fat))
                        and (b == b2 or model.segment_clear(_BUNDLE, layer, b2, b, fat))):
                    tries.append({'margin': margin, 'shape': shape, 'layer': layer,
                                  'result': 'exit_leg_blocked'})
                    continue
                start = maze.Terminal(a2[0], a2[1], layer, None, step)
                end = maze.Terminal(b2[0], b2[1], layer, None, step)
                route, diag = maze.connect(model, _BUNDLE, [start], [end], step=step,
                                           max_seconds=max_seconds, layers=[layer])
                tries.append({'margin': margin, 'shape': shape, 'layer': layer,
                              'result': diag.get('result')})
                if route is None:
                    continue
                pts = _clean([a] + [p for _l, path in route.paths for p in path] + [b])
                pts = octilinear(pts, lambda p, q, layer=layer: model.segment_clear(
                    _BUNDLE, layer, p, q, fat))
                pts = chamfer(pts, half, lambda p, q, layer=layer: model.segment_clear(
                    _BUNDLE, layer, p, q, fat))
                length = sum(math.dist(p, q) for p, q in zip(pts, pts[1:]))
                return (layer, pts, a, b, length), tries
    return best, tries
    return best, tries


def _fanout(model, net, ref, end, layer, layers, width, reach=3.0, seconds=20.0):
    """Short link from ``ref``'s pad of ``net`` to a line end, in a window around both.

    Called twice per end at most: a tight window first (a straight drop), then
    a wide one with time for a via -- the far row of a two-row header is only
    reached by hopping the near row on the other face (the hand route does
    exactly that).
    """
    pad = next(p for p in model.pads if p.net == net and p.label.split('.')[0] == ref)
    goal = maze.Terminal(end[0], end[1], layer, None, width / 2)
    box = (min(pad.x, end[0]) - reach, min(pad.y, end[1]) - reach,
           max(pad.x, end[0]) + reach, max(pad.y, end[1]) + reach)
    # An escaped pin (a BGA ball with its dogbone) starts from its escape via
    # too, on every layer: an interior ball has no single-layer way out,
    # the via is its exit (skills/bga-fanout).
    escapes = [maze.Terminal(v.x, v.y, l, None, v.radius) for v in escape_vias(model, pad)
               for l in layers]
    for seed in [l for l in layers if l in pad.layers or '*.Cu' in pad.layers]:
        starts = [maze.Terminal(pad.x, pad.y, seed, pad)] + escapes
        done, _diag = maze.connect(model, net, starts, [goal],
                                   step=0.05, max_seconds=seconds, window=box, layers=layers)
        if done is not None:
            return done
    return None


def escape_vias(model, pad, reach_mm=1.5):
    """Same-net vias close to ``pad`` -- its escape (dogbone) vias."""
    return [v for v in model.vias if v.net == pad.net
            and math.hypot(v.x - pad.x, v.y - pad.y) <= reach_mm]


OPTIONS = {'min_size': 3, 'trunk_step': 0.5, 'trunk_seconds': 180.0,
           'fanout_seconds': 20.0, 'wide_fanout_seconds': 90.0, 'wide_budget_seconds': 300.0,
           'max_refs': 6}


def options(profile):
    """The profile's ``bundle`` setting over :data:`OPTIONS`.

    ``"bundle": false`` turns the pass off (the pipeline's decision);
    ``true`` or absent takes the defaults; a dict overrides any of them --
    search budgets are preferences, never rules.
    """
    given = (profile or {}).get('bundle')
    out = dict(OPTIONS)
    if isinstance(given, dict):
        unknown = set(given) - set(OPTIONS)
        if unknown:
            raise AutorouteError('unknown bundle option(s): ' + ', '.join(sorted(unknown)))
        out.update(given)
    return out


def bundle_layers(board, profile):
    """Layers a bundle may use: the board's signal layers in the profile's order.

    A plane layer (declared ``power`` in the board's layer table) is never a
    routing layer for a bundle or its fanouts -- routing practice: tracks on a
    plane slit the pour into islands.  If the board declares nothing else,
    nothing is excluded.
    """
    layers = stack.copper_layers(board)
    planes = set(stack.plane_layers(board))
    signal = [l for l in layers if l not in planes] or layers
    order = [stack.resolve_layer(n, board) for n in (profile or {}).get('layer_order') or []]
    return [l for l in order if l in signal] + [l for l in signal if l not in order]


def without_nets(pads_by_net, exclude):
    """``pads_by_net`` minus the excluded nets (the bundle pass's net selection)."""
    exclude = set(exclude)
    return {net: pads for net, pads in pads_by_net.items() if net not in exclude}


@telemetry.routing_pass('autoroute.bundle')
def route(board_path, work, out_board, profile, only=None, exclude=()):
    """Bundle-route every two-component signal group; return ``(code, report)``.

    Only groups between exactly two components are bundled: a group that also
    reaches a third part (a shared bus to several devices) would leave the
    middle parts unconnected, so it is listed as ``skipped`` and left to the
    general passes.

    ``exclude`` -- nets that are not this pass's to route (a pair already
    routed as a pair).  Groups are read from pads alone, so without it a
    routed net would get a second route on top of its own (same-net copper
    never blocks a line).  Excluded nets leave their group; what remains is
    bundled around their copper like around any other net's.
    """
    from ..ir.sexpr import dumps, parse
    from ..review.playground import copy_electronics
    board_path, work, out_board = Path(board_path), Path(work), Path(out_board)
    if out_board.resolve() == board_path.resolve():
        raise AutorouteError('the bundled board must not overwrite its input')
    rules = campaign.project_rules(board_path)
    width, clearance = rules['track_width'], rules['clearance']
    pitch = width + clearance + 0.01          # 0.01: four-decimal rounding head-room
    opts = options(profile)
    step, max_seconds = opts['trunk_step'], opts['trunk_seconds']
    layers = bundle_layers(board_path, profile)
    work.mkdir(parents=True, exist_ok=True)
    current = work / 'input' / board_path.name
    copy_electronics(board_path.parent, current.parent)
    state, _drc = links._measure(current, current.parent / 'drc.json')
    accepted_board = None                 # the last accepted board; the input until one is
    report = {'schema_version': 1, 'rules': rules, 'pitch': pitch,
              'input': {'path': str(board_path), 'sha256': campaign.sha(board_path)},
              'baseline': state, 'groups': []}
    pins = without_nets(groups.pads_by_net(board_path), exclude)
    candidates = [g for g in groups.find(board_path, profile, min_size=opts['min_size'],
                                         max_refs=opts['max_refs'], nets=pins)
                  if not only or set(only) & set(g['refs'])]
    found = [g for g in candidates if len(g['refs']) == 2]
    report['skipped'] = [{'refs': g['refs'], 'nets': g['nets'],
                          'reason': 'more than two components'}
                         for g in candidates if len(g['refs']) != 2]

    def base(width_):
        return maze.Profile(track_width=width_, clearance=clearance,
                            hole_clearance=rules['hole_clearance'],
                            drill_clearance=rules['hole_to_hole'],
                            via_drill=rules['via_drill'], via_diameter=rules['via_diameter'], edge_clearance=rules.get('edge_clearance'))

    for gi, group in enumerate(found):
        n = len(group['order'])
        # The lines are offset with mitred corners; at a 45-degree bend the
        # outer line's corner sits 1/cos(22.5) further out than a round-joined
        # fat track covers (measured: "line blocked" after a clear trunk on
        # the six-layer board).  The search width covers the mitre, and
        # sharper corners are chamfered to two 45-degree bends (chamfer()).
        fat = ((n - 1) * pitch) / math.cos(math.radians(22.5)) + width
        tree = parse(current.read_text(encoding='utf-8'))
        model = maze.BoardModel(tree, {'Default': base(width), 'Bundle': base(fat)},
                                class_of={_BUNDLE: 'Bundle'})
        entry = {'refs': group['refs'], 'nets': group['order'], 'fat_width': round(fat, 3)}
        trunk, tries = plan_trunk(model, group, pins, width, pitch, layers, step,
                                  max_seconds, margins=(1.0, 2.5, 5.0), clearance=clearance)
        entry['trunk_tries'] = tries
        if trunk is None:
            entry['verdict'] = 'no_trunk'
            report['groups'].append(entry)
            continue
        layer, centre, a, b, length = trunk
        entry.update(layer=layer, trunk_mm=round(length, 2), centre=centre)
        ref_a, ref_b = group['refs'][0], group['refs'][-1]
        pin_a = {net: next((x, y) for r, _n, x, y in pins[net] if r == ref_a) for net in group['order']}
        pin_b = {net: next((x, y) for r, _n, x, y in pins[net] if r == ref_b) for net in group['order']}
        offsets = assign(centre, pin_a, pitch)
        lines = {}
        for net, off in offsets.items():
            line = offset_polyline(centre, off)
            ok = (lambda a, b, net=net: model.segment_clear(net, layer, a, b, width))
            if exit_kind(centre, pin_a) == 'staircase':
                line = trim_to_pin(line, pin_a[net], at_start=True, clear=ok)
            if exit_kind(centre[::-1], pin_b) == 'staircase':
                line = trim_to_pin(line, pin_b[net], at_start=False, clear=ok)
            lines[net] = line
        nets = sorted(offsets, key=lambda k: offsets[k])
        entry['offsets'] = offsets
        entry['exits'] = [exit_kind(centre, pin_a), exit_kind(centre[::-1], pin_b)]
        written, failed, fans = [], [], {}
        # 1. every parallel line first -- a fanout written before its
        #    neighbours' lines walls them off (measured: 4 of 6 lines refused)
        tree_ = parse(current.read_text(encoding='utf-8'))
        m = maze.BoardModel(tree_, {'Default': base(width)})
        for net in nets:
            line = lines[net]
            if all(m.segment_clear(net, layer, p, q, width) for p, q in zip(line, line[1:])):
                m.write_route(tree_, maze.Route(paths=[(layer, line)], vias=[]), net, width)
            else:
                failed.append(net)
                print('bundle: %s line blocked' % net, file=sys.stderr, flush=True)
        m = maze.BoardModel(tree_, {'Default': base(width)})
        lines_board = work / ('group-%02d' % gi) / 'lines' / board_path.name
        copy_electronics(current.parent, lines_board.parent)
        lines_board.write_text(dumps(tree_) + '\n', encoding='utf-8')   # evidence: lines only
        # 2. fanouts into the line ends, each against every line and fanout so far.
        # The wide retry (time for a via hop) shares one budget per group:
        # measured, failed 90 s retries made a 5-minute pass take 20.
        wide_left = opts['wide_budget_seconds']
        for net in [x for x in nets if x not in failed]:
            line, fan = lines[net], []
            for ref, end in ((ref_a, line[0]), (ref_b, line[-1])):
                done = _fanout(m, net, ref, end, layer, layers, width,
                               seconds=opts['fanout_seconds'])
                if done is None and wide_left > 0:
                    began = time.perf_counter()
                    done = _fanout(m, net, ref, end, layer, layers, width, reach=6.0,
                                   seconds=min(opts['wide_fanout_seconds'], wide_left))
                    wide_left -= time.perf_counter() - began
                if done is None:
                    break
                fan.append(done)
            if len(fan) == 2:
                for done in fan:
                    m.write_route(tree_, done, net, width)
                m = maze.BoardModel(tree_, {'Default': base(width)})
                fans[net] = fan
                written.append(net)
            else:
                failed.append(net)
            print('bundle: %s %s' % (net, 'written' if len(fan) == 2 else 'fanout failed'),
                  file=sys.stderr, flush=True)
        # 3. the board gets only complete nets: line plus both fanouts
        final = parse(current.read_text(encoding='utf-8'))
        fm = maze.BoardModel(final, {'Default': base(width)})
        for net in written:
            fm.write_route(final, maze.Route(paths=[(layer, lines[net])], vias=[]), net, width)
            for done in fans[net]:
                fm.write_route(final, done, net, width)
        if written:
            current_next = work / ('group-%02d' % gi) / board_path.name
            copy_electronics(current.parent, current_next.parent)
            current_next.write_text(dumps(final) + '\n', encoding='utf-8')
            current = current_next
        entry.update(written=written, failed=failed)
        after, _ = links._measure(current, current.parent / 'drc.json')
        entry['after'] = after
        # the same three clauses as the sibling passes: a falling total can hide a pour
        # or net split elsewhere, so no net may be opened
        before_board = accepted_board if accepted_board is not None else work / 'input' / board_path.name
        clusters = boards.clusters_differ(boards.net_clusters(before_board), boards.net_clusters(current))
        clauses = {'unconnected_falls': after['unconnected'] < state['unconnected'],
                   'non_silk_held': after['non_silk'] <= state['non_silk'],
                   'no_net_opened': not clusters['opened'] and not clusters['only_before']}
        entry['clauses'] = clauses
        if written and all(clauses.values()):
            entry['verdict'] = 'accepted'
            state = after
            accepted_board = current
        else:
            entry['verdict'] = 'rejected'
            current = work / 'input' / board_path.name if not report.get('accepted_board') \
                else Path(report['accepted_board'])
        if entry['verdict'] == 'accepted':
            report['accepted_board'] = str(accepted_board)
        report['groups'].append(entry)
    report['final'] = state
    if report.get('accepted_board'):
        out_board.parent.mkdir(parents=True, exist_ok=True)
        copy_electronics(Path(report['accepted_board']).parent, out_board.parent)
        src = Path(report['accepted_board'])
        if src.name != out_board.name:
            shutil.copyfile(src, out_board)
        report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
    report['verdict'] = 'bundled' if report.get('accepted_board') else 'no_group_bundled'
    (work / 'bundle.json').write_text(json.dumps(report, indent=1, default=str) + '\n',
                                      encoding='utf-8')
    return (0 if report.get('accepted_board') else 5), report


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 4:
        print(__doc__.strip().splitlines()[-1])
        return 2
    profile = json.loads(Path(argv[1]).read_text(encoding='utf-8-sig'))
    code, report = route(argv[0], argv[2], argv[3], profile)
    for g in report['groups']:
        print(json.dumps({k: g.get(k) for k in ('refs', 'layer', 'trunk_mm', 'written',
                                                'failed', 'verdict', 'after')}))
    return code


if __name__ == '__main__':
    sys.exit(main())

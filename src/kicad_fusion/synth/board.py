"""Synthesize a board from a resolved spec: place footprints, route the copper.

This is the board half of the vertical slice.  The schematic half proves the
connectivity is what the spec asked for; this half places the real footprints and
draws the copper that joins them, so KiCad's own DRC can judge the result -- zero
violations and zero unconnected items, not merely a file that loads.

**One row, two layers.**  Footprints are laid left to right in a single row with a
fixed pitch.  Every net is routed as an orthogonal tree on ``F.Cu``, and a net
that would otherwise cross another drops to ``B.Cu`` through vias -- the standard
two-layer escape, which is what makes the routing robust to any placement instead
of relying on a hand-tuned order that happens to be planar.

**The router blocks foreign copper, and nothing else.**  A pad is a rectangle of
copper; a track must stay a clearance-plus-half-width away from every pad of a
different net, and a full track-width away from another net's track.  Both are
modelled as blocked grid cells, so a crossing is impossible on the same layer --
the search simply has no route through it and must use the other layer.  The pads
of the net being routed are the *targets*, not obstacles, so a track reaches its
own land.

Clearance is never relaxed to make a route fit.  If a net cannot route at the
declared clearance and width, the build fails and says so, rather than nudging the
rule down to obtain a pass.
"""

import collections
import heapq
import math

from ..libs.footprint_index import FootprintIndex

__all__ = ['BoardError', 'GRID', 'TRACK_WIDTH', 'CLEARANCE', 'PITCH',
           'build_board', 'place', 'route']

# Routing grid (10 mil) and the design rules every synthesized board declares.
# These are the *same* rules the gate diffs against the previous run, so a change
# here is a visible, deliberate edit rather than a silent relaxation.
GRID = 0.254
TRACK_WIDTH = 0.25
CLEARANCE = 0.20
VIA_DIAMETER = 0.8
VIA_DRILL = 0.4

# How far a track centre must stay from foreign pad copper: the clearance plus the
# track's own half width, so the copper-to-copper gap is exactly CLEARANCE.
PAD_STANDOFF = CLEARANCE + TRACK_WIDTH / 2.0

# Footprints in a row, this far apart.  Generous so a part's courtyard never
# overlaps its neighbour's and the router has room around each land.
PITCH = 12.7

# Board outline margin around the placed pads, in millimetres.
MARGIN = 5.0

# Layer indices in the router's state space, and the extra cost of a via (so a
# route that can stay on one layer does).
_LAYER_F = 0
_LAYER_B = 1
_VIA_COST = 3

_LAYER_NAMES = {_LAYER_F: 'F.Cu', _LAYER_B: 'B.Cu'}

# Minimum centre-to-centre separations the router must honour for a via.  A via is
# wider than a track, so it keeps a bigger berth: its copper is a circle of radius
# VIA_DIAMETER/2, and the figure below already includes that radius.
_VIA_TO_TRACK = VIA_DIAMETER / 2.0 + TRACK_WIDTH / 2.0 + CLEARANCE  # 0.725
_VIA_TO_PAD = VIA_DIAMETER / 2.0 + CLEARANCE                        # 0.600
_VIA_TO_VIA = VIA_DIAMETER + CLEARANCE                              # 1.000


class BoardError(RuntimeError):
    """Raised when a board cannot be synthesized -- never a silent partial board."""


def _to_cell(millimetres):
    return int(round(float(millimetres) / GRID))


def _to_mm(cell):
    return round(cell * GRID, 4)


def place(resolution):
    """Order the components into a row that follows the signal flow.

    The order is a *chain through the signal nets*, with the ground/power bus left
    out of the ordering: the bus is the net with the most terminals, and it runs
    the length of the board regardless, so it cannot tell one end of the chain
    from the other.  The chain starts at an end -- the part with the fewest
    signal-net neighbours -- and each next part is the one sharing the most signal
    nets with the last placed, ties broken by name.  Placement carries no
    correctness; it only decides how short the copper comes out, but a bad order
    still routes now that a second layer is available, so it is a readability
    decision and nothing more.
    """
    components = resolution['components']
    incidence = {ref: set() for ref in components if components[ref]['footprint']}
    terminal_counts = collections.Counter()
    for net in resolution['nets']:
        count = 0
        for terminal in net['terminals']:
            if terminal['number'] is None:
                continue
            count += 1
            if terminal['ref'] in incidence:
                incidence[terminal['ref']].add(net['name'])
        terminal_counts[net['name']] += count

    bus = terminal_counts.most_common(1)[0][0] if terminal_counts else None

    def signal(ref):
        return incidence.get(ref, set()) - {bus}

    refs = sorted(incidence)
    if len(refs) <= 1:
        return refs

    def neighbours(ref):
        mine = signal(ref)
        return {other for other in refs if other != ref and signal(other) & mine}

    start = min(refs, key=lambda ref: (len(neighbours(ref)), len(signal(ref)), ref))
    ordered = [start]
    remaining = set(refs) - {start}
    while remaining:
        last = ordered[-1]
        mine = signal(last)
        chosen = min(remaining, key=lambda ref: (-len(signal(ref) & mine), ref))
        remaining.remove(chosen)
        ordered.append(chosen)
    return ordered


def _pad_cells(centre_x, centre_y, width, height, standoff=PAD_STANDOFF):
    """The grid cells a pad's copper occupies, plus its standoff halo."""
    half_w = width / 2.0 + standoff
    half_h = height / 2.0 + standoff
    x0 = math.floor((centre_x - half_w) / GRID)
    x1 = math.ceil((centre_x + half_w) / GRID)
    y0 = math.floor((centre_y - half_h) / GRID)
    y1 = math.ceil((centre_y + half_h) / GRID)
    return {(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)}


def _disk(cx, cy, radius):
    """Grid cells whose centre lies within ``radius`` mm of ``(cx, cy)`` mm."""
    x0 = math.floor((cx - radius) / GRID)
    x1 = math.ceil((cx + radius) / GRID)
    y0 = math.floor((cy - radius) / GRID)
    y1 = math.ceil((cy + radius) / GRID)
    return {(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)}


def _pad_layers(pad):
    """The copper layers a pad reaches, as router layer indices."""
    names = set(pad.layers)
    out = set()
    if 'F.Cu' in names or '*.Cu' in names:
        out.add(_LAYER_F)
    if 'B.Cu' in names or '*.Cu' in names:
        out.add(_LAYER_B)
    return out or {_LAYER_F}


def _dilate(cells):
    """A track's cells plus their eight neighbours, so tracks keep their distance.

    ``cells`` are ``(layer, x, y)``; the halo stays on the same layer, because
    copper on different layers does not collide.
    """
    out = set(cells)
    for layer, x, y in cells:
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                out.add((layer, x + dx, y + dy))
    return out


def _astar(start, targets, blocked, via_blocked=frozenset()):
    """A shortest path from ``start`` to any ``(layer, x, y)`` in ``targets``.

    States are ``(layer, x, y)``: a step moves one cell on the same layer, or a
    via (cost ``_VIA_COST``) flips the layer in place.  A track centre must avoid
    ``blocked``; a via centre -- a wider feature -- must also avoid
    ``via_blocked``.  No distance heuristic, on purpose: a shortest-path answer is
    deterministic and does not depend on an estimate that could prefer one tie
    over another.
    """
    queue = [(0, start)]
    best = {start: 0}
    came_from = {}
    while queue:
        cost, here = heapq.heappop(queue)
        if cost != best.get(here):
            continue
        if here in targets:
            path = [here]
            while here in came_from:
                here = came_from[here]
                path.append(here)
            return path[::-1]
        layer, x, y = here
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            step = (layer, x + dx, y + dy)
            if step in blocked:
                continue
            if not (-400 <= step[1] <= 800 and -400 <= step[2] <= 800):
                continue
            total = cost + 1
            if total < best.get(step, 10 ** 9):
                best[step] = total
                came_from[step] = here
                heapq.heappush(queue, (total, step))
        other = (1 - layer, x, y)
        if other not in blocked and (x, y) not in via_blocked:
            total = cost + _VIA_COST
            if total < best.get(other, 10 ** 9):
                best[other] = total
                came_from[other] = here
                heapq.heappush(queue, (total, other))
    raise BoardError(f'no route from {start} to {sorted(targets)[:4]}')


def _merge(path):
    """Collapse a same-layer cell run into straight ``(start, end)`` segments."""
    if len(path) < 2:
        return []
    segments = []
    start = path[0]
    previous = path[0]
    direction = None
    for point in path[1:]:
        step = (point[0] - previous[0], point[1] - previous[1])
        if direction is None:
            direction = step
        elif step != direction:
            segments.append((start, previous))
            start = previous
            direction = step
        previous = point
    segments.append((start, previous))
    return segments


def _emit(path, tracks, vias, net):
    """Turn a routed ``(layer, x, y)`` path into tracks and vias."""
    runs = []
    for cell in path:
        if runs and runs[-1][0] == cell[0]:
            runs[-1][1].append(cell)
        else:
            runs.append((cell[0], [cell]))
    for layer, cells in runs:
        layer_name = _LAYER_NAMES[layer]
        for a, b in _merge([(x, y) for _, x, y in cells]):
            tracks.append({
                'start': (_to_mm(a[0]), _to_mm(a[1])),
                'end': (_to_mm(b[0]), _to_mm(b[1])),
                'net': net, 'layer': layer_name, 'width': TRACK_WIDTH,
            })
    for index in range(len(runs) - 1):
        _, cells = runs[index]
        cell = cells[-1]
        vias.append({'x': _to_mm(cell[1]), 'y': _to_mm(cell[2]), 'net': net})


def route(net_pads, pads, nets_of_pad):
    """Route every net; returns ``(tracks, vias)``.

    ``net_pads`` is ``{net name: [(ref, number, x, y), ...]}`` with absolute pad
    centres; ``pads`` is ``{(ref, number): PadDef}`` (absolute); ``nets_of_pad``
    maps a pad key to its net.  Nets are routed largest first, because the biggest
    net is the one most likely to be walled in by the others.  A net routes against
    everything previously routed, never against itself, so a later segment may run
    along the same net's earlier copper.
    """
    # Pad copper (for via spacing) and pad standoff (for track spacing), per layer.
    pad_copper = {}
    pad_standoff = {}
    for (ref, num), pad in pads.items():
        copper = _pad_cells(pad.x, pad.y, pad.width, pad.height, standoff=0.0)
        pad_copper[(ref, num)] = copper
        cells = _pad_cells(pad.x, pad.y, pad.width, pad.height)
        for layer in _pad_layers(pad):
            pad_standoff.setdefault((ref, num), set()).update(
                (layer, x, y) for x, y in cells)

    order = sorted(net_pads, key=lambda name: (-len(net_pads[name]), name))
    track_centers = set()  # (layer, x, y) of every track routed so far
    via_centers = set()    # (x, y) of every via routed so far
    tracks = []
    vias = []
    for net in order:
        members = net_pads[net]
        starts = []
        for (ref, num, x, y) in members:
            layer = _LAYER_F if _LAYER_F in _pad_layers(pads[(ref, num)]) else _LAYER_B
            starts.append((layer, _to_cell(x), _to_cell(y)))

        foreign_standoff = set().union(
            *(pad_standoff[key] for key in pad_standoff
              if nets_of_pad[key] != net)) if pad_standoff else set()
        # A via must not sit on any pad -- foreign or own -- because its drill
        # would land in a through-hole pad's hole (or, on a foreign land, violate
        # clearance).  An own SMD land may host a via: same net, no hole.
        foreign_copper = set().union(
            *(pad_copper[key] for key in pad_copper
              if nets_of_pad[key] != net)) if pad_copper else set()
        own_th_copper = set().union(
            *(pad_copper[key] for key in pad_copper
              if nets_of_pad[key] == net and pads[key].drill is not None)) \
            if pad_copper else set()

        # A track centre keeps a full track-width-plus-clearance from foreign pads
        # and tracks, and a via-sized berth from foreign vias.
        blocked = set(foreign_standoff) | _dilate(track_centers)
        for x, y in via_centers:
            for layer in (_LAYER_F, _LAYER_B):
                blocked |= {(layer, cx, cy)
                            for cx, cy in _disk(x * GRID, y * GRID, _VIA_TO_TRACK)}

        # A via centre keeps a larger berth: its own copper radius plus clearance
        # from foreign pads and through-hole lands, and from foreign tracks/vias.
        via_blocked = set()
        for cx, cy in foreign_copper | own_th_copper:
            via_blocked |= _disk(cx * GRID, cy * GRID, _VIA_TO_PAD)
        for layer, x, y in track_centers:
            via_blocked |= _disk(x * GRID, y * GRID, _VIA_TO_TRACK)
        for x, y in via_centers:
            via_blocked |= _disk(x * GRID, y * GRID, _VIA_TO_VIA)

        tree = {starts[0]}
        for start in starts[1:]:
            if start in tree:
                continue
            path = _astar(start, tree, blocked, via_blocked)
            tree |= set(path)
            track_centers |= set(path)
            for layer, x, y in path:
                if (1 - layer, x, y) in path:
                    via_centers.add((x, y))
            _emit(path, tracks, vias, net)
    return tracks, vias


def build_board(spec, resolution, footprints=None):
    """Assemble the whole board model: footprints, nets, tracks, vias and outline.

    ``footprints`` is a :class:`FootprintIndex`; when omitted, the installed
    libraries are indexed -- which is the slow path, and the reason a caller that
    already holds an index passes it in.
    """
    if not resolution.get('ok'):
        raise BoardError('the spec did not resolve; there is no board to build')
    footprints = footprints if footprints is not None else FootprintIndex()

    ordered = place(resolution)
    positions = {ref: (index * PITCH, 0.0) for index, ref in enumerate(ordered)}

    nets_of_pad = {}
    net_pads = {}
    for net in resolution['nets']:
        for terminal in net['terminals']:
            ref, number = terminal['ref'], terminal['number']
            if number is None or ref not in positions:
                continue
            nets_of_pad[(ref, number)] = net['name']
            net_pads.setdefault(net['name'], [])

    components = resolution['components']
    footprints_out = []
    pads = {}
    for ref in ordered:
        record = components[ref]
        lib_id = record['footprint']
        if not lib_id:
            continue
        geometry = footprints.geometry(lib_id)
        source = footprints.source_path(lib_id)
        if source is None:
            raise BoardError(f'{ref}: footprint {lib_id} has no library file to embed')
        ox, oy = positions[ref]
        pad_nets = {}
        for pad in geometry:
            key = (ref, pad.number)
            pads[key] = pad._replace(x=ox + pad.x, y=oy + pad.y)
            net = nets_of_pad.get(key)
            pad_nets[pad.number] = net
            if net:
                net_pads[net].append((ref, pad.number, ox + pad.x, oy + pad.y))
        footprints_out.append({
            'ref': ref, 'lib_id': lib_id, 'value': record.get('value') or '',
            'x': ox, 'y': oy, 'angle': 0, 'source': str(source),
            'pads': pad_nets,
        })

    net_pads = {name: members for name, members in net_pads.items() if members}

    tracks, vias = route(net_pads, pads, nets_of_pad)
    outline = _outline(pads)

    return {
        'project': spec['project'],
        # Carried as the spec states it, absence included: the writer decides
        # what a missing thickness means, and says so (board_thickness.declaration).
        'board_thickness_mm': spec.get('board_thickness_mm'),
        # the fabrication rules the board is designed to (absent: the tool's own choice)
        'rule_profile': spec.get('rule_profile'),
        'clearance': CLEARANCE,
        'track_width': TRACK_WIDTH,
        'via_diameter': VIA_DIAMETER,
        'via_drill': VIA_DRILL,
        'footprints': footprints_out,
        'nets': sorted(net_pads),
        'tracks': tracks,
        'vias': vias,
        'outline': outline,
    }


def _outline(pads):
    """A board outline rectangle around every placed pad, with a margin."""
    if not pads:
        raise BoardError('no pads to frame an outline around')
    xs = [pad.x for pad in pads.values()]
    ys = [pad.y for pad in pads.values()]
    x0 = _to_mm(_to_cell(min(xs) - MARGIN))
    y0 = _to_mm(_to_cell(min(ys) - MARGIN))
    x1 = _to_mm(_to_cell(max(xs) + MARGIN))
    y1 = _to_mm(_to_cell(max(ys) + MARGIN))
    return {'x0': x0, 'y0': y0, 'x1': x1, 'y1': y1}

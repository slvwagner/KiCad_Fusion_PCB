"""Draw the wires: an orthogonal tree per net, with junctions only where they branch.

Ported from the sibling project's ``native_schematic.py``, ``class Router`` (~80
lines, sha256 ``a547d7387d3f2f5f...``, recorded in ``vendor/PROVENANCE.md``).  What is
taken is the search and the junction derivation; what is left behind is everything
around it, which is that project's single-board hardcoding.

Why a search rather than the obvious construction.  The tempting shortcut is to give
each net its own horizontal lane and drop a vertical from each pin onto it: cheap,
and it makes overlap *between* nets impossible.  It does not survive contact with the
second column.  Two pins in the same column belong to different nets, their verticals
are forced to the same x by the pins' own positions, and their y-ranges overlap -- so
the two verticals lie on top of one another, which in KiCad is not a crossing but a
**short**.  Nudging pins off their x is not available; a pin is where it is.

So: a search over ``(cell, incoming direction)``, where crossing is free and overlap
is not.

* base cost 1 per cell, **+2** to turn, **+12** to step onto a cell another net owns
* hard obstacles: symbol bodies, another net's pin cells, its endpoints, and any
  foreign cell already running *along* the axis being entered
* a foreign cell may be **crossed** but not joined -- entering perpendicular to a wire
  already there is allowed by construction, entering along it is not

Junctions are **derived, never authored**: after the trees are built, the graph is
split at every node whose degree is not 2, so a branch point becomes an endpoint of
two wires.  That is the plan's rule and it is the reason a T-connection in the output
is a real connection rather than a hopeful touch: KiCad connects a wire endpoint that
lands on another wire, and does not connect two wires that merely cross.

Correctness does not rest on any of this.  The labelled stubs are still emitted, so a
net the search cannot route falls back to a name rather than to a missing connection,
and KiCad's own netlist is what decides whether the result is right.
"""

import collections
import heapq

from ..ir.sexpr import Node, child, children, value
from .quantize import PITCH, symbol_transform

__all__ = ['WireError', 'LAUNCH', 'blocked_cells', 'route', 'first_short', 'cells_of',
           'to_cell', 'to_mm']

# How far a wire must travel straight out of a pin before it may turn.  Three grid
# steps is long enough to clear the pin's own label and short enough not to dominate
# the drawing.
LAUNCH = 3

_TURN_COST = 2
_FOREIGN_COST = 12
_BODY_MARGIN = 1

_DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1))


class WireError(RuntimeError):
    """Raised when the wiring cannot be expressed at all."""


def to_cell(mm):
    """A millimetre coordinate as a grid cell index."""
    return int(round(float(mm) / PITCH))


def to_mm(cell):
    """A grid cell index back as a millimetre coordinate."""
    return round(cell * PITCH, 6)


def _number(raw, default=0.0):
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _fill(a, b):
    """Every cell in the box spanned by two cells."""
    return {(x, y) for x in range(min(a[0], b[0]), max(a[0], b[0]) + 1)
            for y in range(min(a[1], b[1]), max(a[1], b[1]) + 1)}


def _disc(centre, radius):
    """Every cell within ``radius`` cells of ``centre``."""
    span = int(radius) + 1
    return {(centre[0] + dx, centre[1] + dy)
            for dx in range(-span, span + 1) for dy in range(-span, span + 1)
            if (dx * dx + dy * dy) <= (radius + 0.5) ** 2}


def _line(a, b):
    """Every cell a straight segment passes through, sampled at half-cell steps."""
    span = max(abs(b[0] - a[0]), abs(b[1] - a[1]))
    if not span:
        return {a}
    steps = max(2, span * 2)
    return {(round(a[0] + (b[0] - a[0]) * i / steps),
             round(a[1] + (b[1] - a[1]) * i / steps)) for i in range(steps + 1)}


def _dilate(cells, rounds):
    for _ in range(rounds):
        cells = cells | {(x + dx, y + dy) for x, y in cells
                         for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    return cells


def blocked_cells(definition, placement, margin=_BODY_MARGIN):
    """The cells a placed part's *drawn body* covers, as ``{(x, y)}`` grid cells.

    Rasterized from the symbol's own geometry rather than taken as its bounding box.
    A box is wildly conservative for a small symbol, and the cost is not theoretical:
    ``Connector:TestPoint`` is a circle 0.76 mm in radius sitting 3.3 mm above its pin,
    so its box is five cells wide and five tall -- enough that two test lands 5.08 mm
    apart on a ring each walled in the other's pin, and 148 of 196 nets had nowhere to
    land.  The drawing was fine; the obstacle model was not.

    Rectangles and circles are filled, because a wire through the middle of a body
    looks like a connection and is not one.  Wires are stroked, not filled.
    """
    x, y = placement['x'], placement['y']
    angle, mirror = placement.get('angle', 0), placement.get('mirror')

    def at(px, py):
        return to_cell(symbol_transform(angle, mirror, x, y, px, py)[0]),                to_cell(symbol_transform(angle, mirror, x, y, px, py)[1])

    covered = set()
    for _, unit in definition.unit_nodes:
        for item in unit:
            if not isinstance(item, Node):
                continue
            if item.tag == 'rectangle':
                a, b = child(item, 'start'), child(item, 'end')
                if a is not None and b is not None and len(a) >= 3 and len(b) >= 3:
                    covered |= _fill(at(_number(a[1]), _number(a[2])),
                                     at(_number(b[1]), _number(b[2])))
            elif item.tag == 'circle':
                centre = child(item, 'center')
                if centre is not None and len(centre) >= 3:
                    covered |= _disc(at(_number(centre[1]), _number(centre[2])),
                                     _number(value(item, 'radius')) / PITCH)
            elif item.tag == 'polyline':
                pts = child(item, 'pts')
                xy = children(pts, 'xy') if pts is not None else []
                corners = [at(_number(p[1]), _number(p[2])) for p in xy if len(p) >= 3]
                for a, b in zip(corners, corners[1:]):
                    covered |= _line(a, b)
            elif item.tag == 'arc':
                corners = []
                for tag in ('start', 'mid', 'end'):
                    found = child(item, tag)
                    if found is not None and len(found) >= 3:
                        corners.append(at(_number(found[1]), _number(found[2])))
                for a, b in zip(corners, corners[1:]):
                    covered |= _line(a, b)
    return _dilate(covered, margin) if covered else set()


class _Router:
    """One routing pass over one sheet.  Mutable, and only meaningful while running.

    One deliberate departure from the ported original: it keeps **one** occupant per
    cell, which cannot say "two nets cross here without joining" -- so a crossing
    either overwrote the other net's claim or had to be forbidden, and the original
    forbade less than it recorded.  Here a cell holds a *list* of occupants, which is
    what makes "crossing yes, overlap no" expressible instead of approximate.
    """

    def __init__(self, blocked, bounds, launch=LAUNCH):
        self.blocked = set(blocked)
        self.bounds = bounds
        self.launch = launch
        self.occupied = {}      # cell -> [(net, axis, is_endpoint), ...]
        self.pin_owner = {}     # cell -> net, for pin launches
        self.forced = {}        # pin key -> its launch cells
        self.escape = {}        # pin key -> the launch's far end

    def reserve(self, net, pins):
        """Lay each pin's launch and reserve it, before any search happens.

        Done up front so that every pin is reachable regardless of which net the
        search happens to route first -- otherwise the first net routed could wall off
        the second's pins, and the failure would look like a bad net rather than a bad
        order.
        """
        for pin in pins:
            cx, cy = to_cell(pin['at'][0]), to_cell(pin['at'][1])
            dx, dy = pin['out']
            cells = [(cx + dx * step, cy + dy * step)
                     for step in range(self.launch + 1)]
            self.escape[pin['key']] = cells[-1]
            self.forced[pin['key']] = cells
            axis = 'h' if dx else 'v'
            for spot in cells:
                self._claim(net, spot, axis, spot in (cells[0], cells[-1]), pin['key'])
            if self.pin_owner.setdefault((cx, cy), net) != net:
                raise WireError(f'{pin["key"]}: two nets claim the pin at {(cx, cy)}')

    def _claim(self, net, spot, axis, endpoint, key):
        """Record an occupant.  Only a *collinear* foreign claim is refused.

        Two wires may share a cell and cross; they may not share a cell and run the
        same way, because that is not a crossing, it is one wire lying on another, and
        KiCad reads it as a connection.  This is the one place the two are told apart.
        """
        for other, other_axis, _ in self.occupied.get(spot, ()):
            if other != net and other_axis == axis:
                raise WireError(
                    f'{key}: the wire for {net!r} would run along {other!r} at '
                    f'{spot}; two nets cannot share a cell lengthwise')
        self.occupied.setdefault(spot, []).append((net, axis, endpoint))

    def _foreign(self, spot, net):
        return [entry for entry in self.occupied.get(spot, ()) if entry[0] != net]

    def snapshot(self):
        """The occupancy map, cheaply copied, so a rejected net can be undone."""
        return {cell: list(entries) for cell, entries in self.occupied.items()}

    def rollback(self, snapshot):
        self.occupied = snapshot

    def connect(self, net, pins):
        """An orthogonal tree joining ``pins``; returns ``(segments, junctions)``.

        The tree is grown pin by pin: the first pin's launch seeds it, and each later
        pin searches to whatever is already there.  Seeding it with *every* pin's
        launch instead would make every pin look already connected, the search would
        never run, and the net would come out as a scatter of separate stubs -- which
        is exactly what happened the first time this was written.
        """
        ordered = sorted(pins, key=lambda pin: pin['key'])
        # Every pin's launch is part of the drawing, not just the first one's.  Leaving
        # the others out of `paths` is silently fatal: they are still reserved, so the
        # search treats them as reachable, but they never reach the segment list and
        # those pins end up with no wire at all -- which is how ten of fifteen pins went
        # unconnected the first time this was written.
        paths = [list(self.forced[pin['key']]) for pin in ordered]
        tree = set(paths[0])
        for pin in ordered[1:]:
            start = self.escape[pin['key']]
            if start not in tree:
                path = self.search(start, tree, net)
                paths.append(path)
                self._claim_path(net, path)
                tree.update(path)
            tree.update(self.forced[pin['key']])
        return self._split(paths, net, pins)

    def _claim_path(self, net, path):
        """Reserve a searched path so later nets see it, crossings included.

        The ported original left the interior of a routed path out of its occupancy
        map entirely, so the next net could run along it.  Every cell is claimed here;
        the crossing case survives because :meth:`_claim` only refuses collinear ones.
        """
        for index, spot in enumerate(path):
            axis = 'h' if index and path[index - 1][1] == spot[1] else 'v'
            self._claim(net, spot, axis, index in (0, len(path) - 1), f'{net} path')

    def _split(self, paths, net, pins):
        """Break the trees at branch points so every junction is an explicit endpoint.

        A T-junction is two wires that share a point, and KiCad connects a wire
        *endpoint* that lands on another wire.  A file that draws the branch as one
        polyline through the junction, or as two wires crossing, is a schematic that
        looks joined and is not.
        """
        edges = set()
        for path in paths:
            for a, b in zip(path, path[1:]):
                edges.add((a, b) if a <= b else (b, a))
        graph = collections.defaultdict(set)
        for a, b in edges:
            graph[a].add(b)
            graph[b].add(a)

        # Prune dead-end spurs before splitting.  A route that reaches a pin by walking
        # back along that pin's own launch leaves the launch sticking out as a wire end
        # that touches nothing -- connected, and reported by ERC as a dangling wire.
        # Removing a leaf edge from a tree disconnects nothing, and the loop stops at
        # the pin landings, so this cannot cost a connection.
        terminals = {self.forced[pin['key']][0] for pin in pins}
        pruned = True
        while pruned and len(graph) > 1:
            pruned = False
            for point in sorted(graph):
                if len(graph[point]) == 1 and point not in terminals:
                    neighbour = next(iter(graph[point]))
                    graph[neighbour].discard(point)
                    del graph[point]
                    pruned = True
                    break
        # Pruning can only ever strip a pin's launch back to its landing, never the
        # landing itself -- unless a net's whole tree was one edge attached to one pin,
        # which would mean the search never really connected it.  Refuse that rather
        # than emit a pin with no wire and call it routed.
        adrift = sorted(point for point in terminals if not graph.get(point))
        if adrift:
            raise WireError(f'{net}: pruning left {adrift} with no wire')

        # A bend has to break the path into two wires, because a KiCad wire is a
        # straight two-point segment and the emitter writes exactly two points.  A bend
        # is *not* a junction, though: nothing branches there.  Conflating the two puts
        # a junction dot at every corner and every pin -- 36 of them on a four-net
        # sheet -- which is both wrong and alarming to read.
        def bends(point):
            neighbours = list(graph[point])
            if len(neighbours) != 2:
                return True
            xs = {q[0] for q in neighbours}
            ys = {q[1] for q in neighbours}
            return not (len(xs) == 1 or len(ys) == 1)

        special = {point for point in graph if bends(point)}
        special.update(self.escape[pin['key']] for pin in pins)

        segments, used = [], set()
        for point in sorted(special):
            for other in sorted(graph[point]):
                edge = (point, other) if point <= other else (other, point)
                if edge in used:
                    continue
                used.add(edge)
                previous, current = point, other
                while current not in special:
                    forward = next(n for n in graph[current] if n != previous)
                    used.add((current, forward) if current <= forward
                             else (forward, current))
                    previous, current = current, forward
                segments.append((point, current))

        # A junction is where three or more wires meet, and nowhere else.
        junctions = sorted(point for point in graph if len(graph[point]) > 2)
        return segments, junctions

    def search(self, start, tree, net):
        """A* from ``start`` to anywhere on ``tree``.  Raises if there is no route."""
        left, top, right, bottom = self.bounds
        minx = min(p[0] for p in tree)
        maxx = max(p[0] for p in tree)
        miny = min(p[1] for p in tree)
        maxy = max(p[1] for p in tree)

        def outside(point):
            return (max(minx - point[0], 0, point[0] - maxx)
                    + max(miny - point[1], 0, point[1] - maxy))

        queue = [(outside(start), 0, start, -1)]
        best = {(start, -1): 0}
        came_from = {}
        while queue:
            _, cost, point, direction = heapq.heappop(queue)
            if cost != best.get((point, direction)):
                continue
            if point in tree:
                walked = [point]
                state = (point, direction)
                while state in came_from:
                    state = came_from[state]
                    walked.append(state[0])
                return list(reversed(walked))
            here = self._foreign(point, net)
            for index, (dx, dy) in enumerate(_DIRECTIONS):
                axis = 'h' if dx else 'v'
                step = (point[0] + dx, point[1] + dy)
                if not (left <= step[0] <= right and top <= step[1] <= bottom):
                    continue
                if step in self.blocked and step not in tree:
                    continue
                if step in self.pin_owner and self.pin_owner[step] != net:
                    continue
                # Another net's cell may be crossed but not used: no turning on it, no
                # running along it, and never through one of its endpoints -- an
                # endpoint landing on a wire is a connection in KiCad, not a crossing.
                if here and direction != index:
                    continue
                there = self._foreign(step, net)
                if any(entry[2] or entry[1] == axis or entry[1] == 'corner'
                       for entry in there):
                    continue
                weight = 1
                if direction >= 0 and direction != index:
                    weight += _TURN_COST
                if there:
                    weight += _FOREIGN_COST
                total = cost + weight
                state = (step, index)
                if total < best.get(state, float('inf')):
                    best[state] = total
                    came_from[state] = (point, direction)
                    heapq.heappush(queue, (total + outside(step), total, step, index))
        raise WireError(f'no readable wire route for net {net!r} from {start}')


def first_short(candidate, committed):
    """The first place ``candidate`` would join a wire in ``committed``, or ``None``.

    The rule: per cell, two wires from different nets are a **short** if either one
    *ends* there.  Two wires crossing at right angles through each other's middles are
    **not** connected in KiCad, and are left alone -- which is what makes routing
    possible at all.

    One rule is enough, and it is worth saying why.  The other case that obviously
    matters is two wires lying *along* each other, and there is no separate test for it
    because it cannot happen without the first: the overlap of two collinear segments
    always begins or ends at an endpoint of one of them, and at that cell the other
    segment spans it, so the endpoint rule fires.  A second branch for it was written,
    and every test aimed at it landed in the endpoint branch instead -- dead code, with
    a test that only appeared to cover it.

    The trap this exists for is the one that got past the first version of the router:
    splitting a tree at its branch points turns an interior node of a long path into a
    wire *endpoint*, so a net that merely crosses another's branch point is joined to
    it.  The search cannot see that coming -- where a tree will branch is only known
    once the whole tree exists -- so the check is made after the fact and the offending
    net is unrouted rather than emitted.
    """
    for wire, ours in candidate:
        for other, theirs in committed:
            if wire == other:
                continue
            mine = dict(_cells(ours))
            for cell, theirs_ends in _cells(theirs):
                if cell in mine and (mine[cell] or theirs_ends):
                    return (f'two nets meet at {cell}: {wire!r} and {other!r} share a '
                            f'point where a wire ends, which KiCad reads as a '
                            f'connection')
    return None


def cells_of(segment):
    """Every grid cell a segment covers, each with whether the segment *ends* there.

    Segments are axis-aligned with both ends on the grid, so the covered cells are
    exactly those between the ends -- and which of them is an endpoint is the whole
    basis of :func:`first_short`.
    """
    (x1, y1), (x2, y2) = segment
    if x1 != x2 and y1 != y2:
        raise WireError(f'{segment} is not orthogonal')
    if x1 == x2:
        cells = [(x1, y) for y in range(min(y1, y2), max(y1, y2) + 1)]
    else:
        cells = [(x, y1) for x in range(min(x1, x2), max(x1, x2) + 1)]
    return [(cell, cell in (cells[0], cells[-1])) for cell in cells]


_cells = cells_of


def route(nets, blocked, bounds):
    """Route every net.  Returns ``{'wires', 'junctions', 'routed', 'unrouted'}``.

    ``nets`` is ``[{'name', 'pins': [{'key', 'at', 'out'}]}]`` with ``at`` in mm and
    ``out`` a unit step in grid cells.

    A net that cannot be routed **without touching another net** is named in
    ``unrouted`` and contributes no wires -- the caller falls back to a label per pin
    for exactly those nets.  Refusing is the whole design: a half-drawn tree that stops
    short looks connected where it stops, and a tree that touches a neighbour is a
    short.  Both are worse than a name.
    """
    router = _Router(blocked, bounds)
    for net in nets:
        if net['pins']:
            router.reserve(net['name'], net['pins'])

    wires, junctions, routed, unrouted = [], [], [], []
    for net in sorted(nets, key=lambda item: item['name']):
        if len(net['pins']) < 2:
            # A one-pin net has nothing to route to, but it still has to be *named* or
            # the pin is simply unconnected.  Falling back rather than skipping is the
            # difference between a label and a floating pin.
            unrouted.append({'net': net['name'], 'reason': 'only one pin, nothing to '
                                                           'route to'})
            continue
        before = router.snapshot()
        try:
            drawn, joints = router.connect(net['name'], net['pins'])
        except WireError as error:
            router.rollback(before)
            unrouted.append({'net': net['name'], 'reason': str(error)})
            continue
        clash = first_short([(net['name'], segment) for segment in drawn], wires)
        if clash:
            router.rollback(before)
            unrouted.append({'net': net['name'], 'reason': clash})
            continue
        wires.extend((net['name'], segment) for segment in drawn)
        junctions.extend(joints)
        routed.append(net['name'])
    return {'wires': wires, 'junctions': junctions,
            'routed': routed, 'unrouted': unrouted}

"""Place the parts: deterministic, grid-aligned, and grouped by the spec's hints.

The invariant that makes this safe to get wrong is that **placement carries no
correctness**.  Connectivity comes from the wires and labels, never from where a part
sits, so a poor placement yields an ugly sheet rather than a wrong netlist.  KiCad's
own netlist is the judge of the latter, and it cannot see the former.

What placement *does* decide is whether a human can read the result, and whether the
sheet fits its paper.  So it is deterministic (same spec and seed give byte-identical
output), it honours ``near:`` by construction, and it refuses to lay parts outside the
paper rather than silently writing them off the edge.

Why the cells are this big.  Measured against the rendered plot, not chosen: at 25.4 mm
pitch a part's Reference and Value text ran into the part in the next column and every
pin's label landed on top of its neighbour's.  A cell has to hold the symbol *and* the
text around it, and text is what sets the size, because a part with two pins still
prints two fields and a net name on each stub.
"""

import math

from .quantize import PITCH, on_grid

__all__ = ['PlaceError', 'place', 'CELL_WIDTH', 'CELL_HEIGHT', 'MARGIN', 'PAPERS',
           'capacity', 'ring_points', 'ring_radius', 'wire_launch_cells']


def wire_launch_cells():
    """How many cells long a wire's launch is -- and so how far apart ring positions
    have to be for two neighbouring launches never to touch.

    Read from the router rather than repeated here: if the launch length changes, the
    ring spacing has to change with it, and a copy of the number would not.
    """
    from .wire import LAUNCH
    return LAUNCH + 1

# Millimetres.  Both are whole numbers of 1.27 mm grid steps (40 and 30), so every
# origin lands on the connection grid and no landing is reported off-grid by ERC.
CELL_WIDTH = 50.8
CELL_HEIGHT = 38.1
MARGIN = 25.4

# A ring of test points around a hub.  Followers sit on the perimeter of a square at
# RING_SPACING grid steps apart -- 5.08 mm, which is two pin pitches: enough that two
# neighbouring reference texts do not overlap, which at 2.54 mm they do.
RING_SPACING = 4

PAPERS = {'A4': (297.0, 210.0), 'A3': (420.0, 297.0), 'A2': (594.0, 420.0)}



class PlaceError(RuntimeError):
    """Raised when the parts cannot be placed within the sheet."""

def capacity(paper, margin=MARGIN):
    """How many parts fit on ``paper``, and how many columns per row."""
    if paper not in PAPERS:
        raise PlaceError(f'unknown paper {paper!r}; known: {", ".join(sorted(PAPERS))}')
    width, height = PAPERS[paper]
    columns = max(1, int((width - 2 * margin) // CELL_WIDTH) + 1)
    rows = max(1, int((height - 2 * margin) // CELL_HEIGHT) + 1)
    return columns, rows, columns * rows


def ring_points(cx, cy, radius, count, spacing=RING_SPACING):
    """``count`` points evenly around the border of a square of ``radius`` cells.

    Walked anticlockwise from the top-left corner, so the numbering runs the way a
    reader's eye does.  Points are at least ``spacing`` cells apart: the perimeter of a
    square of radius ``r`` is about ``8r`` cells, so the ring has to be big enough for
    the spacing asked for, and :func:`ring_radius` is what decides that.
    """
    if radius < 1 or count < 1:
        return []
    walk = []
    for x in range(cx - radius, cx + radius + 1):
        walk.append((x, cy - radius))
    for y in range(cy - radius + 1, cy + radius + 1):
        walk.append((cx + radius, y))
    for x in range(cx + radius - 1, cx - radius - 1, -1):
        walk.append((x, cy + radius))
    for y in range(cy + radius - 1, cy - radius, -1):
        walk.append((cx - radius, y))
    chosen, seen = [], set()
    for index in range(count):
        spot = walk[round(index * len(walk) / count)]
        if spot not in seen:
            seen.add(spot)
            chosen.append(spot)
    if len(chosen) < count:
        raise PlaceError(f'a ring of radius {radius} cannot hold {count} points at '
                         f'{spacing} cell spacing; it holds {len(chosen)}')
    return chosen


def ring_radius(count, spacing=RING_SPACING):
    """The smallest square-ring radius, in cells, holding ``count`` at ``spacing``.

    The perimeter of a square of radius ``r`` is ``8r`` cells, so ``count * spacing``
    points need ``r >= count * spacing / 8``.  A square rather than a circle because
    the grid is square: a circular ring rounds to the same cells anyway, and the square
    one can be reasoned about exactly.
    """
    return max(1, -(-count * spacing // 8))


def is_annotation(ref):
    """Whether a reference names an annotation symbol rather than a part.

    KiCad's own convention: ``#PWR``, ``#FLG`` and friends are prefix-``#`` virtual
    symbols with no land.  They are drawn on the sheet but are not the circuit, so
    they are laid out last and out of the way rather than given the first cells.
    """
    return str(ref).startswith('#')


def place(partition, resolution, paper='A4', hub_reach=0, ring_anchors=None):
    """Return ``{ref: {'x', 'y', 'angle', 'mirror', 'unit'}}``.

    Two layouts, chosen by what the spec asked for.

    **Around a hub.**  A component carrying ``around: U1`` is a follower and is placed
    on a ring around the component it names; the hub itself goes at the centre of the
    paper.  This is the shape of a pin fanout -- one large part with a test land per
    pin brought out around it -- and no grid can express it, because the whole point is
    the ring.

    **Otherwise**, the grid: parts grouped by their ``near:`` target, groups ordered by
    **connectivity** -- a part is laid down next to whichever already-placed part it
    shares the most nets with -- and running left to right, wrapping.  Ordering by
    connectivity rather than by name is what makes the sheet read as a circuit, and
    what gives the wires somewhere short to go.  It cannot affect correctness: nothing
    here is an input to connectivity.
    """
    if paper not in PAPERS:
        raise PlaceError(f'unknown paper {paper!r}; known: {", ".join(sorted(PAPERS))}')
    if len(partition['sheets']) != 1:
        raise PlaceError('this milestone places a single sheet')

    sheet = partition['sheets'][0]
    components = resolution['components']

    hubs = sorted({entry['around'] for entry in components.values() if entry.get('around')})
    if hubs:
        placements = _place_around_ring(sheet, components, hubs, paper,
                                        hub_reach, ring_anchors)
    else:
        placements = _place_in_grid(sheet, components, partition.get('incidence') or {},
                                    paper)

    width, height = PAPERS[paper]
    over = sorted(ref for ref, spot in placements.items()
                  if not (0 <= spot['x'] < width and 0 <= spot['y'] < height))
    if over:
        raise PlaceError(
            f'{sheet["name"]}: {len(over)} part(s) do not fit on {paper} '
            f'({width} x {height} mm): ' + ', '.join(over[:8]))
    return placements


def _place_around_ring(sheet, components, hubs, paper, hub_reach, ring_anchors):
    """Hub at the middle, its followers on a square ring around it."""
    if len(hubs) != 1:
        raise PlaceError(f'this milestone places one hub per sheet; the spec names '
                         f'{len(hubs)}: {", ".join(hubs)}')
    hub = hubs[0]
    followers = sorted(ref for ref, entry in components.items()
                       if entry.get('around') == hub)
    if not followers:
        raise PlaceError(f'{hub} is named by no around:, so there is no ring to draw')
    strays = sorted(ref for ref, entry in components.items()
                    if ref != hub and entry.get('around') != hub)
    if strays:
        raise PlaceError(
            f'a sheet laid out around {hub} has no room for parts that are not on its '
            f'ring; these name no around: ' + ', '.join(strays[:8]))

    width, height = PAPERS[paper]
    centre = (round(width / 2 / PITCH) * PITCH, round(height / 2 / PITCH) * PITCH)
    spacing = max(RING_SPACING, wire_launch_cells())
    radius = max(ring_radius(len(followers)), hub_reach + 2, spacing)

    placements = {hub: {'x': centre[0], 'y': centre[1],
                        'angle': components[hub].get('rotate') or 0,
                        'mirror': components[hub].get('mirror'),
                        'unit': components[hub].get('unit', 1)}}

    if ring_anchors:
        # No growing-the-radius retry here, deliberately.  A land's position along its
        # edge comes from the ball it serves, and that does not change with the radius --
        # so a radius that collides two lands collides them at every radius, and a retry
        # loop would only delay the refusal while looking like it might succeed.  The
        # check below names the pair instead.
        spots = _scaled_ring(centre, radius, hub_reach, followers, ring_anchors)
    else:
        ring = sorted(ring_points(round(centre[0] / PITCH), round(centre[1] / PITCH),
                                  radius, len(followers)),
                      key=lambda spot: math.atan2(spot[1] - round(centre[1] / PITCH),
                                                  spot[0] - round(centre[0] / PITCH)))
        spots = {ref: (spot, 0) for ref, spot in zip(sorted(followers), ring)}

    taken = {}
    for ref in sorted(followers):
        cell, angle = spots[ref]
        if cell in taken:
            raise PlaceError(
                f'{ref} and {taken[cell]} would both take the ring position {cell}; '
                f'the ring is too small for {len(followers)} lands at this spacing')
        taken[cell] = ref
    for ref in sorted(followers):
        cell, angle = spots[ref]
        cx, cy = cell
        record = components[ref]
        placements[ref] = {'x': round(cx * PITCH, 6), 'y': round(cy * PITCH, 6),
                           'angle': record.get('rotate') or angle,
                           'mirror': record.get('mirror'),
                           'unit': record.get('unit', 1)}
    return placements


def _scaled_ring(centre, radius, hub_reach, followers, anchors):
    """Each follower straight out from its own pin, as ``{ref: (cell, angle)}``.

    Not scaled: **translated**.  Each land sits on the ring at the same coordinate along
    its edge as the pin it serves, so its wire is one straight run along one axis.

    Scaling instead -- spreading the lands along the whole edge -- meant every wire
    needed a bend to reach its slot, and all 49 bends on an edge land on the same
    column, where they overlap.  The router refuses that, correctly.  There is no
    arrangement of 49 bends into 45 free columns that avoids it, so the bend has to go:
    a pure outward translation leaves the lands bunched in the middle of each edge, which
    is exactly where the pins are, and every wire is then a single straight segment
    radiating from a convex outline -- and those cannot cross or overlap.

    The angle turns each land so its **lead points back toward the part**, which puts the
    land's own body outward, on the far side of it and clear of the corridor its wire
    arrives on.  A part's lead leaves in the direction *away* from its body, so the
    rotation that turns the body outward is the one that turns the lead inward -- and it
    is easy to reason out backwards.  Done backwards, every land's body sits between its
    own pin and the part, so the last five cells before the connection point are already
    occupied by the part the wire is trying to reach.  That is not a failure the search
    can report: it finds no route and says so, which reads exactly like congestion, and
    the nets that happen to arrive late are the ones that lose.
    """
    cx, cy = round(centre[0] / PITCH), round(centre[1] / PITCH)
    reach = max(1, hub_reach)
    spots = {}
    for ref in followers:
        px, py = anchors.get(ref, (0, 0))
        which = max(min(py if abs(px) >= abs(py) else px, reach), -reach)
        if abs(px) >= abs(py):
            cell = (cx - radius, cy + which) if px < 0 else (cx + radius, cy + which)
            angle = 270 if px > 0 else 90
        else:
            cell = (cx + which, cy - radius) if py < 0 else (cx + which, cy + radius)
            angle = 180 if py > 0 else 0
        spots[ref] = (cell, angle)
    return spots


def _place_in_grid(sheet, components, incidence, paper):
    """The shelf layout: grouped by near:, ordered by connectivity, wrapping."""
    columns, _rows, _room = capacity(paper)

    groups = {}
    for ref in sheet['components']:
        target = components[ref].get('near') or ref
        if target not in components:
            target = ref
        groups.setdefault(target, []).append(ref)

    ordered = []
    for target in _order_groups(groups, incidence):
        members = sorted(set(groups[target]), key=lambda name: (is_annotation(name), name))
        if target in members:
            members.remove(target)
            members.insert(0, target)
        ordered.extend(members)

    placements = {}
    for index, ref in enumerate(ordered):
        row, column = divmod(index, columns)
        record = components[ref]
        placements[ref] = {
            'x': MARGIN + column * CELL_WIDTH,
            'y': MARGIN + row * CELL_HEIGHT,
            'angle': record.get('rotate') or 0,
            'mirror': record.get('mirror'),
            'unit': record.get('unit', 1),
        }
    return placements


def _order_groups(groups, incidence):
    """Group targets ordered so that connected groups end up next to each other.

    Greedy nearest-neighbour on shared nets, seeded with the best-connected group and
    broken by name at every step -- the same discipline as the resolver's search hint,
    where an equal score is a decision nobody can argue with unless the tie-break is
    written down.

    Annotation groups go last, whatever they connect to: a ``#FLG`` is drawn next to
    the net it drives, but it is not the circuit and should not take the first cells.
    """
    nets_of = {target: set().union(*(incidence.get(ref, ()) for ref in members))
               for target, members in groups.items()}

    def rank(target):
        return (is_annotation(target), -len(nets_of[target]), target)

    remaining = sorted(groups, key=rank)
    if not remaining:
        return []
    ordered = [remaining.pop(0)]
    while remaining:
        placed = set().union(*(nets_of[target] for target in ordered))
        shared = {target: len(nets_of[target] & placed) for target in remaining}
        best = max(shared.values())
        # `min` over the tied set, so an equal score is broken by the same key that
        # ordered the seed -- name ascending, never by dict order.
        chosen = min((t for t in remaining if shared[t] == best), key=rank)
        remaining.remove(chosen)
        ordered.append(chosen)
    return ordered


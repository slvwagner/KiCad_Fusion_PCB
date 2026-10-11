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

__all__ = ['PlaceError', 'place', 'CELL_WIDTH', 'CELL_HEIGHT', 'MARGIN', 'PAPERS',
           'capacity']

# Millimetres.  Both are whole numbers of 1.27 mm grid steps (40 and 30), so every
# origin lands on the connection grid and no landing is reported off-grid by ERC.
CELL_WIDTH = 50.8
CELL_HEIGHT = 38.1
MARGIN = 25.4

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


def is_annotation(ref):
    """Whether a reference names an annotation symbol rather than a part.

    KiCad's own convention: ``#PWR``, ``#FLG`` and friends are prefix-``#`` virtual
    symbols with no land.  They are drawn on the sheet but are not the circuit, so
    they are laid out last and out of the way rather than given the first cells.
    """
    return str(ref).startswith('#')


def place(partition, resolution, paper='A4'):
    """Return ``{ref: {'x', 'y', 'angle', 'mirror', 'unit'}}``.

    Parts are grouped by their ``near:`` target -- the target first, then the parts
    that asked to sit by it, so a decoupling capacitor ends up beside its IC.  The
    groups are then ordered by **connectivity**, not by name: a part is laid down next
    to whichever already-placed part it shares the most nets with.  Groups run left to
    right and wrap onto the next row, so a small design uses the width of the sheet
    instead of forming one tall column along its edge.

    Ordering by connectivity rather than by reference is what makes the sheet read as
    a circuit rather than as a parts list, and it is what gives the wires somewhere
    short to go if they are ever drawn.  It cannot affect correctness: nothing here is
    an input to connectivity.
    """
    columns, rows, room = capacity(paper)
    if len(partition['sheets']) != 1:
        raise PlaceError('this milestone places a single sheet')

    sheet = partition['sheets'][0]
    components = resolution['components']
    incidence = partition.get('incidence') or {}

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
            'angle': record.get('rotate', 0),
            'mirror': record.get('mirror'),
            'unit': record.get('unit', 1),
        }

    width, height = PAPERS[paper]
    over = sorted(ref for ref, spot in placements.items()
                  if spot['x'] >= width or spot['y'] >= height)
    if over:
        raise PlaceError(
            f'{sheet["name"]}: {len(over)} part(s) do not fit on {paper} '
            f'({width} x {height} mm holds {room} in a {columns} x {rows} grid): '
            + ', '.join(over[:8]))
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


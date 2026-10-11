"""Read the parts of a KiCad board this package needs.

Currently one job: build the reference -> footprint map that lets a converted
schematic bind to a converted board.

Without it the two halves are correct but unconnected. KiCad matches a schematic
symbol to a board footprint through the symbol's ``Footprint`` field, and an
EAGLE schematic carries no such field -- EAGLE keeps the package on the board
element. So a schematic converted on its own has 1124 symbols with no footprint,
and KiCad refuses every one of them with "Cannot add <ref> (no footprint
assigned)" the moment you ask it to reconcile the two. Measured on the real
project: 1088 errors, 577 of them for parts that were sitting on the board.
"""

from .sexpr import atoms, child, children, parse

__all__ = ['board_components']


def board_components(path):
    """Map each reference on a board to its footprint, value and connected pads.

    Returns ``{ref: {'footprint', 'value', 'source_footprint', 'connected_pads'}}``
    in the shape the schematic exporter's component map expects.  ``footprint``
    and ``source_footprint`` are deliberately the same string: the exported
    schematic must name exactly what the board names, or KiCad will not match
    them, and the board's identifier here *is* the source package name.
    """
    with open(path, encoding='utf-8') as stream:
        board = parse(stream.read())
    if board.tag != 'kicad_pcb':
        raise ValueError(f'{path} is not a KiCad board: root is <{board.tag}>')

    components = {}
    for footprint in children(board, 'footprint'):
        reference = _property(footprint, 'Reference')
        if not reference:
            continue
        identifier = footprint[1] if len(footprint) > 1 else ''
        connected = []
        for pad in children(footprint, 'pad'):
            number = pad[1] if len(pad) > 1 else None
            if number is None or not _has_named_net(pad):
                continue
            connected.append(str(number))
        components[reference] = {
            'footprint': identifier,
            'value': _property(footprint, 'Value') or '',
            'source_footprint': identifier,
            'connected_pads': sorted(set(connected)),
        }
    return components


def _has_named_net(pad):
    """True if the pad is on a net with a name.

    Two spellings appear in practice.  KiCad 10 writes the name alone --
    ``(net "GND")`` -- while older files and the unconnected net carry a code,
    ``(net 1 "GND")`` or ``(net 0)``.  So the test is not "has a net child" but
    "has a non-empty name": a lone ``0`` is the unconnected net and is not a
    connection.
    """
    net = child(pad, 'net')
    if net is None:
        return False
    leaves = [str(a) for a in atoms(net)]
    if leaves == ['0']:
        return False
    return any(leaf for leaf in leaves[1:] or leaves)


def _property(footprint, name):
    for prop in children(footprint, 'property'):
        if len(prop) > 2 and prop[1] == name:
            return prop[2]
    return None

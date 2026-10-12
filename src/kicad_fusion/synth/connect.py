"""Join the pins: one routed tree per net, or a labelled stub when a net will not route.

Two ways to make a connection, and this module picks between them per net.

**Routed wires** are what a schematic is supposed to look like: an orthogonal tree
from pin to pin, junctions only where it branches.  :mod:`kicad_fusion.synth.wire`
does the search and explains why it has to be a search.

**A labelled stub** is the fallback, and it is also the guarantee.  KiCad merges
same-named labels on a sheet, so a one-grid stub off each pin carrying the net's name
is a complete connection that cannot be got geometrically wrong -- verified, not
assumed: a fixture with four separate stubs joined only by their labels netlisted
exactly the two nets it was meant to.  A net the search cannot route falls back to one
label per pin, so the netlist is the same either way and the only thing that varies is
how the sheet looks.

That ordering matters.  It means a routing bug can make the drawing ugly or can make
it disagree with the spec, but it cannot make the spec silently unreachable -- and
KiCad's own netlist is read back afterwards either way, so a disagreement is caught
rather than shipped.

What is checked here regardless of which path a net takes: **no two nets may share a
cell.**  Crossing is harmless in KiCad -- two wires that cross without a junction are
not connected -- but overlap is a short, so a placement that would put two nets on one
cell is refused rather than emitted.
"""

from . import place as place_module
from . import wire as wire_module
from .quantize import PITCH, QuantizeError, direction_transform, on_grid

__all__ = ['ConnectError', 'connect', 'launch_end', 'OUTWARD']

# A pin's angle points from the connection point toward the symbol body, so the way
# out of the symbol is the opposite direction.
OUTWARD = {0: (-1, 0), 90: (0, -1), 180: (1, 0), 270: (0, 1)}

# How far in from the paper edge wires may run.  KiCad's own border occupies about
# 10 mm; 12.7 keeps the drawing clear of it and on the grid.
BORDER = 12.7


class ConnectError(RuntimeError):
    """Raised when connectivity cannot be expressed unambiguously."""


def launch_end(landing, out, steps=wire_module.LAUNCH):
    """Where a pin's wire straightens out, in millimetres."""
    return (round(landing[0] + out[0] * steps * PITCH, 6),
            round(landing[1] + out[1] * steps * PITCH, 6))


def connect(partition, resolution, quantized, pins_by_ref, placements, definitions,
            paper='A4'):
    """Return ``{'stubs', 'wires', 'labels', 'junctions', 'routed', 'unrouted'}``.

    ``stubs`` names every terminal that reached a wire, in the order the nets are
    declared -- the caller checks it against the spec, because a terminal that quietly
    failed to connect would otherwise show up three stages later as one missing
    netlist node with no indication of where it went.
    """
    if paper not in place_module.PAPERS:
        raise ConnectError(f'unknown paper {paper!r}')

    blocked = set()
    for ref, spot in placements.items():
        definition = definitions.get(ref)
        if definition is not None:
            blocked |= wire_module.blocked_cells(definition, spot)

    # Nothing may obstruct a pin's connection point.  A wire has to be able to reach it,
    # and a *neighbouring* part's body is the thing most likely to be sitting on it: a
    # test land 5.08 mm away had its pin covered by the body of the land below it, so
    # 148 of 196 nets came back unroutable with a message that read like congestion.
    # A pin's own body is allowed to surround it as much as it likes; its connection
    # point is not.
    reachable = {cell for table in quantized['landings'].values() for cell in table.values()}
    blocked -= {_cell(landing) for landing in reachable}

    stub_rows, problems = [], []
    nets = []
    for sheet in partition['sheets']:
        for net in sheet['nets']:
            pins = []
            for terminal in net['terminals']:
                ref, number = terminal['ref'], terminal['number']
                landing = quantized['landings'].get(ref, {}).get(number)
                if landing is None:
                    problems.append({'net': net['name'], 'ref': ref, 'pin': number,
                                     'reason': 'that pin has no landing on the grid'})
                    continue
                pin = _find(pins_by_ref.get(ref, ()), number)
                if pin is None:
                    problems.append({'net': net['name'], 'ref': ref, 'pin': number,
                                     'reason': 'no pin geometry for that number'})
                    continue
                outward = OUTWARD.get(int(pin.at[2]) % 360)
                if outward is None:
                    problems.append({'net': net['name'], 'ref': ref, 'pin': number,
                                     'reason': f'pin angle {pin.at[2]} is not a right '
                                               f'angle, so its way out is unknown'})
                    continue
                try:
                    dx, dy = direction_transform(placements[ref]['angle'],
                                                 placements[ref]['mirror'], *outward)
                except QuantizeError as error:
                    problems.append({'net': net['name'], 'ref': ref, 'pin': number,
                                     'reason': str(error)})
                    continue
                end = launch_end(landing, (dx, dy))
                if not (on_grid(end[0]) and on_grid(end[1])):
                    problems.append({'net': net['name'], 'ref': ref, 'pin': number,
                                     'reason': f'the wire would end off-grid at {end}'})
                    continue
                pins.append({'key': f'{ref}.{number}', 'ref': ref, 'pin': number,
                             'at': landing, 'out': (dx, dy), 'end': end})
                stub_rows.append({'net': net['name'], 'ref': ref, 'pin': number,
                                  'number': number, 'start': landing, 'end': end})
            if pins:
                nets.append({'name': net['name'], 'pins': pins})

    try:
        routed = wire_module.route(nets, blocked, _bounds(paper))
    except wire_module.WireError as error:
        raise ConnectError(str(error)) from None

    by_name = {net['name']: net for net in nets}
    wires, labels, junctions = [], [], []
    for name, (a, b) in routed['wires']:
        wires.append({'key': f'{name}/{len(wires)}', 'net': name,
                      'start': _pair(a), 'end': _pair(b)})
    for name in routed['routed']:
        # One name tag per routed net, on its first pin's landing: a wire tree is
        # already a connection, so a label on every pin would be noise.  The landing
        # rather than the launch end, because the drawing may have pruned that pin's
        # launch away -- a name at a point no wire reaches is a net KiCad cannot name.
        first = sorted(by_name[name]['pins'], key=lambda pin: pin['key'])[0]
        labels.append({'key': f'{name}/0', 'net': name, 'at': first['at'],
                       'angle': _label_angle(first['out'])})
    for point in routed['junctions']:
        junctions.append(_pair(point))
    for entry in routed['unrouted']:
        # The fallback: a stub per pin with the net's name on it, which KiCad merges by
        # name with no wire between the pins.  The stub has to be drawn even though no
        # search ran -- a label at a bare point attaches to nothing, so a label without
        # its stub is a name floating in space and an unconnected pin.
        for index, pin in enumerate(sorted(by_name[entry['net']]['pins'],
                                           key=lambda pin: pin['key'])):
            wires.append({'key': f'{entry["net"]}/fallback/{index}', 'net': entry['net'],
                          'start': pin['at'], 'end': pin['end']})
            labels.append({'key': f'{entry["net"]}/fallback/{index}',
                           'net': entry['net'], 'at': pin['end'],
                           'angle': _label_angle(pin['out'])})

    _refuse_shorts(wires, junctions, labels)
    # Every entry is a dict with the same keys, whether it came from a terminal with no
    # landing or from a net the search refused -- mixing bare net names in here once
    # would have crashed the caller's message formatting the first time a net failed to
    # route, which is precisely when it matters.
    problems = [{**entry, 'ref': entry.get('ref'), 'pin': entry.get('pin')}
                for entry in problems + routed['unrouted']]
    return {'stubs': stub_rows, 'wires': wires, 'labels': labels,
            'junctions': junctions, 'routed': routed['routed'],
            'unrouted': problems}


def _label_angle(out):
    """The rotation a net's name is written at, from the direction its wire leaves in.

    Text runs *along its own wire*, and never further than upright: a label on a vertical
    wire reads upward, one on a horizontal wire reads left to right.  The alternative --
    turning it to point away from the part like the land itself -- reads right to left on
    the left-hand column, and a schematic nobody can read quickly is the thing this is
    for.

    It matters more than it looks.  A ring puts 49 lands along each edge at the pin pitch
    of 2.54 mm, and a net name is about 13 mm wide; so on the top and bottom edges, where
    the lands are spread *along* the line the text runs, every name lies across its
    neighbours.  On the left and right the lands are spread across it instead, and the
    names do not touch.  Measured on the 196-land fanout: 88 of 164 names overlapped, and
    every one of them was in a row, none in a column.
    """
    return 90 if out[1] else 0


def _bounds(paper):
    """The drawing area as an inclusive ``(left, top, right, bottom)`` cell box."""
    width, height = place_module.PAPERS[paper]
    return (wire_module.to_cell(BORDER), wire_module.to_cell(BORDER),
            wire_module.to_cell(width - BORDER), wire_module.to_cell(height - BORDER))


def _pair(cell):
    return (wire_module.to_mm(cell[0]), wire_module.to_mm(cell[1]))


def _refuse_shorts(wires, junctions, labels):
    """Read the finished drawing back and refuse it if two nets touch.

    The wire-against-wire rule is :func:`kicad_fusion.synth.wire.first_short`, applied
    here to the *whole* drawing rather than net by net as the router goes.  So this is
    the same rule run again over the finished artifact rather than a second
    implementation of it -- which is what makes it a check on the router's bookkeeping
    (including its rollbacks) rather than a restatement of its opinion.  The label and
    junction checks below have no counterpart there and are this module's own.
    """
    for index, wire in enumerate(wires):
        clash = wire_module.first_short(
            [(wire['net'], _segment(wire))],
            [(other['net'], _segment(other)) for other in wires[index + 1:]
             if other['net'] != wire['net']])
        if clash:
            raise ConnectError(clash)

    named = {}
    for label in labels:
        cell = _cell(label['at'])
        owner = named.get(cell)
        if owner is not None and owner != label['net']:
            raise ConnectError(
                f'the point {cell} carries labels for both {owner!r} and '
                f'{label["net"]!r}; that would merge the two nets')
        named[cell] = label['net']

    reach = {}
    for wire in wires:
        for cell, _ in wire_module.cells_of(_segment(wire)):
            reach.setdefault(cell, set()).add(wire['net'])
    for cell, name in sorted(named.items()):
        strangers = reach.get(cell, set()) - {name}
        if strangers:
            raise ConnectError(
                f'the label {name!r} at {cell} sits on a wire belonging to '
                + ', '.join(sorted(strangers)))
    for point in junctions:
        names = reach.get(_cell(point), set())
        if len(names) > 1:
            raise ConnectError(f'the junction at {point} joins separate nets: '
                                + ', '.join(sorted(names)))


def _segment(wire):
    """A wire as a segment in *grid cells*, which is the space the rule works in."""
    return (_cell(wire['start']), _cell(wire['end']))


def _cell(point):
    return (wire_module.to_cell(point[0]), wire_module.to_cell(point[1]))


def _find(pins, number):
    for pin in pins:
        if pin.number == number:
            return pin
    return None

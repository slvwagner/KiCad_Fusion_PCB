"""Draw a part as one symbol: merge its units and lay the pins around a rectangle.

A 196-pin BGA ships as eleven units -- POWER, CORE, SYSTEM, CLOCK, USB and so on --
because a human reading a schematic wants the supply pins on a supply sheet and the
GPIO on a GPIO sheet.  A machine that has to *route* the part wants the opposite: all
196 pins in one place, so each one can be brought out to its own test point on one
sheet.

This is a **presentation** transform and nothing more.  A part's units are drawing
compartments, not electrical ones: pin numbers, pin names, pin types and alternate
names all survive untouched, each pin appears exactly once, and a pin lost on the way
would show up immediately as a missing netlist node.  What changes is which sub-symbol
a pin hangs off and where on the sheet it is drawn.

Pins keep the library's own order -- grouped by unit, then by number -- so the supply
pins stay together around the box rather than being scattered by number.  That is the
one piece of the original grouping worth preserving, and it costs nothing.

Nothing survives hidden.  A library hides the balls it expects to be wired by
convention rather than drawn -- on the 196-ball part, 31 of the 32 VSS balls arrive
hidden -- and a hidden pin is one KiCad connects by *name*, not by the wire this sheet
draws to it.  So merging takes the flag off, for the pin and for its name and number
text with it.

Pitch is 2.54 mm, two grid steps, so every pin lands on the connection grid and a wire
can reach it.
"""

from ..ir.sexpr import Node, Q, child, children, dumps, value

__all__ = ['SymbolError', 'PITCH', 'LENGTH', 'merge_units', 'pin_positions',
           'body_points', 'for_component']

PITCH = 2.54
LENGTH = 2.54


class SymbolError(RuntimeError):
    """Raised when a symbol cannot be redrawn."""


def body_points(unit):
    """Every drawable coordinate in a unit sub-symbol, in library space.

    Graphics only -- pins are geometry too, but a pin's *body* end is not where a wire
    attaches, and callers that care about pins read them from the index.  Used by the
    wirability checks to know how much room a part's outline takes.
    """
    for item in unit:
        if not isinstance(item, Node):
            continue
        if item.tag == 'rectangle':
            for tag in ('start', 'end'):
                found = child(item, tag)
                if found is not None and len(found) >= 3:
                    yield _number(found[1]), _number(found[2])
        elif item.tag == 'polyline':
            pts = child(item, 'pts')
            for xy in children(pts, 'xy') if pts is not None else ():
                if len(xy) >= 3:
                    yield _number(xy[1]), _number(xy[2])
        elif item.tag == 'circle':
            centre = child(item, 'center')
            radius = _number(value(item, 'radius'))
            if centre is not None and len(centre) >= 3:
                x, y = _number(centre[1]), _number(centre[2])
                yield x - radius, y - radius
                yield x + radius, y + radius
        elif item.tag == 'arc':
            for tag in ('start', 'mid', 'end'):
                found = child(item, tag)
                if found is not None and len(found) >= 3:
                    yield _number(found[1]), _number(found[2])


def _number(raw, default=0.0):
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def pin_positions(count, pitch=PITCH, length=LENGTH):
    """``[(x, y, angle, body_half)]`` for ``count`` pins around a square, in order.

    Order runs counter-clockwise from the top of the left side, which is how a person
    reads a schematic: down the left, along the bottom, up the right, back along the
    top.  A side holds ``ceil(count/4)`` pins so the box stays square, and the offsets
    are centred on each side, so the drawing is symmetric and no pin sits on a corner.

    Two things are easy to get backwards and both produce a drawing that still loads:

    * the angle is the direction the lead runs *toward the body*, so a pin on the left
      edge has angle 0 and one on the top edge has angle 90 -- not the direction it
      sticks out;
    * ``at`` is the **connection point**, where a wire attaches, and the lead runs from
      there inward for ``length``.  So the connection points stand off the body by
      ``length`` and the rectangle is drawn at the body half-width.  Put them on the
      body edge instead and every lead is drawn inside the box.
    """
    if count < 1:
        return []
    per_side = -(-count // 4)
    half = per_side * pitch / 2.0
    reach = half + length
    # (normal_x, normal_y, angle): the outward normal of the edge, and the direction
    # the lead runs from the connection point, which is exactly the opposite.
    sides = [(-1, 0, 0.0), (0, 1, 270.0), (1, 0, 180.0), (0, -1, 90.0)]
    out = []
    remaining = count
    for normal_x, normal_y, angle in sides:
        take = min(per_side, remaining)
        if not take:
            break
        remaining -= take
        for index in range(take):
            offset = (index - (take - 1) / 2.0) * pitch
            if normal_x:
                out.append((normal_x * reach, offset, angle, half))
            else:
                out.append((offset, normal_y * reach, angle, half))
    return out


def _shown(node):
    """``node`` with every ``(hide yes)`` removed, at any depth.

    A hidden pin is one KiCad connects *by name* rather than by wire.  A pin this
    module has just drawn, and that the composer is about to route, is not hidden any
    more, and leaving the flag on says otherwise: the netlist still comes out right,
    because the wire wins, but ERC reads the flag rather than the wire and reports the
    pin as sitting on no ground net.  Measured on the 196-ball fanout, where 19 of the
    part's VSS balls were hidden and every one of them was reported.

    It is stripped at every depth and not just at the pin, because the library hides a
    hidden pin's name and number text too, and a fanout whose pin numbers are invisible
    is a fanout nobody can check by eye.
    """
    copy = Node([node[0]])
    for item in node[1:]:
        if isinstance(item, Node):
            if item.tag == 'hide':
                continue
            copy.append(_shown(item))
        else:
            copy.append(item)
    return copy


def _redrawn_pin(pin, x, y, angle, length):
    """The library's pin node, moved, and with its hidden-ness taken off."""
    copy = _shown(pin)
    for index, item in enumerate(copy):
        if isinstance(item, Node) and item.tag == 'at':
            copy[index] = Node(['at', _mm(x), _mm(y), _mm(angle)])
        elif isinstance(item, Node) and item.tag == 'length':
            copy[index] = Node(['length', _mm(length)])
    return copy


def _mm(value):
    text = f'{float(value):.6f}'.rstrip('0').rstrip('.')
    return '0' if text in ('', '-0') else text


def merge_units(definition, pitch=PITCH, length=LENGTH):
    """Return ``definition`` redrawn with every pin of every unit in one unit.

    Refuses a symbol that has no pins, because a redraw of nothing would look like a
    successful merge and would resolve, netlist and pass every check that does not
    involve pins -- which is exactly how the unit-style bug in the index hid for as
    long as it did.
    """
    if not definition.pins:
        raise SymbolError(f'{definition.lib_id} has no pins to draw')

    # The pin nodes, in the same (unit, number) order the index sorted its PinDefs in,
    # so the two lists line up.  A number could in principle be declared by two body
    # styles of one unit; the index measured that this never happens, and the first
    # declaration wins if it ever does.
    ordered_pins = sorted(definition.pins, key=lambda pin: (pin.unit, pin.number))
    by_key = {}
    for unit, sub in definition.unit_nodes:
        for item in sub:
            if isinstance(item, Node) and item.tag == 'pin':
                by_key.setdefault((unit, _text(value(item, 'number'))), item)
    nodes = [by_key.get((pin.unit, pin.number)) for pin in ordered_pins]
    if any(node is None for node in nodes):
        raise SymbolError(f'{definition.lib_id}: a pin the index reported has no node '
                          f'to redraw')

    positions = pin_positions(len(ordered_pins), pitch, length)
    half = positions[0][3]
    body = Node(['symbol', Q(f'{definition.name}_1_1')])
    body.append(Node(['rectangle',
                      Node(['start', _mm(-half), _mm(-half)]),
                      Node(['end', _mm(half), _mm(half)]),
                      Node(['stroke', Node(['width', '0.254']),
                            Node(['type', 'default'])]),
                      Node(['fill', Node(['type', 'none'])])]))

    redrawn = []
    for pin, node, (x, y, angle, _) in zip(ordered_pins, nodes, positions):
        body.append(_redrawn_pin(node, x, y, angle, length))
        redrawn.append(pin._replace(at=(x, y, angle), unit=1, length=length,
                                    style='line', hidden=False))

    top = Node([definition.node[0], definition.node[1]])
    for item in definition.node[1:]:
        if isinstance(item, Node) and item.tag not in ('symbol', 'extends'):
            top.append(item)
    top.append(body)

    return definition._replace(units=(1,), pins=tuple(redrawn), node=top,
                               unit_nodes=((1, body),))


def _text(raw, default=''):
    return default if raw is None else str(raw)


def for_component(record, definition):
    """The symbol a component should be *drawn* from, given what the spec asked for.

    The one rule, in one place, because two call sites need the same answer: the
    resolver needs it to know which pins exist at all -- a 196-pin part resolves to 32
    pins if only its first unit is visible, and the other 164 come back as "no such
    pin" -- and the emitter needs it to draw the same symbol the resolver reasoned
    about.  Merging is deterministic, so both get the same object.
    """
    if definition is None or not record.get('merge_units'):
        return definition
    return merge_units(definition)

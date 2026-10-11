"""Put every pin on the connection grid, and say so when one cannot be.

A wire has to start exactly on a pin's landing or that pin is simply not connected --
KiCad will not stretch, and the netlist will not mention it.  So the landing point is
the thing this module is about, not the symbol's origin: snapping origins to the grid
is not enough, because a symbol may have pins off its own origin.

The transform, which is **proven rather than fitted**:

    (px, py) in library space  ->  (X + px, Y - py) on the sheet

Library space has y up, the sheet has y down, and the landing is the pin's own ``at``
coordinate -- not the far end of the pin.  Settled by a fixture of two resistors at
known origins whose netlist named exactly the pins it should; the three rival
candidates each failed it (see ``docs/findings.md``).  Rotation is exact for multiples
of 90 degrees, so no floating-point drift enters a coordinate.

``mirror`` is refused rather than guessed.  Which axis KiCad flips for ``(mirror x)``
on a symbol instance has not been put through the same fixture, and a wrong answer
would move every pin of that part while still producing a sheet that loads.
"""

__all__ = ['QuantizeError', 'quantize', 'symbol_transform', 'direction_transform',
           'PITCH', 'on_grid']

PITCH = 1.27

_ROTATE = {0: lambda px, py: (px, py),
           90: lambda px, py: (-py, px),
           180: lambda px, py: (-px, -py),
           270: lambda px, py: (py, -px)}


class QuantizeError(RuntimeError):
    """Raised when a placement cannot be put on the connection grid."""


def on_grid(value, pitch=PITCH):
    """Whether ``value`` is a whole number of grid steps."""
    return abs(float(value) / pitch - round(float(value) / pitch)) < 1e-9


def _rotation(angle):
    turn = int(angle) % 360
    if turn not in _ROTATE:
        raise QuantizeError(f'rotation {angle} is not a multiple of 90 degrees; '
                            f'only the four right angles are verified')
    return _ROTATE[turn]


def symbol_transform(angle, mirror, x, y, px, py):
    """A library-space point on the sheet, for a symbol placed at ``(x, y)``."""
    if mirror is not None:
        raise QuantizeError(
            'mirror is not verified against the netlist oracle yet; refusing rather '
            'than guessing which way KiCad flips the symbol')
    rx, ry = _rotation(angle)(px, py)
    return x + rx, y - ry


def direction_transform(angle, mirror, dx, dy):
    """A library-space *direction* on the sheet: rotate, then flip y with the sheet."""
    if mirror is not None:
        raise QuantizeError(
            'mirror is not verified against the netlist oracle yet; refusing rather '
            'than guessing which way KiCad flips the symbol')
    rx, ry = _rotation(angle)(dx, dy)
    return rx, -ry


def quantize(partition, resolution, placements, pins_by_ref, pitch=PITCH):
    """Return ``{'origins', 'landings', 'unresolvable', 'ok'}``.

    ``pins_by_ref`` maps a reference to the pins it uses, already filtered to its
    unit.  A pin whose landing is off-grid is *reported*, never nudged: shifting it
    silently would move the wire away from the pin and leave a net that looks
    connected and is not.
    """
    origins, landings, unresolvable = {}, {}, []
    for ref in sorted(placements):
        placement = placements[ref]
        x, y = placement['x'], placement['y']
        if not on_grid(x, pitch) or not on_grid(y, pitch):
            unresolvable.append({
                'ref': ref, 'pin': None,
                'reason': f'origin ({x}, {y}) is off the {pitch} mm grid'})
            continue
        table = {}
        for pin in pins_by_ref.get(ref, ()):
            try:
                sx, sy = symbol_transform(placement['angle'], placement['mirror'],
                                          x, y, pin.at[0], pin.at[1])
            except QuantizeError as error:
                unresolvable.append({'ref': ref, 'pin': pin.number,
                                     'reason': str(error)})
                continue
            if not on_grid(sx, pitch) or not on_grid(sy, pitch):
                unresolvable.append({
                    'ref': ref, 'pin': pin.number,
                    'reason': f'pin {pin.number} lands off the {pitch} mm grid at '
                              f'({sx}, {sy}); its lib offset does not fit the grid'})
                continue
            table[pin.number] = (round(sx, 6), round(sy, 6))
        origins[ref] = (x, y)
        landings[ref] = table
    return {'origins': origins, 'landings': landings,
            'unresolvable': unresolvable, 'ok': not unresolvable}

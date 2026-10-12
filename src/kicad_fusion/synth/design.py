"""Assemble a resolved spec into the thing the emitter draws.

The stages before this one each answer a question -- what goes on which sheet, where
does each part sit, where exactly does each pin land, what joins what.  This module
runs them in order and hands the emitter one plain dict.  It is the only place the
whole pipeline is visible at once, which is why the checks that depend on two stages
agreeing live here rather than inside either of them.

The one that matters: **every terminal the spec names must end up on a wire.**  A pin
with no wire is not an error anywhere else in the pipeline -- placement is happy, the
netlist simply omits the pin, and parity reports one missing node whose cause is
three stages back.  So the composer counts the terminals it was given against the
terminals it connected, and refuses to emit when they disagree, naming what was lost.

Determinism is a property of the whole: same spec and same libraries give the same
model, therefore the same bytes.
"""

import math
from pathlib import Path

from ..emit import kicad_sch
from . import connect as connect_module
from ..libs import redraw
from . import partition as partition_module
from . import place as place_module
from . import quantize as quantize_module

__all__ = ['DesignError', 'build_model', 'terminals_of', 'emit']

_PAPER = 'A4'
_FLAG = 'power:PWR_FLAG'
_FLAG_VALUE = 'PWR_FLAG'
_DRIVING = 'power_out'


class DesignError(RuntimeError):
    """Raised when the stages cannot be made to agree on a complete design."""


def terminals_of(resolution):
    """Every ``(net, ref, pin number)`` the spec asked for, sorted and deduplicated."""
    found = set()
    for net in resolution['nets']:
        for terminal in net['terminals']:
            if terminal['number'] is not None:
                found.add((net['name'], terminal['ref'], terminal['number']))
    return found


def supply_flags(resolution, symbols):
    """The supplies that need a flag, as ``{net name: lib_id}``.

    A net the spec calls a supply is one KiCad must see as *driven*.  ERC's
    ``power_pin_not_driven`` fires whenever a ``power_in`` pin sits on a net with no
    ``power_out`` pin to feed it, and that failure is invisible in the netlist: the
    design is connected exactly as specified and is still electrically wrong.  This
    was not predicted from the ERC documentation alone -- it is what `kfr synth sch`
    on ``boards/blink.yaml`` actually reported, on U1's ``VI`` and ``GND``.

    Whether a net needs a flag is measured from the pins really on it, not inferred
    from its name: a net carrying a regulator's ``power_out`` is driven already and
    gets nothing.  Which nets are supplies is the spec's clause, not this module's
    knowledge -- a fact about the design, not about KiCad.
    """
    flags = {}
    for net in resolution['nets']:
        if not net.get('supply'):
            continue
        driven = False
        for terminal in net['terminals']:
            definition = symbols.get(resolution['components'][terminal['ref']]['lib_id'])
            if definition is None:
                continue
            wanted = terminal['number']
            if any(pin.number == wanted and pin.type == _DRIVING
                   for pin in definition.pins):
                driven = True
                break
        if not driven:
            flags[net['name']] = _FLAG
    return flags


def _with_flags(resolution, symbols):
    """A copy of ``resolution`` carrying a flag on every undriven supply net.

    A copy, not an edit: the resolution report records what the resolver decided, and
    the flags are decided here.  Merging them would leave the report claiming the
    resolver chose a symbol it was never asked about.
    """
    flags = supply_flags(resolution, symbols)
    if not flags:
        return resolution, {}

    derived = dict(resolution)
    derived['components'] = dict(resolution['components'])
    derived['nets'] = []
    chosen = {}

    for index, net in enumerate(resolution['nets'], start=1):
        if net['name'] not in flags:
            derived['nets'].append(net)
            continue
        lib_id = flags[net['name']]
        definition = symbols.get(lib_id)
        if definition is None:
            raise DesignError(f'{lib_id} is not in the installed libraries, so '
                              f'{net["name"]} cannot be marked as driven')
        unit = 1
        pins = [pin for pin in definition.pins if pin.unit in (0, unit)]
        # A flag is a one-pin part.  A symbol with more would join two nets and the
        # netlist would then disagree with the spec in a way nothing downstream
        # could attribute.
        if len(pins) != 1:
            raise DesignError(f'{lib_id} has {len(pins)} pin(s); a supply flag must '
                              f'be a one-pin part')
        ref = f'#FLG{index}'
        derived['components'][ref] = {
            'ref': ref, 'value': _FLAG_VALUE, 'unit': unit, 'rotate': 0,
            'mirror': None, 'near': None, 'supply': False, 'lib_id': lib_id,
            'footprint': None,
            'pins': {pin.name: pin.number for pin in pins if pin.name},
            'pin_numbers': [pin.number for pin in pins],
            'hidden_power_pins': [], 'footprint_pads': [], 'unmatched_pins': [],
            'selectors_present': [], 'selector_used': None, 'ok': True,
        }
        chosen[ref] = net['name']
        derived['nets'].append({
            'name': net['name'], 'supply': net.get('supply'), 'ok': net.get('ok'),
            'terminals': list(net['terminals']) + [
                {'ref': ref, 'pin': pins[0].number, 'number': pins[0].number}],
        })
    return derived, chosen


def build_model(spec, resolution, symbols, paper=None):
    """Run partition, place, quantize and connect; return ``(model, report)``."""
    if not resolution.get('ok'):
        raise DesignError('the spec did not resolve; there is nothing to draw')
    paper = paper or spec.get('paper') or _PAPER

    asked = terminals_of(resolution)
    resolution, flags = _with_flags(resolution, symbols)
    sheets = partition_module.partition(spec, resolution)

    # Definitions come first, because placement needs to know how big the hub is: a
    # ring is only outside a part if it is drawn outside that part's *body*, and the
    # body is a property of the symbol rather than of the spec.
    definitions = {}
    for ref in sorted(resolution['components']):
        record = resolution['components'][ref]
        definition = symbols.get(record['lib_id'])
        if definition is None:
            raise DesignError(f'{ref}: {record["lib_id"]} is no longer in the libraries')
        definition = redraw.for_component(record, definition)
        definitions[ref] = definition

    placements = place_module.place(
        sheets, resolution, paper=paper,
        hub_reach=_hub_reach(resolution, definitions),
        ring_anchors=_ring_anchors(sheets, resolution, definitions))

    pins_by_ref = {}
    for ref in sorted(placements):
        record = resolution['components'][ref]
        definition = definitions[ref]
        pins_by_ref[ref] = [pin for pin in definition.pins
                            if pin.unit in (0, record['unit'])]

    quantized = quantize_module.quantize(sheets, resolution, placements, pins_by_ref)
    if not quantized['ok']:
        raise DesignError(
            'these pins cannot be put on the connection grid, so a wire could not '
            'reach them: ' + '; '.join(
                f'{item["ref"]}.{item["pin"] or "?"} {item["reason"]}'
                for item in quantized['unresolvable']))

    wiring = connect_module.connect(sheets, resolution, quantized, pins_by_ref,
                                    placements, definitions, paper=paper)
    if wiring['unrouted']:
        raise DesignError(
            'these terminals were not connected: ' + '; '.join(
                f'{item["net"]}: {item["ref"] or "?"}.{item["pin"] or "?"} '
                f'({item["reason"]})' for item in wiring['unrouted']))

    # The cross-stage check.  A terminal can survive quantize (it has a landing) and
    # still never reach a stub -- a name mismatch between the two, most likely -- and
    # that would show up in the acceptance run as a missing netlist node with no
    # indication of where it went.  Checked in all three directions: nothing the spec
    # asked for was dropped on the way here, nothing wanted went unwired, and no wire
    # leads anywhere nobody asked about.
    wanted = terminals_of(resolution)
    drawn = {(stub['net'], stub['ref'], stub['pin']) for stub in wiring['stubs']}
    dropped = asked - wanted
    if dropped:
        raise DesignError(
            f'{len(dropped)} terminal(s) the spec names were lost adding supply '
            f'flags: ' + ', '.join(f'{net}:{ref}.{number}'
                                   for net, ref, number in sorted(dropped)))
    missing = wanted - drawn
    if missing:
        raise DesignError(
            f'{len(missing)} terminal(s) have no wire: '
            + ', '.join(f'{net}:{ref}.{number}' for net, ref, number in sorted(missing)))
    extra = drawn - wanted
    if extra:
        raise DesignError(
            f'{len(extra)} wire(s) lead to terminals nothing asked for: '
            + ', '.join(f'{net}:{ref}.{number}' for net, ref, number in sorted(extra)))

    model = {
        'project': spec['project'],
        'paper': paper,
        'title': spec['project'],
        'lib_symbols': [definitions[ref] for ref in sorted(definitions)],
        'symbols': [_symbol_entry(ref, placements[ref], resolution['components'][ref],
                                  definitions[ref]) for ref in sorted(placements)],
        'wires': sorted(wiring['wires'], key=lambda item: (item['net'], item['key'])),
        'junctions': sorted(set(wiring['junctions'])),
        'labels': sorted(wiring['labels'], key=lambda item: (item['net'], item['key'])),
        'libraries': {name: str(path) for name, path in sorted(_libraries(spec).items())},
    }
    report = {
        'project': spec['project'],
        'paper': paper,
        'sheets': len(sheets['sheets']),
        'components': len(model['symbols']),
        'supply_flags': {ref: net for ref, net in sorted(flags.items())},
        'nets': len(sheets['sheets'][0]['nets']),
        'terminals': len(asked),
        'wires': len(model['wires']),
        'junctions': len(model['junctions']),
        'labels': len(model['labels']),
        'routed': sorted(wiring['routed']),
        'lib_symbols': len(model['lib_symbols']),
    }
    return model, report


def _ring_anchors(sheets, resolution, definitions):
    """``{follower ref: (px, py)}`` -- the hub pin, in cells, each follower should be
    radially outward from.

    This is the whole difference between a fanout that routes and one that does not.
    Handing ring positions out in name order left a pin on one edge with the test land
    diametrically opposite, so its wire had to get past every other wire; 164 of 196
    nets came back unroutable.  Handing them out by angle was better but still wrong:
    the ring is bigger than the part, so the wires spread as they leave and all the
    bends land on the same column, where they overlap -- and overlapping is what the
    router refuses, correctly, because in KiCad it is a short.

    Matching *edge and fraction* instead makes every wire a straight line along one
    axis, from its pin to a point radially beyond it.  Straight radial wires from a
    convex outline cannot cross or lie along one another, so there is nothing left for
    the search to get wrong.

    A net may hold more than one of the hub's pins -- the part's ground is 19 balls, and
    a supply is 9 -- because those balls are one node inside the package.  Each of them
    still has its own land on the ring, so the pins are paired with the lands in the
    order both were declared.  The spec numbers its lands in the symbol's own pin order,
    so pairing in that order puts every land radially outward from the ball it serves,
    which keeps the wires straight; which ball serves which land is otherwise a free
    choice, ground being ground.
    """
    hubs = sorted({entry['around'] for entry in resolution['components'].values()
                   if entry.get('around')})
    if len(hubs) != 1:
        return None
    hub = hubs[0]
    definition = definitions.get(hub)
    if definition is None:
        return None
    pins = {pin.number: pin for pin in definition.pins}
    declared = {pin.number: index for index, pin in enumerate(definition.pins)}

    anchors = {}
    for net in sheets['sheets'][0]['nets']:
        mine = [t['number'] for t in net['terminals'] if t['ref'] == hub]
        theirs = [t['ref'] for t in net['terminals'] if t['ref'] != hub]
        if not mine or len(mine) != len(theirs):
            continue
        mine.sort(key=lambda number: declared.get(number, 0))
        for number, ref in zip(mine, sorted(theirs, key=_ref_index)):
            pin = pins.get(number)
            if pin is None:
                continue
            # The pin's own library coordinate is already its offset from the part's
            # origin -- but library y points up and the sheet's points down, so it is
            # negated here.  Get that wrong and every land lands on the opposite side of
            # the part from its pin, which is not an error the router can report: it just
            # draws long wires that cross everything on the way, and eventually refuses.
            anchors[ref] = (int(round(pin.at[0] / quantize_module.PITCH)),
                            -int(round(pin.at[1] / quantize_module.PITCH)))
    return anchors or None


def _ref_index(ref):
    """A reference as ``(its number, itself)``, so TP9 sorts before TP10."""
    digits = ''.join(character for character in str(ref) if character.isdigit())
    return (int(digits) if digits else 0, str(ref))


def _libraries(spec):
    """``{nickname: path}`` for the project libraries the spec names.

    The sheet embeds every symbol it draws, so it opens and netlists without these --
    but its symbols still name a library, and a project that names a library it does not
    hold is a project nobody can edit.  KiCad says exactly that in ERC.  The spec already
    has to say where its libraries are, for the resolver's sake; the emitter needs the
    same answer, and it comes from the same place.
    """
    found = {}
    for entry in spec.get('libs') or ():
        path = Path(entry)
        if not path.is_absolute() and spec.get('path'):
            path = Path(spec['path']).parent / entry
        found[path.stem] = path
    return found


def _hub_reach(resolution, definitions):
    """How far, in grid cells, the widest hub's body reaches from its own origin.

    Measured from the symbol's own geometry rather than assumed from the pin spread,
    because the body is what a ring has to clear.
    """
    reach = 0
    for ref, entry in resolution['components'].items():
        if not entry.get('around'):
            continue
        definition = definitions.get(entry['around'])
        if definition is None:
            continue
        points = []
        for _, unit in definition.unit_nodes:
            for lx, ly in redraw.body_points(unit):
                points.append((lx, ly))
        if points:
            reach = max(reach, max(abs(x) for x, _ in points),
                        max(abs(y) for _, y in points))
    return int(reach / quantize_module.PITCH) + 1 if reach else 0


def _symbol_entry(ref, placement, record, definition):
    """One placed part in the emitter's terms.

    The value comes from the spec when the spec gave one and from the symbol
    otherwise, which is what a person sees when they open a symbol with an unset
    value: the library's own default.  The footprint is the resolved one, never the
    library's -- a library symbol's Footprint field is a filter pattern, not a part.
    """
    value = record.get('value')
    if value is None:
        value = definition.properties.get('Value')
    return {
        'ref': ref,
        'lib_id': record['lib_id'],
        'at': [placement['x'], placement['y']],
        'angle': placement['angle'],
        'mirror': placement['mirror'],
        'unit': placement['unit'],
        'value': value,
        'footprint': record.get('footprint'),
        'datasheet': _property_text(definition, 'Datasheet'),
        'description': _property_text(definition, 'Description'),
        'pin_numbers': list(record['pin_numbers']),
    }


def _property_text(definition, name):
    raw = definition.properties.get(name)
    return raw if isinstance(raw, str) else None


def emit(model, outdir):
    """Write the model out.  A thin alias so callers need not know the emitter."""
    return kicad_sch.write_project(model, outdir)

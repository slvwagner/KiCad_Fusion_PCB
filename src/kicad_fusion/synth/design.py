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

from ..emit import kicad_sch
from . import connect as connect_module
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
    placements = place_module.place(sheets, resolution, paper=paper)

    pins_by_ref = {}
    definitions = {}
    for ref in sorted(placements):
        record = resolution['components'][ref]
        definition = symbols.get(record['lib_id'])
        if definition is None:
            raise DesignError(f'{ref}: {record["lib_id"]} is no longer in the libraries')
        definitions[ref] = definition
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

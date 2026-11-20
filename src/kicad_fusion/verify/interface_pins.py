"""Compare two connectors' pin tables across two designs, pin by pin, under a stated mapping.

Read-only.  For two boards joined by a cable the question is whether pin *n* of
one connector carries the signal its partner pin expects, and whether the cable
has to be straight or reversing.  That used to be answered by reading two pad
tables side by side; this prints both tables, the mapping, and the agreement.

    python -m kicad_fusion.verify.interface_pins <designA> <refX> <designB> <refY>
        [--rule straight|reversed|both] [--strip-prefix-a P ...]
        [--strip-prefix-b P ...] [--ignore-pad NAME ...]
        [--source-a board|schematic] [--source-b board|schematic] [--out REPORT.json]

A design is anything :func:`kicad_fusion.ir.fusion.read_documents` reads (an
archive, a document container, bare XML) or a KiCad board.  The pin table comes
from the board when the file has one -- every pad of the connector's package with
the signal that contacts it -- and from the schematic otherwise, through the
device's pin-to-pad table.

Two mapping rules: ``straight`` pairs pin *n* with pin *n*; ``reversed`` pairs
pin *n* with pin *N + 1 - n*.  Each rule is scored; with ``both`` the report
names the rule with the most agreements and, on a tie, names both and picks
neither.  Exit 0 when a requested rule agrees on every pin, 5 when none does, 2
for input that cannot be read or compared.

What is stated and what is never fitted:

* **Agreement is by name**, after the normalisation the caller stated: a prefix
  to strip from one side (``--strip-prefix-a``), given because one board names a
  net per channel and the other does not.  The tool does not look for a prefix
  that would make more pins agree, for the reason ``keepouts --offset-mm`` does
  not fit an offset: a fitted normalisation agrees with anything.  Raw names are
  always printed beside the normalised ones.
* **Two names that differ are a disagreement**, also when a person would read
  them as the same signal under another name.  That reading is the person's;
  ``disagreeing_pins`` lists both raw names for it.
* **Two unconnected pins agree** and are marked ``both_unconnected``, so eight
  agreements made of eight empty pins do not read as a result.

Refused, exit 2: connectors with different pin counts; pad names that are not
the numbers 1..N exactly once; a pad with another name that carries a net (a
shield, a mounting pad tied to ground) unless ``--ignore-pad`` names it.  A pad
with another name and no net is left out and listed under ``excluded_pads``.
"""

import argparse
import sys
from pathlib import Path

from .. import evidence, readonly
from ..ir import fusion, inspect_design, sexpr

__all__ = ['InterfaceError', 'RULES', 'pin_table', 'normalise', 'compare']

RULES = ('straight', 'reversed')


class InterfaceError(ValueError):
    """Raised for two connectors this cannot compare without guessing."""


def _kicad_pads(text, reference, label):
    try:
        board = sexpr.parse(text)
    except sexpr.SExprError as error:
        raise InterfaceError(f'{label} is not a readable KiCad board: {error}') from None
    if getattr(board, 'tag', None) != 'kicad_pcb':
        raise InterfaceError(f'{label} is not a KiCad board')
    found = []
    for footprint in sexpr.children(board, 'footprint'):
        for prop in sexpr.children(footprint, 'property'):
            if len(prop) > 2 and str(prop[1]) == 'Reference' and str(prop[2]) == reference:
                found.append(footprint)
    if len(found) != 1:
        raise InterfaceError('expected exactly one footprint %r in %s, found %d'
                             % (reference, label, len(found)))
    rows = []
    for pad in sexpr.children(found[0], 'pad'):
        net = sexpr.child(pad, 'net')
        name = None
        if net is not None:
            leaves = [str(item) for item in list(net)[1:]]
            # ``(net "GND")``, ``(net 1 "GND")``, and ``(net 0)`` for unconnected
            name = (leaves[-1] if leaves and leaves != ['0'] else None) or None
        rows.append((str(pad[1]) if len(pad) > 1 else '', name))
    return str(found[0][1]) if len(found[0]) > 1 else None, rows


def _native_pads(documents, reference, source, label):
    available = [kind for kind in ('board', 'schematic') if documents[kind] is not None]
    chosen = source or available[0]
    if chosen not in available:
        raise InterfaceError(f'{label} holds no {chosen} document')
    drawing = fusion.parse_eagle(documents[chosen], label).find('drawing')
    if chosen == 'board':
        table = inspect_design.pads(drawing, [reference])[reference]
        return chosen, table['package'], [(row['name'], row['net']) for row in table['pads']]
    schematic = drawing.find('schematic')
    part = [p for p in schematic.findall('parts/part') if p.get('name') == reference]
    if len(part) != 1:
        raise InterfaceError('expected exactly one part %r in %s, found %d'
                             % (reference, label, len(part)))
    pads = {}
    for (name, _gate, _pin), pad in inspect_design._pin_pads(schematic).items():
        if name == reference:
            for one in (pad or '').split():
                pads.setdefault(one, None)
    if not pads:
        raise InterfaceError('the libraries in %s do not resolve the pads of part %r'
                             % (label, reference))
    for net in inspect_design.nets(drawing):
        for pin in net['pins']:
            if pin['part'] != reference:
                continue
            if pin['pad'] is None:
                raise InterfaceError('pin %r of %r in %s has no pad in its device table'
                                     % (pin['pin'], reference, label))
            for one in pin['pad'].split():
                if pads.get(one) not in (None, net['name']):
                    raise InterfaceError('pad %r of %r is on two nets in %s'
                                         % (one, reference, label))
                pads[one] = net['name']
    _, device = inspect_design._device(schematic, part[0])
    return chosen, None if device is None else device.get('package'), list(pads.items())


def pin_table(path, reference, source=None, ignore=()):
    """One connector's pins: ``{'pins': {1: net or None, ...}, ...}`` bound to the file.

    Raises :class:`InterfaceError` (or the loader's error) for anything that
    would need a guess; see the module docstring for what is refused.
    """
    path = Path(path)
    try:
        payload = path.read_bytes()
    except OSError as error:
        raise InterfaceError(f'{path} cannot be read: {error}') from None
    if payload[:64].lstrip(b'\xef\xbb\xbf \t\r\n').startswith(b'('):
        if source == 'schematic':
            raise InterfaceError(f'{path.name} is a KiCad board; it holds no schematic')
        form, used = 'kicad', 'board'
        package, rows = _kicad_pads(payload.decode('utf-8-sig'), reference, path.name)
    else:
        form = 'native'
        used, package, rows = _native_pads(
            fusion.documents_from_bytes(payload, path.name), reference, source, path.name)
    pins, excluded, ignored = {}, [], []
    for name, net in rows:
        if name in ignore:
            ignored.append({'pad': name, 'net': net})
        elif name.isascii() and name.isdigit() and str(int(name)) == name:
            if int(name) in pins:
                raise InterfaceError('%s has pad %s twice in %s' % (reference, name, path.name))
            pins[int(name)] = net
        elif net is None:
            excluded.append(name)
        else:
            raise InterfaceError(
                'pad %r of %s in %s is not a pin number and carries net %r; name it with '
                '--ignore-pad to leave it out' % (name, reference, path.name, net))
    if sorted(pins) != list(range(1, len(pins) + 1)) or not pins:
        raise InterfaceError('the numbered pads of %s in %s are %s, not 1..N'
                             % (reference, path.name, sorted(pins)))
    return {'path': str(path), 'sha256': evidence.digest_bytes(payload), 'format': form,
            'source': used, 'reference': reference, 'package': package,
            'pin_count': len(pins), 'pins': pins, 'excluded_pads': excluded,
            'ignored_pads': ignored}


def normalise(name, prefixes=()):
    """``name`` without the first of ``prefixes`` it starts with; ``None`` stays ``None``."""
    if name is None:
        return None
    for prefix in prefixes:
        if prefix and name.startswith(prefix):
            return name[len(prefix):]
    return name


def compare(table_a, table_b, rules=RULES, strip_a=(), strip_b=()):
    """Score each rule in ``rules``; returns the report body.  Raises on unequal counts."""
    count = table_a['pin_count']
    if count != table_b['pin_count']:
        raise InterfaceError('%s has %d pins and %s has %d; no mapping rule pairs them'
                             % (table_a['reference'], count, table_b['reference'],
                                table_b['pin_count']))
    scored = {}
    for rule in rules:
        if rule not in RULES:
            raise InterfaceError('unknown mapping rule %r' % rule)
        rows = []
        for pin in range(1, count + 1):
            partner = pin if rule == 'straight' else count + 1 - pin
            raw_a, raw_b = table_a['pins'][pin], table_b['pins'][partner]
            name_a, name_b = normalise(raw_a, strip_a), normalise(raw_b, strip_b)
            rows.append({'pin_a': pin, 'pin_b': partner, 'net_a': raw_a, 'net_b': raw_b,
                         'normalised_a': name_a, 'normalised_b': name_b,
                         'agree': name_a == name_b,
                         'both_unconnected': raw_a is None and raw_b is None})
        scored[rule] = {
            'agree': sum(1 for row in rows if row['agree']),
            'agree_connected': sum(1 for row in rows
                                   if row['agree'] and not row['both_unconnected']),
            'of': count,
            'disagreeing_pins': [row['pin_a'] for row in rows if not row['agree']],
            'pins': rows}
    top = max(result['agree'] for result in scored.values())
    best = [rule for rule in rules if scored[rule]['agree'] == top]
    return {'pin_count': count, 'rules': scored,
            'best_rule': best[0] if len(best) == 1 else None,
            'best_rules_tied': best if len(best) > 1 else [],
            'all_agree_under': [rule for rule in rules if scored[rule]['agree'] == count],
            'normalisation': {'strip_prefix_a': list(strip_a),
                              'strip_prefix_b': list(strip_b),
                              'basis': 'stated on the command line, never fitted'}}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Compare two connectors pin by pin across two designs. Read-only. '
                    'Exit 0 when a requested rule agrees on every pin, 5 when none '
                    'does, 2 for input that cannot be read or compared.')
    parser.add_argument('design_a', type=Path)
    parser.add_argument('ref_a')
    parser.add_argument('design_b', type=Path)
    parser.add_argument('ref_b')
    parser.add_argument('--rule', choices=RULES + ('both',), default='both')
    parser.add_argument('--strip-prefix-a', action='append', default=[], metavar='P',
                        help='a prefix to remove from net names of design A before comparing')
    parser.add_argument('--strip-prefix-b', action='append', default=[], metavar='P')
    parser.add_argument('--ignore-pad', action='append', default=[], metavar='NAME',
                        help='a pad that is not a pin (a shield) to leave out on both sides')
    parser.add_argument('--source-a', choices=('board', 'schematic'))
    parser.add_argument('--source-b', choices=('board', 'schematic'))
    parser.add_argument('--out', type=Path,
                        help='write the report here (UTF-8) and not to stdout')
    args = parser.parse_args(argv)
    try:
        table_a = pin_table(args.design_a, args.ref_a, args.source_a, args.ignore_pad)
        table_b = pin_table(args.design_b, args.ref_b, args.source_b, args.ignore_pad)
        rules = RULES if args.rule == 'both' else (args.rule,)
        body = compare(table_a, table_b, rules, args.strip_prefix_a, args.strip_prefix_b)
        for table in (table_a, table_b):
            table['pins'] = {str(pin): net for pin, net in table['pins'].items()}
        report = {'a': table_a, 'b': table_b, **body}
        readonly.emit(report, args.out, [args.design_a, args.design_b])
    except (ValueError, OSError) as error:
        print(f'interface_pins: {error}', file=sys.stderr)
        return readonly.TOOLING
    return readonly.OK if report['all_agree_under'] else readonly.FINDINGS


if __name__ == '__main__':
    raise SystemExit(main())

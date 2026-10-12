"""Write ``rt1062.yaml`` from the part's own symbol.

A 196-ball fanout is not a file anybody should type.  Every ball of the RT1062 gets a
test land, the lands go on a ring around the part, and each net joins a ball to its
land -- 197 components and 164 nets, all of it derivable from the symbol that is
already sitting next to this script.

Run it from the repository root, with the package importable:

    PYTHONPATH=src python boards/rt1062/make_spec.py

**Nets are grouped by pin name, not by ball.**  The symbol has 196 balls but only 164
distinct names, and every one of the duplicates is a supply or ground ball -- 19
``VSS``, 9 ``VDD_SOC_IN``, 3 ``NVCC_GPIO``, and five pairs.  Those balls are the same
copper inside the package; a netlist that gave each its own net would be asserting a
topology the part cannot have.  KiCad says so itself: it reports a ground power output
that is not on a ground net, and it reported all 19 of them the first time this board
was built the other way.

**Ground balls share one net called ``GND``**, because that is what KiCad's ground
rule wants a ground net to be called -- a net named ``VSS`` is reported just the same
as one named ``VSS_A14``, which was measured, not assumed.  Naming the rail the chip
grounds itself to after what it grounds itself to is the design decision; which of the
19 balls lands opposite which of the 19 lands is not, and the placer pairs them in the
order both were declared.

This script is the reason the spec is tracked rather than generated on the fly: the
board has to be reproducible from the symbol, and the header of the file it writes
points back here.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / 'src'))

from kicad_fusion.libs.symbol_index import SymbolIndex               # noqa: E402

LIBRARY = 'rt1062.kicad_sym'
LIB_ID = 'rt1062:NXP_MIMXRT1062DVJ6B'
PART = 'U1'
LAND = 'Connector:TestPoint'

# The names a net must not carry if KiCad is to accept the pin as grounded.  Kept as a
# board's own decision rather than a rule in the package: which of a part's rails is
# *the* ground is a fact about the design, and this is the design.
GROUND = 'GND'
GROUND_NAMES = ('VSS',)

HEADER = """\
# A 14x14 pin fanout: every ball of the RT1062 brought out to its own test land, the
# lands arranged in a ring around the part.
#
# Generated -- do not edit by hand.  Rewrite it with
#
#     PYTHONPATH=src python boards/rt1062/make_spec.py
#
# which reads the symbol beside this file.  See the top of that script for why the nets
# are grouped by pin name and why the ground balls all share one called GND.
"""


def _scalar(text):
    """A pin name as a YAML scalar.  Quoted unless it is plainly safe.

    The spec reader takes a deliberately small subset, so anything that could start a
    comment, open a flow collection or carry a colon is quoted rather than argued about.
    """
    safe = text and all(character.isalnum() or character in '_-+./' for character in text)
    return text if safe else '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'


def groups_of(pins):
    """``[(net name, [pin number, ...]), ...]`` in the order the symbol declares them.

    Grouped by pin name, first appearance wins the position -- so the net list reads in
    the same order as the part's own pins, and regenerating gives the same file.
    """
    order, by_name = [], {}
    for pin in pins:
        if pin.name not in by_name:
            by_name[pin.name] = []
            order.append(pin.name)
        by_name[pin.name].append(pin.number)
    return [(GROUND if name in GROUND_NAMES else _scalar(name), by_name[name])
            for name in order]


def render(pins):
    """The spec file, as text."""
    lands = {pin.number: f'TP{index}' for index, pin in enumerate(pins, start=1)}
    out = [HEADER, '\nproject: rt1062\npaper: A2\nseed: 0\n\nlibs:\n',
           f'  - {LIBRARY}\n\ncomponents:\n',
           f'  - ref: {PART}\n    value: MIMXRT1062DVJ6B\n    symbol: {LIB_ID}\n'
           f'    merge_units: true\n']
    for pin in pins:
        out.append(f'\n  - ref: {lands[pin.number]}\n    value: TestPoint\n'
                   f'    symbol: {LAND}\n    around: {PART}\n')
    out.append('\nnets:\n')
    for name, numbers in groups_of(pins):
        joined = ', '.join([f'{PART}.{number}' for number in numbers]
                           + [f'{lands[number]}.1' for number in numbers])
        out.append(f'\n  - name: {name}\n    terminals: [{joined}]\n')
    return ''.join(out)


def main():
    index = SymbolIndex([HERE / LIBRARY])
    definition = index.get(LIB_ID)
    if definition is None:
        raise SystemExit(f'{LIB_ID} is not in {HERE / LIBRARY}')
    # The symbol is one part in eleven units; the spec merges them, so every pin is a
    # ball of the part.  Pins are already in the symbol's own order.
    pins = sorted(definition.pins, key=lambda pin: (pin.unit, pin.number))
    names = groups_of(pins)
    target = HERE / 'rt1062.yaml'
    target.write_text(render(pins), encoding='utf-8', newline='\n')
    print(f'{target}: {len(pins)} lands, {len(names)} nets')


if __name__ == '__main__':
    main()

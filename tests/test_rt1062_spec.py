"""boards/rt1062: the generated spec, checked against the symbol it is generated from.

The board is 196 lands and 164 nets, which is not a file anybody reviews by reading.
What makes it reviewable is that it is *generated* -- so the check that matters is that
the tracked file is exactly what the generator writes today, and that the generator's two
decisions (group nets by pin name; call the ground net GND) come out the way the board
documents them.

Needs no KiCad: the symbol library is in the repository and `ir/sexpr.py` reads it.
"""

import importlib.util
import unittest
from pathlib import Path

from kicad_fusion.ir import spec as spec_module
from kicad_fusion.libs.symbol_index import SymbolIndex

BOARD = Path(__file__).resolve().parent.parent / 'boards' / 'rt1062'
HUB = 'U1'
BALLS = 196
NAMES = 164


def load_generator():
    found = importlib.util.spec_from_file_location('rt1062_make_spec',
                                                   BOARD / 'make_spec.py')
    module = importlib.util.module_from_spec(found)
    found.loader.exec_module(module)
    return module


def split(terminals, hub):
    """The spec's ``REF.PIN`` terminal strings, split, filtered to the hub or the lands."""
    found = []
    for token in terminals:
        ref, _, number = str(token).partition('.')
        if (ref == HUB) == hub:
            found.append((ref, number))
    return found


class Rt1062SpecTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.generator = load_generator()
        definition = SymbolIndex([BOARD / 'rt1062.kicad_sym']).get(
            'rt1062:NXP_MIMXRT1062DVJ6B')
        cls.pins = sorted(definition.pins, key=lambda pin: (pin.unit, pin.number))

    def rendered(self):
        return self.generator.render(self.pins)

    def test_the_tracked_file_is_what_the_generator_writes_today(self):
        # The point of a generated board file is that it is reproducible.  Edit it by
        # hand and this fails, which is the intended outcome.
        self.assertEqual(self.rendered(),
                         (BOARD / 'rt1062.yaml').read_text(encoding='utf-8'))

    def test_the_spec_parses_back_and_is_the_shape_the_board_claims(self):
        found = spec_module.parse_document(self.rendered(), source='rt1062.yaml')
        self.assertEqual(found['project'], 'rt1062')
        self.assertEqual(found['paper'], 'A2')
        self.assertEqual(len(found['components']), BALLS + 1)
        self.assertEqual(len(found['nets']), NAMES)

    def test_every_ball_gets_a_land_of_its_own(self):
        found = spec_module.parse_document(self.rendered(), source='rt1062.yaml')
        lands = [item for item in found['components'] if item['ref'] != 'U1']
        self.assertEqual(len(lands), BALLS)
        self.assertEqual({land['around'] for land in lands}, {'U1'})
        self.assertEqual(len({land['ref'] for land in lands}), BALLS)

    def test_balls_that_share_a_pin_name_share_a_net(self):
        # 196 balls, 164 names: every duplicate is a supply or ground ball, and those
        # balls are one node inside the package.  A net per ball would assert a topology
        # the part cannot have.
        found = spec_module.parse_document(self.rendered(), source='rt1062.yaml')
        names = {net['name'] for net in found['nets']}
        self.assertEqual(len(names), NAMES)
        self.assertEqual(len({self.pins[index].name for index in range(BALLS)}), NAMES)

    def test_the_ground_balls_share_one_net_called_gnd(self):
        # KiCad's ground rule matches net names against a GND pattern, and `VSS` is not
        # in it -- measured by renaming one offending net and watching which warning
        # went away.  So the rail the chip grounds itself to is named for that, not for
        # the ball's own function name.
        found = spec_module.parse_document(self.rendered(), source='rt1062.yaml')
        ground = next(net for net in found['nets'] if net['name'] == 'GND')
        balls = split(ground['terminals'], hub=True)
        self.assertEqual(len(balls), 19)
        self.assertEqual(len(ground['terminals']), 38, 'one land per ball')
        self.assertNotIn('VSS', {net['name'] for net in found['nets']})

    def test_the_lands_are_numbered_in_the_symbols_own_pin_order(self):
        # The placer pairs a net's lands with its balls in declaration order, which is
        # only the right pairing if the spec declared both in that order: balls by the
        # symbol's own pin order, lands by their number.  Get either backwards and every
        # land still gets a position -- just a different one, with a wire that has to go
        # round the part to reach its ball.
        found = spec_module.parse_document(self.rendered(), source='rt1062.yaml')
        lands = [item['ref'] for item in found['components'] if item['ref'] != 'U1']
        self.assertEqual(lands, [f'TP{index}' for index in range(1, BALLS + 1)])
        by_number = {pin.number: index for index, pin in enumerate(self.pins)}
        for net in found['nets']:
            balls = split(net['terminals'], hub=True)
            theirs = split(net['terminals'], hub=False)
            self.assertEqual(len(balls), len(theirs), net['name'])
            indices = [by_number[number] for _, number in balls]
            self.assertEqual(indices, sorted(indices), f'{net["name"]}: balls')
            numbers = [int(ref[2:]) for ref, _ in theirs]
            self.assertEqual(numbers, sorted(numbers), f'{net["name"]}: lands')

    def test_the_generator_is_deterministic(self):
        self.assertEqual(self.rendered(), self.rendered())


if __name__ == '__main__':
    unittest.main()

"""libs/redraw.py: drawing a multi-unit part as one symbol.

The properties checked here are the ones a merge could break silently -- a lost pin, a
lost unit, a pin left hidden -- all of which produce a symbol that resolves, netlists and
loads, and disagrees with the part.
"""

import unittest

from kicad_fusion.ir.sexpr import children, dumps, parse, value
from kicad_fusion.libs import redraw
from kicad_fusion.libs.symbol_index import PinDef, SymbolDef

# Two units, one pin each, and the second pin hidden -- the shape the RT1062's power
# unit has, where a library hides the balls it expects to be wired by convention.
TWO_UNITS = '''(symbol "U"
\t(property "Reference" "U" (at 0 0 0) (effects (font (size 1.27 1.27))))
\t(property "Value" "U" (at 0 0 0) (effects (font (size 1.27 1.27))))
\t(symbol "U_1_1"
\t\t(pin passive line (at 0 5.08 270) (length 2.54)
\t\t\t(name "A" (effects (font (size 1.27 1.27))))
\t\t\t(number "1" (effects (font (size 1.27 1.27))))))
\t(symbol "U_2_1"
\t\t(pin power_out line (at 0 -5.08 90) (length 2.54) (hide yes)
\t\t\t(name "VSS" (effects (font (size 1.27 1.27)) (hide yes)))
\t\t\t(number "2" (effects (font (size 1.27 1.27)) (hide yes)))))
\t(embedded_fonts no))
'''


def definition(text=TWO_UNITS, lib_id='demo:U', pins=None):
    node = parse(text)
    if pins is None:
        pins = (PinDef(number='1', name='A', type='passive', unit=1, hidden=False,
                       alternates=(), at=(0.0, 5.08, 270.0), length=2.54, style='line'),
                PinDef(number='2', name='VSS', type='power_out', unit=2, hidden=True,
                       alternates=(), at=(0.0, -5.08, 90.0), length=2.54, style='line'))
    return SymbolDef(
        library=lib_id.partition(':')[0], name=lib_id.partition(':')[2], lib_id=lib_id,
        units=(1, 2), power=False, properties={'Reference': 'U', 'Value': 'U'},
        node=node, property_nodes=tuple(children(node, 'property')),
        unit_nodes=tuple((index + 1, sub) for index, sub in
                         enumerate(children(node, 'symbol'))),
        pins=pins)


class MergeUnitsTest(unittest.TestCase):

    def test_every_pin_of_every_unit_survives_the_merge(self):
        merged = redraw.merge_units(definition())
        self.assertEqual([pin.number for pin in merged.pins], ['1', '2'])
        self.assertEqual(merged.units, (1,))
        self.assertEqual({pin.unit for pin in merged.pins}, {1})

    def test_a_hidden_pin_is_drawn_like_any_other(self):
        # A hidden pin is one KiCad connects *by name* rather than by the wire the sheet
        # draws to it.  Merging draws every pin and the composer wires every pin, so
        # leaving the flag on asserts a connection the sheet does not have -- and ERC
        # reads the flag, not the wire.
        merged = redraw.merge_units(definition())
        self.assertNotIn('(hide yes)', dumps(merged.node))
        self.assertFalse(any(pin.hidden for pin in merged.pins))

    def test_a_hidden_pin_still_carries_its_name_number_and_type(self):
        # Un-hiding is the only thing taken off.  A merge that also dropped the pin's
        # electrical type would be editing the part, not drawing it.
        merged = redraw.merge_units(definition())
        numbers = [node for sub in children(merged.node, 'symbol')
                   for node in children(sub, 'pin')]
        self.assertEqual(sorted(value(node, 'number') for node in numbers), ['1', '2'])
        self.assertEqual([node[1] for node in numbers][1], 'power_out')
        self.assertEqual(value(numbers[1], 'name'), 'VSS')

    def test_the_pins_keep_the_librarys_own_order(self):
        # Grouped by unit, not sorted by number: a part's supply pins should stay
        # together around the box rather than being scattered.
        merged = redraw.merge_units(definition())
        self.assertEqual([pin.number for pin in merged.pins], ['1', '2'])

    def test_the_body_is_the_only_sub_symbol_left(self):
        merged = redraw.merge_units(definition())
        subs = children(merged.node, 'symbol')
        self.assertEqual(len(subs), 1)
        self.assertEqual(subs[0][1], 'U_1_1')

    def test_a_symbol_with_no_pins_is_refused_rather_than_merged(self):
        # A redraw of nothing resolves, netlists and passes every check that does not
        # involve pins -- which is how the unit-style bug hid for as long as it did.
        with self.assertRaises(redraw.SymbolError) as caught:
            redraw.merge_units(definition(pins=()))
        self.assertIn('no pins to draw', str(caught.exception))

    def test_the_merge_is_deterministic(self):
        self.assertEqual(dumps(redraw.merge_units(definition()).node),
                         dumps(redraw.merge_units(definition()).node))


class ForComponentTest(unittest.TestCase):

    def test_a_part_that_did_not_ask_is_left_exactly_as_the_library_has_it(self):
        original = definition()
        self.assertIs(redraw.for_component({'ref': 'U1'}, original), original)
        self.assertIs(redraw.for_component({'ref': 'U1', 'merge_units': False}, original),
                      original)

    def test_a_part_that_asked_is_merged(self):
        merged = redraw.for_component({'ref': 'U1', 'merge_units': True}, definition())
        self.assertEqual(merged.units, (1,))

    def test_nothing_to_merge_is_nothing_rather_than_a_crash(self):
        self.assertIsNone(redraw.for_component({'ref': 'U1', 'merge_units': True}, None))


if __name__ == '__main__':
    unittest.main()

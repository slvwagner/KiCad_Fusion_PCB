"""Tests for the symbol index, against synthetic libraries in the real grammar.

The grammars here are written by us, from the shape KiCad 10 actually produces, so
this tier needs no KiCad and stays in milliseconds.  The load-bearing case is
``extends``: a derived symbol declares no pins at all, so a resolver that ignores
inheritance reports zero pins for 170 of the 223 installed libraries and does it
without complaint.
"""
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.libs.symbol_index import SymbolIndex, SymbolIndexError

HEAD = '''(kicad_symbol_lib
\t(version 20251024)
\t(generator "kicad_symbol_editor")
\t(generator_version "10.0")
'''

BASE = '''\t(symbol "Base"
\t\t(exclude_from_sim no)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(property "Reference" "U"
\t\t\t(at 0 0 0)
\t\t\t(effects (font (size 1.27 1.27)))
\t\t)
\t\t(property "Value" "Base"
\t\t\t(at 0 -3.81 0)
\t\t\t(effects (font (size 1.27 1.27)))
\t\t)
\t\t(property "Footprint" ""
\t\t\t(at 0 0 0)
\t\t\t(hide yes)
\t\t\t(effects (font (size 1.27 1.27)))
\t\t)
\t\t(symbol "Base_0_1"
\t\t\t(rectangle
\t\t\t\t(start -5.08 5.08)
\t\t\t\t(end 5.08 -5.08)
\t\t\t\t(stroke (width 0.254) (type default))
\t\t\t\t(fill (type background))
\t\t\t)
\t\t)
\t\t(symbol "Base_1_1"
\t\t\t(pin power_in line
\t\t\t\t(at -7.62 2.54 0)
\t\t\t\t(length 2.54)
\t\t\t\t(name "VIN"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t\t(number "1"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t)
\t\t\t(pin passive line
\t\t\t\t(at 0 -7.62 90)
\t\t\t\t(length 2.54)
\t\t\t\t(hide yes)
\t\t\t\t(name "EP"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t\t(number "EP"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t)
\t\t\t(pin input line
\t\t\t\t(at 7.62 0 180)
\t\t\t\t(length 2.54)
\t\t\t\t(name "~"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t\t(number "2"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t\t(alternate "ALT2" input line)
\t\t\t\t(alternate "SPARE" passive line)
\t\t\t)
\t\t)
\t)
'''

# A derived symbol: extends, properties, and nothing else.  This is the whole point.
DERIVED = '''\t(symbol "Derived"
\t\t(extends "Base")
\t\t(exclude_from_sim no)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(property "Reference" "U"
\t\t\t(at 0 0 0)
\t\t\t(effects (font (size 1.27 1.27)))
\t\t)
\t\t(property "Value" "Derived"
\t\t\t(at 0 -3.81 0)
\t\t\t(effects (font (size 1.27 1.27)))
\t\t)
\t\t(property "Datasheet" "https://example.invalid/derived.pdf"
\t\t\t(at 0 0 0)
\t\t\t(hide yes)
\t\t\t(effects (font (size 1.27 1.27)))
\t\t)
\t)
'''

MIDDLE = '''\t(symbol "Middle"
\t\t(extends "Base")
\t\t(property "Value" "Middle"
\t\t\t(at 0 -3.81 0)
\t\t\t(effects (font (size 1.27 1.27)))
\t\t)
\t)
'''

# A derived symbol of a derived symbol: the chain the flattening has to walk.
LEAF = '''\t(symbol "Leaf"
\t\t(extends "Middle")
\t\t(property "Value" "Leaf"
\t\t\t(at 0 -3.81 0)
\t\t\t(effects (font (size 1.27 1.27)))
\t\t)
\t)
'''

HIDDEN_POWER = '''\t(symbol "Reg"
\t\t(exclude_from_sim no)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(symbol "Reg_1_1"
\t\t\t(pin power_in line
\t\t\t\t(at 0 0 0)
\t\t\t\t(length 2.54)
\t\t\t\t(hide yes)
\t\t\t\t(name "VCC"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t\t(number "5"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t)
\t\t\t(pin power_in line
\t\t\t\t(at 0 -2.54 0)
\t\t\t\t(length 2.54)
\t\t\t\t(name "VSS"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t\t(number "6"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t)
\t\t)
\t)
'''

QUAD = '''\t(symbol "Quad"
\t\t(exclude_from_sim no)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(symbol "Quad_0_1"
\t\t\t(pin power_in line
\t\t\t\t(at 0 7.62 270)
\t\t\t\t(length 2.54)
\t\t\t\t(name "V+"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t\t(number "4"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t)
\t\t)
\t\t(symbol "Quad_1_1"
\t\t\t(pin input line
\t\t\t\t(at -7.62 0 0)
\t\t\t\t(length 2.54)
\t\t\t\t(name "+"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t\t(number "1"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t)
\t\t)
\t\t(symbol "Quad_2_1"
\t\t\t(pin input line
\t\t\t\t(at -7.62 0 0)
\t\t\t\t(length 2.54)
\t\t\t\t(name "-"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t\t(number "5"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t)
\t\t)
\t)
'''

POWER_SYMBOL = '''\t(symbol "GND"
\t\t(power global)
\t\t(pin_numbers
\t\t\t(hide yes)
\t\t)
\t\t(pin_names
\t\t\t(offset 0)
\t\t\t(hide yes)
\t\t)
\t\t(exclude_from_sim no)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(symbol "GND_1_1"
\t\t\t(pin power_in line
\t\t\t\t(at 0 0 270)
\t\t\t\t(length 0)
\t\t\t\t(name "GND"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t\t(number "1"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t)
\t\t)
\t)
'''

# The shape power:PWR_FLAG really has in the pinned libraries: the pin is in style 0
# (common to every drawing) and the artwork in style 1.  Keyed by unit alone, one
# overwrites the other and the symbol comes back with no pins at all.
STYLED = '''\t(symbol "Styled"
\t\t(power global)
\t\t(exclude_from_sim no)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(symbol "Styled_0_0"
\t\t\t(pin power_out line
\t\t\t\t(at 0 0 90)
\t\t\t\t(length 0)
\t\t\t\t(name ""
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t\t(number "1"
\t\t\t\t\t(effects (font (size 1.27 1.27)))
\t\t\t\t)
\t\t\t)
\t\t)
\t\t(symbol "Styled_0_1"
\t\t\t(polyline
\t\t\t\t(pts (xy 0 0) (xy 0 1.27))
\t\t\t\t(stroke (width 0) (type default))
\t\t\t\t(fill (type none))
\t\t\t)
\t\t)
\t)
'''

CYCLE_A = '''\t(symbol "CycA"\t\t(extends "CycB")
\t\t(property "Value" "CycA"
\t\t\t(at 0 0 0)
\t\t\t(effects (font (size 1.27 1.27)))
\t\t)
\t)
'''

CYCLE_B = '''\t(symbol "CycB"
\t\t(extends "CycA")
\t\t(property "Value" "CycB"
\t\t\t(at 0 0 0)
\t\t\t(effects (font (size 1.27 1.27)))
\t\t)
\t)
'''


class IndexCase(unittest.TestCase):
    """A temp directory holding synthetic libraries, written as needed."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def library(self, name, *bodies):
        path = self.root / f'{name}.kicad_sym'
        path.write_text(HEAD + ''.join(bodies) + ')\n', encoding='utf-8')
        return path

    def index(self, *libraries):
        return SymbolIndex(libraries=list(libraries))


class PlainSymbolTest(IndexCase):

    def test_a_symbol_reports_its_pins(self):
        index = self.index(self.library('Device', BASE))
        definition = index.get('Device:Base')
        self.assertEqual([pin.number for pin in definition.pins], ['1', '2', 'EP'])
        self.assertEqual(definition.units, (0, 1))
        self.assertFalse(definition.power)

    def test_pin_numbers_are_strings_and_stay_so(self):
        # 'EP' is a legal pin number.  Anything that int()s one breaks on this part
        # and works on the resistor, which is the worst way for a bug to behave.
        index = self.index(self.library('Device', BASE))
        pads = {pin.number for pin in index.pins('Device:Base')}
        self.assertIn('EP', pads)
        for number in pads:
            self.assertIsInstance(number, str)

    def test_pin_geometry_and_type_are_carried(self):
        index = self.index(self.library('Device', BASE))
        by_number = {pin.number: pin for pin in index.pins('Device:Base')}
        self.assertEqual(by_number['1'].at, (-7.62, 2.54, 0.0))
        self.assertEqual(by_number['1'].length, 2.54)
        self.assertEqual(by_number['1'].type, 'power_in')
        self.assertEqual(by_number['1'].name, 'VIN')

    def test_an_unnamed_pin_is_empty_not_a_tilde(self):
        index = self.index(self.library('Device', BASE))
        by_number = {pin.number: pin for pin in index.pins('Device:Base')}
        self.assertEqual(by_number['2'].name, '')

    def test_alternate_pin_names_are_kept(self):
        index = self.index(self.library('Device', BASE))
        by_number = {pin.number: pin for pin in index.pins('Device:Base')}
        self.assertEqual(by_number['2'].alternates, ('ALT2', 'SPARE'))
        self.assertEqual(by_number['1'].alternates, ())

    def test_pins_carry_the_unit_they_belong_to(self):
        index = self.index(self.library('Device', BASE))
        self.assertEqual([pin.unit for pin in index.pins('Device:Base', unit=1)], [1, 1, 1])

    def test_the_common_unit_is_reported_for_any_unit(self):
        index = self.index(self.library('Device', QUAD))
        numbers = [pin.number for pin in index.pins('Device:Quad', unit=2)]
        self.assertIn('4', numbers)   # from Quad_0_1
        self.assertIn('5', numbers)   # from Quad_2_1
        self.assertNotIn('1', numbers)

    def test_multi_unit_parts_are_not_merged(self):
        index = self.index(self.library('Device', QUAD))
        definition = index.get('Device:Quad')
        self.assertEqual(definition.units, (0, 1, 2))
        # The common unit sorts first: pins are ordered by (unit, number).
        self.assertEqual([pin.number for pin in index.pins('Device:Quad', unit=1)], ['4', '1'])


class ExtendsTest(IndexCase):
    """The case that makes this module necessary."""

    def test_a_derived_symbol_inherits_the_base_pins(self):
        index = self.index(self.library('Device', BASE, DERIVED))
        derived = index.get('Device:Derived')
        self.assertEqual([pin.number for pin in derived.pins], ['1', '2', 'EP'])
        self.assertEqual([pin.name for pin in index.pins('Device:Derived')],
                         ['VIN', '', 'EP'])

    def test_a_derived_symbol_own_properties_win(self):
        index = self.index(self.library('Device', BASE, DERIVED))
        derived = index.get('Device:Derived')
        self.assertEqual(derived.properties['Value'], 'Derived')
        self.assertEqual(derived.properties['Datasheet'], 'https://example.invalid/derived.pdf')
        self.assertEqual(derived.properties['Reference'], 'U')   # inherited

    def test_a_chain_of_two_extends_flattens(self):
        # Leaf -> Middle -> Base.  One level is the common case; two is where a
        # resolver that only looks one step up starts reporting the empty middle.
        index = self.index(self.library('Device', BASE, MIDDLE, LEAF, DERIVED))
        leaf = index.get('Device:Leaf')
        self.assertEqual([pin.number for pin in leaf.pins], ['1', '2', 'EP'])
        self.assertEqual(leaf.properties['Value'], 'Leaf')      # own
        self.assertEqual(leaf.properties['Reference'], 'U')      # from Base

    def test_an_extends_cycle_is_refused_by_name(self):
        index = self.index(self.library('Device', CYCLE_A, CYCLE_B))
        with self.assertRaises(SymbolIndexError) as caught:
            index.get('Device:CycA')
        self.assertIn('extends cycle', str(caught.exception))
        self.assertIn('CycA', str(caught.exception))

    def test_extends_a_missing_base_is_refused(self):
        index = self.index(self.library('Device', DERIVED))
        with self.assertRaises(SymbolIndexError) as caught:
            index.get('Device:Derived')
        self.assertIn('no symbol named', str(caught.exception))

    def test_the_flattened_units_are_renamed_onto_the_derived_symbol(self):
        # KiCad names a unit sub-symbol after the symbol that owns it.  A copy that
        # kept the base's name would be a symbol declaring pins that belong to
        # another part, which KiCad resolves by name -- so this is a correctness
        # detail, not cosmetics.
        index = self.index(self.library('Device', BASE, DERIVED))
        index.get('Device:Derived')
        flat = index._flattened['Device:Derived']
        names = sorted(str(sub[1]) for subs in flat['units'].values() for sub in subs)
        self.assertEqual(names, ['Derived_0_1', 'Derived_1_1'])

    def test_every_style_of_a_unit_is_kept(self):
        # The failure this guards against is silent and was real: a unit keyed by its
        # unit index alone keeps whichever style came last, so a pin declared in
        # `_0_0` disappears behind the drawing in `_0_1`.  power:PWR_FLAG is exactly
        # that shape, and it came back with zero pins from the live libraries.
        index = self.index(self.library('Device', STYLED))
        definition = index.get('Device:Styled')
        self.assertEqual([pin.number for pin in definition.pins], ['1'])
        self.assertEqual([pin.at for pin in definition.pins], [(0.0, 0.0, 90.0)])
        names = [str(sub[1]) for _, sub in definition.unit_nodes]
        self.assertIn('Styled_0_0', names)
        self.assertIn('Styled_0_1', names)


class SpecialSymbolTest(IndexCase):

    def test_hidden_power_pins_are_identified(self):
        index = self.index(self.library('Regulator_Linear', HIDDEN_POWER))
        hidden = index.hidden_power_pins('Regulator_Linear:Reg')
        self.assertEqual([pin.number for pin in hidden], ['5'])
        self.assertEqual(hidden[0].name, 'VCC')

    def test_a_hidden_pin_that_is_not_power_is_not_a_supply_hazard(self):
        index = self.index(self.library('Device', BASE))
        # 'EP' is hidden but passive: it is a real terminal, not a silent net merge.
        self.assertEqual(index.hidden_power_pins('Device:Base'), ())

    def test_power_symbols_are_flagged(self):
        index = self.index(self.library('power', POWER_SYMBOL))
        definition = index.get('power:GND')
        self.assertTrue(definition.power)
        self.assertEqual([pin.number for pin in definition.pins], ['1'])

    def test_hidden_pin_names_do_not_hide_the_pins(self):
        # In the modern grammar (hide yes) on pin_names/pin_numbers hides the
        # labelling, not the pins.  Reading it as 'hidden pins' would empty out
        # every power symbol in the library.
        index = self.index(self.library('power', POWER_SYMBOL))
        self.assertEqual(len(index.get('power:GND').pins), 1)


class LookupTest(IndexCase):

    def test_an_unknown_library_or_symbol_is_absent_not_an_error(self):
        index = self.index(self.library('Device', BASE))
        self.assertTrue(index.has('Device:Base'))
        self.assertFalse(index.has('Device:Nope'))
        self.assertFalse(index.has('Nowhere:Base'))
        self.assertIsNone(index.get('Nowhere:Base'))
        self.assertIsNone(index.get('nonsense'))

    def test_names_lists_only_top_level_symbols(self):
        index = self.index(self.library('Device', BASE, DERIVED, QUAD))
        self.assertEqual(index.names('Device'), ['Base', 'Derived', 'Quad'])

    def test_library_names_use_the_filename_stem(self):
        index = self.index(self.library('Regulator_Linear', BASE))
        self.assertEqual(list(index.library_names()), ['Regulator_Linear'])

    def test_a_broken_library_is_not_read_until_it_is_asked_for(self):
        good = self.library('Device', BASE)
        broken = self.root / 'Broken.kicad_sym'
        broken.write_text('(kicad_symbol_lib (symbol "X"', encoding='utf-8')
        index = self.index(good, broken)
        # Constructing the index and resolving from the good library must not be
        # able to fail because a different library is unreadable.
        self.assertEqual(len(index.get('Device:Base').pins), 3)
        with self.assertRaises(SymbolIndexError):
            index.get('Broken:X')

    def test_a_non_library_file_is_refused(self):
        odd = self.library('Device', BASE)
        odd.write_text('(kicad_pcb (version 20250114))', encoding='utf-8')
        index = self.index(odd)
        with self.assertRaises(SymbolIndexError) as caught:
            index.get('Device:Base')
        self.assertIn('not kicad_symbol_lib', str(caught.exception))


if __name__ == '__main__':
    unittest.main()

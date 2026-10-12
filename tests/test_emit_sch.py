"""emit/kicad_sch.py: the sheet text, checked without asking KiCad.

The dialect questions -- does KiCad accept this, does this pin land where we think --
belong to the gated integration test, which asks KiCad itself.  What is checked here
is everything that should be true before KiCad ever sees the file: that the
10-dialect tags are gone, that the entry is namespaced while its units are not, that
the same model gives the same bytes, and that a project file carries no ``erc`` block
that could quietly pre-answer the ERC clause.
"""

import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.emit import kicad_sch
from kicad_fusion.ir.sexpr import child, children, dumps, parse
from kicad_fusion.libs.symbol_index import PinDef, SymbolDef

LIBRARY_SYMBOL = '''(symbol "R"
\t(pin_numbers (hide yes))
\t(pin_names (offset 0))
\t(exclude_from_sim no)
\t(in_bom yes)
\t(on_board yes)
\t(in_pos_files yes)
\t(duplicate_pin_numbers_are_jumpers no)
\t(property "Reference" "R" (at 2.032 0 90) (show_name no) (do_not_autoplace no)
\t\t(effects (font (size 1.27 1.27))))
\t(property "Value" "R" (at 0 0 90) (show_name no) (do_not_autoplace no)
\t\t(effects (font (size 1.27 1.27))))
\t(symbol "R_0_0"
\t\t(pin passive line (at 0 3.81 270) (length 2.54)
\t\t\t(name "~" (effects (font (size 1.27 1.27))))
\t\t\t(number "1" (effects (font (size 1.27 1.27))))))
\t(symbol "R_0_1"
\t\t(rectangle (start -1.016 -2.54) (end 1.016 2.54)
\t\t\t(stroke (width 0) (type default)) (fill (type none))))
\t(embedded_fonts no))
'''


def definition(lib_id='Device:R', text=LIBRARY_SYMBOL):
    node = parse(text)
    return SymbolDef(
        library=lib_id.partition(':')[0], name=lib_id.partition(':')[2], lib_id=lib_id,
        units=(0,), power=False, properties={'Reference': 'R', 'Value': 'R'},
        node=node, property_nodes=tuple(children(node, 'property')),
        unit_nodes=tuple((0, sub) for sub in children(node, 'symbol')),
        pins=(PinDef(number='1', name='', type='passive', unit=0, hidden=False,
                     alternates=(), at=(0.0, 3.81, 270.0), length=2.54, style='line'),))


def model(**overrides):
    base = {
        'project': 'demo',
        'paper': 'A4',
        'title': 'demo',
        'lib_symbols': [definition()],
        'symbols': [{'ref': 'R1', 'lib_id': 'Device:R', 'at': [25.4, 25.4], 'angle': 0,
                     'mirror': None, 'unit': 1, 'value': '470R',
                     'footprint': 'Resistor_SMD:R_0805_2012Metric',
                     'datasheet': '', 'description': 'Resistor',
                     'pin_numbers': ['1']}],
        'wires': [{'key': 'A/R1/1', 'start': [25.4, 21.59], 'end': [25.4, 20.32]}],
        'labels': [{'key': 'A/0', 'net': 'A', 'at': (25.4, 20.32)}],
    }
    base.update(overrides)
    return base


class FormatTest(unittest.TestCase):

    def test_coordinates_lose_their_trailing_zeros(self):
        self.assertEqual(kicad_sch.mm(25.4), '25.4')
        self.assertEqual(kicad_sch.mm(0), '0')
        self.assertEqual(kicad_sch.mm(-0.0), '0')
        self.assertEqual(kicad_sch.mm(1.27 / 3), '0.423333')

    def test_a_negative_zero_is_not_written_with_a_minus(self):
        # KiCad reads "-0" fine, but it makes every diff of two runs look like a
        # change, which is exactly what the hash-binding story cannot afford.
        self.assertNotIn('-0', kicad_sch.mm(-0.0))


class SheetSymbolTest(unittest.TestCase):

    def test_the_entry_is_namespaced_and_its_units_are_not(self):
        # KiCad writes "Library:Name" for the entry and the bare "Name_<unit>_<style>"
        # for the units inside it.  Getting this backwards produces a symbol KiCad
        # cannot find.
        entry = kicad_sch.sheet_symbol(definition())
        self.assertEqual(str(entry[1]), 'Device:R')
        self.assertEqual([str(sub[1]) for sub in children(entry, 'symbol')],
                         ['R_0_0', 'R_0_1'])

    def test_the_ten_dialect_tags_are_dropped_at_every_depth(self):
        text = dumps(kicad_sch.sheet_symbol(definition()))
        for tag in ('in_pos_files', 'duplicate_pin_numbers_are_jumpers', 'show_name'):
            self.assertNotIn(tag, text)
        # And nothing else was taken with them: these are in real 20250114 sheets.
        for tag in ('pin_numbers', 'pin_names', 'exclude_from_sim', 'in_bom',
                    'on_board', 'property', 'symbol', 'pin', 'rectangle',
                    'embedded_fonts'):
            self.assertIn(f'({tag}', text)

    def test_extends_is_not_carried_into_the_embedded_copy(self):
        # The units below it are already the base's, renamed; keeping `extends` would
        # ask KiCad to go and look up a library the sheet does not have.
        derived = parse('(symbol "Derived"\n\t(extends "R")\n'
                        '\t(property "Value" "Derived" (at 0 0 0) (effects (font (size 1.27 1.27))))\n'
                        '\t(symbol "Derived_0_1"\n'
                        '\t\t(rectangle (start 0 0) (end 1 1) (stroke (width 0) (type default)) (fill (type none))))\n)')
        item = definition('Device:Derived', LIBRARY_SYMBOL)._replace(
            node=derived, property_nodes=tuple(children(derived, 'property')),
            unit_nodes=tuple((0, sub) for sub in children(derived, 'symbol')))
        entry = kicad_sch.sheet_symbol(item)
        self.assertIsNone(child(entry, 'extends'))
        self.assertEqual([str(sub[1]) for sub in children(entry, 'symbol')],
                         ['Derived_0_1'])
        self.assertEqual(child(entry, 'property')[2], 'Derived')


class RenderTest(unittest.TestCase):

    def test_the_same_model_gives_the_same_bytes(self):
        # Determinism is what makes the output hashable evidence rather than merely
        # similar to the last run.
        self.assertEqual(kicad_sch.render_sheet(model()),
                         kicad_sch.render_sheet(model()))

    def test_a_different_value_gives_different_bytes(self):
        other = model()
        other['symbols'][0]['value'] = '1k'
        self.assertNotEqual(kicad_sch.render_sheet(model()),
                            kicad_sch.render_sheet(other))

    def test_the_header_names_the_sheet_dialect_not_the_library_one(self):
        text = kicad_sch.render_sheet(model())
        self.assertIn(f'(version {kicad_sch.SHEET_VERSION})', text)
        self.assertIn('(generator_version "9.0")', text)
        self.assertIn('(embedded_fonts no)', text)

    def test_the_sheet_parses_back_and_carries_each_construct(self):
        root = parse(kicad_sch.render_sheet(model()))
        self.assertEqual(root.tag, 'kicad_sch')
        self.assertIsNotNone(child(root, 'lib_symbols'))
        wire = child(root, 'wire')
        self.assertEqual([c.tag for c in children(child(wire, 'pts'), 'xy')],
                         ['xy', 'xy'])
        # `solid`, which is what KiCad writes.  The vendored exporter wrote
        # `default`; both load, but only one matches KiCad's own output.
        self.assertEqual(child(child(wire, 'stroke'), 'type')[1], 'solid')
        self.assertEqual(child(root, 'label')[1], 'A')
        self.assertEqual(child(root, 'sheet_instances')[1][1], '/')

    def test_a_placed_part_carries_its_pins_and_its_project_path(self):
        root = parse(kicad_sch.render_sheet(model()))
        placed = child(root, 'symbol')
        self.assertEqual(child(placed, 'lib_id')[1], 'Device:R')
        self.assertEqual([str(p[1]) for p in children(placed, 'pin')], ['1'])
        instances = child(placed, 'instances')
        self.assertEqual(child(instances, 'project')[1], 'demo')
        path = child(child(instances, 'project'), 'path')
        self.assertEqual(path[1], '/' + str(child(root, 'uuid')[1]))
        self.assertEqual(child(path, 'reference')[1], 'R1')

    def test_uuids_are_content_addressed_so_two_parts_do_not_share_one(self):
        two = model()
        two['symbols'] = two['symbols'] + [dict(two['symbols'][0], ref='R2')]
        root = parse(kicad_sch.render_sheet(two))
        first, second = children(root, 'symbol')
        self.assertNotEqual(child(first, 'uuid')[1], child(second, 'uuid')[1])

    def test_pin_numbers_sort_numerically_but_tolerate_words(self):
        self.assertEqual(sorted(['10', '2', 'EP'], key=kicad_sch._pin_sort),
                         ['2', '10', 'EP'])

    def test_an_empty_design_still_renders_a_loadable_shaped_sheet(self):
        root = parse(kicad_sch.render_sheet(model(symbols=[], wires=[], labels=[],
                                                  lib_symbols=[])))
        self.assertEqual(root.tag, 'kicad_sch')
        self.assertEqual(len(children(root, 'symbol')), 0)


class WriteProjectTest(unittest.TestCase):

    def test_the_project_file_names_itself_and_carries_no_erc_policy(self):
        # No `erc` block on purpose: the ERC clause must be measured against KiCad's
        # own default severity set, not against one we picked to pass it.
        with tempfile.TemporaryDirectory() as folder:
            written = kicad_sch.write_project(model(), Path(folder) / 'out')
            self.assertEqual(written['schematic'].name, 'demo.kicad_sch')
            payload = json.loads(written['project'].read_text(encoding='utf-8'))
            self.assertEqual(payload['meta']['filename'], 'demo.kicad_pro')
            self.assertNotIn('erc', payload)
            self.assertNotIn('drc', payload)

    def test_writing_twice_leaves_the_same_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'out'
            kicad_sch.write_project(model(), out)
            first = (out / 'demo.kicad_sch').read_bytes()
            kicad_sch.write_project(model(), out)
            self.assertEqual(first, (out / 'demo.kicad_sch').read_bytes())

    def test_the_output_directory_is_created(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'a' / 'b'
            written = kicad_sch.write_project(model(), out)
            self.assertTrue(written['schematic'].is_file())

    def test_a_project_carries_every_library_its_symbols_name(self):
        # The sheet embeds its symbols, so nothing here needs the library to load.  But
        # a project that names a library it does not hold is a project nobody can edit,
        # and KiCad reports exactly that, so the file is copied in and registered.
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'mypart.kicad_sym'
            source.write_bytes(b'(kicad_symbol_lib (version 20251024))\n')
            out = Path(folder) / 'out'
            written = kicad_sch.write_project(
                model(libraries={'mypart': str(source)}), out)
            table = (out / 'sym-lib-table').read_text(encoding='utf-8')
            self.assertIn('(name "mypart")', table)
            self.assertIn('${KIPRJMOD}/mypart.kicad_sym', table)
            self.assertNotIn(str(source), table)
            self.assertEqual((out / 'mypart.kicad_sym').read_bytes(),
                             source.read_bytes())
            self.assertEqual(written['library:mypart'].name, 'mypart.kicad_sym')

    def test_a_project_naming_no_library_writes_no_table(self):
        # Every other board in this repository resolves against the installed ones.  An
        # empty table would be a claim that the project depends on nothing.
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'out'
            written = kicad_sch.write_project(model(), out)
            self.assertFalse((out / 'sym-lib-table').exists())
            self.assertNotIn('lib_table', written)


if __name__ == '__main__':
    unittest.main()

"""verify/legibility.py: the estimate that says what it is.

The module exists because readability is the one property of a drawing that parity and
ERC are both blind to, so these tests are about the two things that could make it
useless: measuring the wrong place, and counting the wrong thing.  The widths are an
estimate from a cited constant and are not tested against anything -- what is tested is
that the constant is the one documented, and that the geometry around it is read rather
than guessed.
"""

import unittest

from kicad_fusion.emit import kicad_sch
from kicad_fusion.verify import legibility

SIZE = kicad_sch.FONT_SIZE


def sheet(labels=(), symbols=(), library=()):
    """A minimal model, rendered.  Only what a reader would see."""
    model = {
        'project': 'demo', 'paper': 'A4', 'title': 'demo',
        'lib_symbols': list(library), 'symbols': list(symbols),
        'wires': [], 'junctions': [], 'labels': list(labels),
    }
    return kicad_sch.render_sheet(model)


def label(net, x, y, angle=0):
    return {'key': f'{net}/{angle}', 'net': net, 'at': (x, y), 'angle': angle}


def symbol(ref, value, x, y):
    return {'ref': ref, 'lib_id': 'Device:R', 'at': [x, y], 'angle': 0, 'mirror': None,
            'unit': 1, 'value': value, 'footprint': None, 'datasheet': None,
            'description': None, 'pin_numbers': ['1']}


class ExtentTest(unittest.TestCase):

    def test_the_width_is_the_documented_estimate(self):
        # A fixed advance per character, taken from the sibling projects' preview tools
        # and stated in the module docstring.  If this constant is ever changed, it has
        # to be changed in both places.
        self.assertEqual(legibility.ADVANCE, 0.72)
        self.assertAlmostEqual(legibility.extent('AB'), 2 * SIZE * 0.72)

    def test_an_empty_string_has_no_width(self):
        self.assertEqual(legibility.extent(''), 0.0)


class WhereTheTextIsTest(unittest.TestCase):

    def test_a_label_grows_right_and_up_from_its_point(self):
        # `justify left bottom`: the anchor is the start of the text and below it, so on
        # a sheet, where y grows downward, the text occupies the smaller y.
        found = legibility.text_boxes(sheet([label('AB', 50.0, 50.0)]))
        self.assertEqual(len(found), 1)
        kind, text, (x0, y0, x1, y1) = found[0]
        self.assertEqual((kind, text), ('label', 'AB'))
        self.assertEqual((x0, y1), (50.0, 50.0))
        self.assertAlmostEqual(x1 - x0, legibility.extent('AB'))
        self.assertAlmostEqual(y1 - y0, SIZE)

    def test_a_rotated_label_stands_up_instead_of_lying_across(self):
        # The whole point of rotating a row's names: the long side goes vertical, so the
        # short side is what faces the next land along the row.
        kind, _, box = legibility.text_boxes(sheet([label('AB', 50.0, 50.0, 90)]))[0]
        self.assertAlmostEqual(box[2] - box[0], SIZE)
        self.assertAlmostEqual(box[3] - box[1], legibility.extent('AB'))

    def test_a_symbol_field_is_centred_on_its_point(self):
        # The emitter writes no `justify` for these, and KiCad's default is centred on
        # both axes -- so the box straddles the anchor rather than starting at it.
        found = legibility.text_boxes(sheet(symbols=[symbol('R1', '470R', 50.0, 50.0)]))
        reference = next(box for box in found if box[0] == 'reference')
        width = legibility.extent('R1')
        self.assertAlmostEqual(reference[2][0], 50.0 - width / 2)
        self.assertAlmostEqual(reference[2][2], 50.0 + width / 2)

    def test_a_hidden_field_is_not_text_on_the_page(self):
        # Footprint and Datasheet are drawn hidden.  Counting them would report
        # collisions no reader could ever see.
        found = legibility.text_boxes(sheet(symbols=[symbol('R1', '470R', 50.0, 50.0)]))
        self.assertEqual(sorted({kind for kind, _, _ in found}), ['reference', 'value'])

    def test_a_definition_is_not_text_on_the_page(self):
        # The same properties appear inside lib_symbols.  A definition is not drawn.
        with_library = legibility.text_boxes(sheet(library=[_definition()]))
        self.assertEqual(with_library, [])


class CrowdingTest(unittest.TestCase):

    def test_one_string_on_its_own_is_not_crowded(self):
        report = legibility.measure(sheet([label('AB', 50.0, 50.0)]))
        self.assertEqual((report['drawn'], report['overlapping']), (1, 0))

    def test_a_pile_is_counted_in_strings_not_in_pairs(self):
        # Three strings on one point are three strings a reader cannot read, and three
        # collisions.  Reporting the pairs would triple the apparent damage.
        report = legibility.measure(sheet([label('AB', 50.0, 50.0),
                                           label('CD', 50.0, 50.0),
                                           label('EF', 50.0, 50.0)]))
        self.assertEqual(report['drawn'], 3)
        self.assertEqual(report['overlapping'], 3)
        self.assertEqual(report['collisions'], 3)
        self.assertEqual(report['worst'], 2)

    def test_strings_that_only_touch_at_the_edge_are_not_overlapping(self):
        # 1.27 mm apart with 1.27 mm of text height: flush, and readable.
        report = legibility.measure(sheet([label('AB', 50.0, 50.0),
                                           label('CD', 50.0, 48.73)]))
        self.assertEqual(report['overlapping'], 0)

    def test_rotating_the_row_clears_it(self):
        # The fanout's actual defect, in miniature: two lands 2.54 mm apart along a line,
        # with names far wider than that gap.  Written horizontally every name lies
        # across its neighbour; written upright none of them do.
        points = [label(name, 50.0 + index * 2.54, 50.0)
                  for index, name in enumerate(('GPIO_AD_B0_05', 'GPIO_AD_B0_07'))]
        self.assertEqual(legibility.measure(sheet(points))['overlapping'], 2)
        upright = [dict(point, angle=90) for point in points]
        self.assertEqual(legibility.measure(sheet(upright))['overlapping'], 0)

    def test_the_kinds_can_be_narrowed_to_ask_what_a_part_should_carry(self):
        # Used to price the question "what does a land need to print?" rather than to
        # answer it: the same sheet measured with fewer kinds.
        text = sheet([label('AB', 50.0, 50.0)], symbols=[symbol('R1', '470R', 50.0, 50.0)])
        self.assertGreater(legibility.measure(text)['drawn'],
                           legibility.measure(text, ('label',))['drawn'])
        self.assertEqual(legibility.measure(text, ('label',))['drawn'], 1)

    def test_the_report_says_it_is_an_estimate(self):
        report = legibility.measure(sheet([label('AB', 50.0, 50.0)]))
        self.assertEqual(report['advance'], legibility.ADVANCE)
        self.assertIn('estimated', legibility.summarize(report))

    def test_an_empty_sheet_says_so_rather_than_dividing_by_nothing(self):
        report = legibility.measure(sheet())
        self.assertEqual((report['drawn'], report['overlapping'], report['worst']),
                         (0, 0, 0))
        self.assertIn('nothing drawn', legibility.summarize(report))


def _definition():
    from kicad_fusion.ir.sexpr import children, parse
    from kicad_fusion.libs.symbol_index import PinDef, SymbolDef
    node = parse('(symbol "R" (property "Reference" "R" (at 0 0 0) '
                 '(effects (font (size 1.27 1.27)))) (embedded_fonts no))')
    return SymbolDef(library='Device', name='R', lib_id='Device:R', units=(1,),
                     power=False, properties={'Reference': 'R', 'Value': 'R'},
                     node=node, property_nodes=tuple(children(node, 'property')),
                     unit_nodes=(), pins=())


if __name__ == '__main__':
    unittest.main()

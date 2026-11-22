"""A sheet whose export draws no wire although wires exist is a finding.

No KiCad: the sheet and the export are invented text in the shape the engine
writes.  The engine's own behaviour is measured in
``tests/test_schematic_defaults_engine.py``.
"""

import unittest

from kicad_fusion.review import schematic

SHEET = '''(kicad_sch (version 20250114) (generator "test") (uuid "1") (paper "A4")
  (wire (pts (xy 10 10) (xy 30 10)) (stroke (width 0) (type default)) (uuid "a"))
  (wire (pts (xy 30 10) (xy 30 25.4)) (stroke (width 0) (type default)) (uuid "b"))
  (wire (pts (xy 30 10) (xy 50.8 10)) (stroke (width 0) (type default)) (uuid "c"))
  (wire (pts (xy 5 5) (xy 5 5)) (stroke (width 0) (type default)) (uuid "zero"))
  (junction (at 30 10) (diameter 0) (color 0 0 0 0) (uuid "j"))
)'''

WIRES = '''<path d="M10.0000 10.0000
L30.0000 10.0000
" />
<path d="M30.0000 25.4000
L30.0000 10.0000
" />
<path d="M30.0000 10.0000
L50.8000 10.0000
" />'''


def export(wire_style, junction, wires=WIRES):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 297 210">'
            '<g style="fill:#000000; stroke:#000000; stroke-opacity:1; stroke-linecap:round;">'
            '<g style="%s">%s</g>'
            '<g style="fill:#009600; fill-opacity:1.0000; stroke:none;">%s</g>'
            '</g></svg>' % (wire_style, wires, junction))


DRAWN = 'fill:none; stroke:#009600; stroke-width:0.1524; stroke-opacity:1;'
JUNCTION = '<circle cx="30.0000" cy="10.0000" r="0.4572" />'
DEGENERATE = '<circle cx="30.0000" cy="10.0000" r="0.0001" />'


class WireDrawingTests(unittest.TestCase):

    def test_wires_with_a_stroke_and_a_real_junction_pass(self):
        result = schematic.wire_drawing(SHEET, export(DRAWN, JUNCTION))
        self.assertEqual(result, {'wires': 3, 'wires_drawn': 3, 'wires_without_stroke': 0,
                                  'wires_not_in_export': 0, 'junctions': 1, 'junctions_drawn': 1,
                                  'junctions_degenerate': 0, 'junctions_not_in_export': 0,
                                  'status': 'passed'})

    def test_wires_in_a_group_without_stroke_are_a_finding(self):
        result = schematic.wire_drawing(SHEET, export('fill:none; stroke:none;', DEGENERATE))
        self.assertEqual((result['status'], result['wires_without_stroke'],
                          result['junctions_degenerate'], result['wires_drawn']), ('failed', 3, 1, 0))

    def test_a_degenerate_junction_alone_is_a_finding(self):
        result = schematic.wire_drawing(SHEET, export(DRAWN, DEGENERATE))
        self.assertEqual((result['status'], result['wires_drawn'], result['junctions_degenerate']),
                         ('failed', 3, 1))

    def test_a_zero_width_or_transparent_stroke_is_no_stroke(self):
        for style in ('fill:none; stroke:#009600; stroke-width:0;',
                      'fill:none; stroke:#009600; stroke-width:0.15; stroke-opacity:0;'):
            self.assertEqual(schematic.wire_drawing(SHEET, export(style, JUNCTION))['status'], 'failed')

    def test_it_compares_end_points_not_counts(self):
        # three strokes of the right style, none of them where a wire is
        elsewhere = WIRES.replace('10.0000', '11.0000')
        result = schematic.wire_drawing(SHEET, export(DRAWN, JUNCTION, elsewhere))
        self.assertEqual((result['status'], result['wires_not_in_export'], result['wires_drawn']),
                         ('not_verified', 3, 0))

    def test_a_wire_missing_from_the_export_is_not_verified_never_passed(self):
        two = WIRES.split('<path d="M30.0000 10.0000')[0]
        result = schematic.wire_drawing(SHEET, export(DRAWN, JUNCTION, two))
        self.assertEqual((result['status'], result['wires_drawn'], result['wires_not_in_export']),
                         ('not_verified', 2, 1))

    def test_a_sheet_without_wires_passes_with_nothing_to_show(self):
        result = schematic.wire_drawing('(kicad_sch (version 20250114))', export(DRAWN, ''))
        self.assertEqual((result['status'], result['wires'], result['junctions']), ('passed', 0, 0))


class SummaryTests(unittest.TestCase):

    def sheet(self, style, junction, name):
        return dict(schematic.wire_drawing(SHEET, export(style, junction)), sheet=name)

    def test_one_failed_sheet_fails_the_check_and_says_how_many(self):
        summary = schematic.wire_drawing_summary([
            self.sheet(DRAWN, JUNCTION, 'ok'), self.sheet('fill:none; stroke:none;', DEGENERATE, 'bad')])
        self.assertEqual((summary['status'], summary['wires'], summary['wires_without_stroke']),
                         ('failed', 6, 3))
        self.assertIn('3 of 6 wires are drawn with no visible stroke', summary['finding'])
        self.assertIn('1 of 2 junctions', summary['finding'])
        self.assertIn('schematic_defaults', summary['finding'])

    def test_all_drawn_passes(self):
        summary = schematic.wire_drawing_summary([self.sheet(DRAWN, JUNCTION, 'ok')])
        self.assertEqual((summary['status'], summary['finding']),
                         ('passed', 'Every wire (3) is drawn with a visible stroke and every '
                                    'junction (1) with a real radius'))

    def test_no_sheet_at_all_is_not_verified(self):
        self.assertEqual(schematic.wire_drawing_summary([])['status'], 'not_verified')


if __name__ == '__main__':
    unittest.main()

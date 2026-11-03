"""Open connections become drawable findings: pads, components and an air-wire."""

import tempfile
import unittest
from pathlib import Path

from kicad_fusion.review.playground import open_connection_findings
from kicad_fusion.review.tasks import TaskStore

BOARD = '''(kicad_pcb (version 20240108) (generator "test")
  (gr_rect (start 10 -40) (end 60 -10) (layer "Edge.Cuts") (stroke (width 0.1) (type solid)))
  (footprint "Lib:Two" (layer "F.Cu") (at 20 -20)
    (property "Reference" "J1" (at 0 0 0) (layer "F.SilkS"))
    (pad "1" thru_hole circle (at 0 0) (size 1.6 1.6) (drill 0.8) (layers "*.Cu" "*.Mask") (net "SIG"))
    (pad "2" thru_hole circle (at 2.54 0) (size 1.6 1.6) (drill 0.8) (layers "*.Cu" "*.Mask") (net "GND")))
  (footprint "Lib:One" (layer "B.Cu") (at 50 -30 90)
    (property "Reference" "U1" (at 0 0 0) (layer "B.SilkS"))
    (pad "3" smd rect (at 1 0) (size 1.2 0.6) (layers "B.Cu" "B.Mask") (net "SIG")))
)
'''

DRC = {'kicad_version': '10.0.6', 'unconnected_items': [
    {'items': [{'description': 'PTH pad 1 [SIG] of J1', 'pos': {'x': 20, 'y': -20}},
               {'description': 'Pad 3 [SIG] of U1 on B.Cu', 'pos': {'x': 50, 'y': -31}}]},
    {'items': [{'description': 'Zone [GND] on B.Cu, priority 0', 'pos': {'x': -1, 'y': 1}},
               {'description': 'Zone [GND] on B.Cu, priority 0', 'pos': {'x': -1, 'y': 1}}]},
]}


class OpenConnectionFindingsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.board = Path(tmp.name) / 'b.kicad_pcb'
        self.board.write_text(BOARD, encoding='utf-8')
        self.report = open_connection_findings(DRC, 'a' * 64, 'scope', board=self.board)

    def test_pad_to_pad_open_is_drawn_in_the_view_frame(self):
        f = self.report['findings'][0]
        self.assertEqual(f['kind'], 'native_open')
        self.assertEqual(f['references'], ['J1', 'U1'])
        # View frame: board mm minus the blob origin (the outline's min corner, 10/-40).
        (x1, y1), (x2, y2) = f['connection']['endpoints']
        self.assertAlmostEqual(x1, 10.0)
        self.assertAlmostEqual(y1, 20.0)
        # U1 pad 3 sits at local (1, 0) under a 90-degree footprint: KiCad's law puts it at (50, -31).
        self.assertAlmostEqual(x2, 40.0)
        self.assertAlmostEqual(y2, 9.0)
        self.assertAlmostEqual(f['connection']['air_wire_mm'], ((30 ** 2) + (11 ** 2)) ** .5, places=3)
        self.assertEqual(sorted(f['connection']['layers']), ['B.Cu', 'F.Cu'])
        self.assertEqual([(l['reference'], l['pad']) for l in f['lands']], [('J1', '1'), ('U1', '3')])
        self.assertEqual([b['reference'] for b in f['bodies']], ['J1', 'U1'])
        self.assertIn('<line', f['route_svg'])

    def test_a_zone_island_is_listed_without_invented_geometry(self):
        f = self.report['findings'][1]
        self.assertNotIn('location', f)
        self.assertNotIn('route_svg', f)
        self.assertIn('zone island', f['description'])

    def test_the_envelope_passes_task_validation(self):
        self.assertEqual(TaskStore.validate(self.report), self.report['review_id'])


if __name__ == '__main__':
    unittest.main()

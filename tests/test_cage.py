"""A caged terminal is diagnosed by name, with a measured corridor test (ledger RO-5)."""

import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.autoroute import cage


def _ring(net_code, layer, x0, y0, x1, y1):
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    return ''.join('  (segment (start %s %s) (end %s %s) (width 0.25) (layer "%s") (net %d))\n'
                   % (a[0], a[1], b[0], b[1], layer, net_code) for a, b in zip(pts, pts[1:]))


def _board(ring):
    rings = (_ring(2, 'F.Cu', 6, 6, 14, 14) + _ring(2, 'B.Cu', 6, 6, 14, 14)) if ring else ''
    return ('(kicad_pcb (version 20240108) (generator "t")\n'
            '  (layers (0 "F.Cu" signal) (2 "B.Cu" signal))\n'
            '  (net 0 "") (net 1 "SIG") (net 2 "WALL")\n'
            '  (gr_line (start 0 0) (end 40 0) (layer "Edge.Cuts"))\n'
            '  (gr_line (start 40 0) (end 40 20) (layer "Edge.Cuts"))\n'
            '  (gr_line (start 40 20) (end 0 20) (layer "Edge.Cuts"))\n'
            '  (gr_line (start 0 20) (end 0 0) (layer "Edge.Cuts"))\n'
            '  (footprint "R" (at 10 10) (property "Reference" "U1")\n'
            '    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "SIG")))\n'
            '  (footprint "R" (at 30 10) (property "Reference" "J1")\n'
            '    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "SIG")))\n'
            + rings + ')\n')


PRO = {'board': {'design_settings': {'rules': {'min_clearance': 0.2,
                                               'min_copper_edge_clearance': 0.3,
                                               'min_hole_clearance': 0.25,
                                               'min_hole_to_hole': 0.25}}},
       'net_settings': {'classes': [{'name': 'Default', 'track_width': 0.25, 'clearance': 0.2,
                                     'via_diameter': 0.6, 'via_drill': 0.3}]}}


class CageTests(unittest.TestCase):
    def board(self, ring):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / 'b.kicad_pcb'
        path.write_text(_board(ring), encoding='utf-8')
        path.with_suffix('.kicad_pro').write_text(json.dumps(PRO), encoding='utf-8')
        return path

    def test_a_free_terminal_is_not_caged(self):
        report = cage.diagnose(self.board(ring=False), 'U1.1', step=0.25)
        self.assertEqual(report['verdict'], 'not_caged')

    def test_a_flood_cut_short_is_not_verified_never_caged(self):
        report = cage.diagnose(self.board(ring=False), 'U1.1', step=0.25, max_cells=10)
        self.assertEqual(report['verdict'], 'not_verified')

    def test_the_enclosing_net_is_named_and_moving_it_is_measured(self):
        report = cage.diagnose(self.board(ring=True), 'U1.1', step=0.25)
        self.assertEqual(report['movable'][0]['net'], 'WALL')
        self.assertEqual(report['movable'][0]['layers'], ['bottom', 'top'])
        self.assertEqual(report['moving_opens_corridor'], ['WALL'])
        self.assertEqual(report['verdict'], 'caged_movable')


if __name__ == '__main__':
    unittest.main()

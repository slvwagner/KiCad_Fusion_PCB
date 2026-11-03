"""The router's ground ring is derived from the pours, never a fixed margin."""

import tempfile
import unittest
from pathlib import Path

from kicad_fusion.autoroute import campaign

BOARD = '''(kicad_pcb (version 20240108)
\t(zone
\t\t(net "GND")
\t\t(layer "F.Cu")
\t\t(connect_pads (clearance 0))
\t\t(min_thickness 0.1524)
\t\t(fill yes (thermal_gap 0.5) (thermal_bridge_width 0.1524))
\t)
\t(zone
\t\t(net "GND")
\t\t(layer "B.Cu")
\t\t(min_thickness 0.25)
\t\t(fill yes (thermal_gap 0.6) (thermal_bridge_width 0.25))
\t)
\t(zone
\t\t(net "+5V")
\t\t(layer "B.Cu")
\t\t(min_thickness 1.0)
\t\t(fill yes (thermal_gap 2.0) (thermal_bridge_width 1.0))
\t)
)
'''


class SpokeCorridorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.board = Path(tmp.name) / 'b.kicad_pcb'
        self.board.write_text(BOARD, encoding='utf-8')

    def test_the_widest_ground_pour_sets_the_ring(self):
        corridor = campaign.spoke_corridor(self.board, ['GND'], 0.1524)
        # max(0.5 + 0.1524, 0.6 + 0.25) + clearance; the +5V pour is not ground.
        self.assertAlmostEqual(corridor['margin_mm'], 0.6 + 0.25 + 0.1524, places=4)
        self.assertEqual(corridor['pours'], 2)

    def test_no_ground_pour_means_no_ring(self):
        self.assertEqual(campaign.spoke_corridor(self.board, ['AGND'], 0.1524)['margin_mm'], 0.0)


if __name__ == '__main__':
    unittest.main()

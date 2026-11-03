"""Freerouting layer directions land where its parser reads them, named top/bottom."""

import tempfile
import unittest
from pathlib import Path

from kicad_fusion.autoroute import campaign

DSN = '''(pcb x
  (structure
    (layer F.Cu
      (type signal)
    )
    (layer B.Cu
      (type signal)
    )
    (boundary
      (path pcb 0  0 0  10 0)
    )
    (plane GND (polygon F.Cu 0  0 0  10 0  10 10))
    (keepout "" (polygon signal 0  1 1  2 2))
  )
  (network)
)
'''


class AutorouteSettingsTests(unittest.TestCase):
    def test_block_sits_after_the_layers_and_before_any_plane(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'r.dsn'
            path.write_text(DSN, encoding='utf-8')
            campaign.add_autoroute_settings(path, {'layers': {'bottom': 'horizontal', 'top': 'vertical'},
                                                   'via_costs': 50})
            text = path.read_text(encoding='utf-8')
        block = text.index('(autoroute_settings')
        self.assertLess(text.index('(layer B.Cu'), block)
        self.assertLess(block, text.index('(boundary'))
        self.assertLess(block, text.index('(plane GND'))
        self.assertIn('(autoroute on)', text)        # without it nothing is routed
        self.assertIn('(layer_rule B.Cu (active on) (preferred_direction horizontal)', text)
        self.assertIn('(layer_rule F.Cu (active on) (preferred_direction vertical)', text)
        self.assertEqual(text.count('('), text.count(')'))

    def test_an_unknown_direction_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'r.dsn'
            path.write_text(DSN, encoding='utf-8')
            with self.assertRaises(Exception):
                campaign.add_autoroute_settings(path, {'layers': {'top': 'diagonal'}})


if __name__ == '__main__':
    unittest.main()

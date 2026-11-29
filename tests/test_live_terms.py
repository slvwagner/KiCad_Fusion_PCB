"""The candidate list for the local name scan leaves generic words out. Synthetic data only."""
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.review import live_terms


class Candidates(unittest.TestCase):
    def test_generic_values_references_and_supplies_are_left_out(self):
        for generic in ('10k', '0R', '100nF', 'J1', 'UNK9', 'U$4', '+5V', 'GND', 'AGND', 'VCC',
                        'unconnected-(J1-Pad2)', 'NC', 'abc'):
            self.assertIsNone(live_terms.keep(generic), generic)
        self.assertEqual(live_terms.keep('/Sheet 1/EXAMPLE_SENSOR_SIG+'), 'EXAMPLE_SENSOR_SIG+')
        self.assertEqual(live_terms.keep('XY-1234-A'), 'XY-1234-A')

    def test_every_net_name_is_kept_but_placeholders_and_power_names(self):
        for net in ('S+', '/Sheet 1/EX', 'EXAMPLE_DRIVE_OUT', '+48V_SW'):
            self.assertEqual(live_terms.keep_net(net), net.rsplit('/', 1)[-1], net)
        for generic in ('GND', '+5V', '+3V3', 'VCC', 'unconnected-(J1-Pad2)', 'NC'):
            self.assertIsNone(live_terms.keep_net(generic), generic)

    def test_a_playground_gives_its_id_names_parts_and_nets_and_no_output_is_replaced(self):
        root = Path(tempfile.mkdtemp()) / 'example-playground'
        (root / 'project').mkdir(parents=True)
        (root / 'project' / 'example_board.kicad_pro').write_text('{}', encoding='utf-8')
        (root / 'project' / 'example_board.kicad_pcb').write_text(
            '(kicad_pcb (footprint "x:y" (property "Reference" "J1") (property "Value" "XY-1234-A")'
            ' (pad "1" smd rect (net 1 "EXAMPLE_DRIVE_OUT")) (pad "2" smd rect (net 2 "GND"))))', encoding='utf-8')
        (root / 'review-source.json').write_text(json.dumps({'review_id': 'example-review', 'title': 'Board review'}),
                                                 encoding='utf-8')
        terms = live_terms.from_playground(root)
        self.assertEqual(terms, ['example-review', 'example-playground', 'example_board', 'XY-1234-A', 'EXAMPLE_DRIVE_OUT'])
        out = root.parent / 'terms.txt'
        self.assertEqual(live_terms.write([root], out), 5)
        with self.assertRaises(ValueError):
            live_terms.write([root], out)


if __name__ == '__main__':
    unittest.main()

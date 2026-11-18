"""A centred tail inside a via is judged, not a crash (5-field wire records)."""

import unittest

from kicad_fusion.verify import connection_findings as cf


class ViaTailTests(unittest.TestCase):
    def test_a_tail_inside_the_via_defers_to_the_exit_wire(self):
        tail = {'width': 0.2}
        exit_ = {'width': 0.2}
        records = [(0, tail, [(0.0, 0.0), (0.1, 0.0)], None, None),     # wholly inside r=0.4
                   (1, exit_, [(0.0, 0.0), (5.0, 0.0)], None, None)]    # leaves the via
        self.assertEqual(cf.redundant_via_tail(0, records, (0.0, 0.0), 0.4), 1)
        self.assertIsNone(cf.redundant_via_tail(1, records, (0.0, 0.0), 0.4))


if __name__ == '__main__':
    unittest.main()

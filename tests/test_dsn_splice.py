"""Rule-data rows splice into a DSN whatever kind of keepout the export carries."""

import unittest

from kicad_fusion.autoroute import dsn_keepouts


class SplicePointTests(unittest.TestCase):
    def test_an_all_layer_keepout_comes_first(self):
        text = '(structure (keepout "" (polygon F.Cu 0 1 2 3 4)) (keepout "" (polygon signal 0  1 2 3 4)) (via "V"))'
        self.assertEqual(text[dsn_keepouts.splice_point(text).start():][:30],
                         '(keepout "" (polygon signal 0 ')

    def test_a_board_with_only_per_layer_keepouts_still_has_a_place(self):
        text = '(structure (plane GND (polygon F.Cu 0 1 2)) (keepout "" (polygon F.Cu 0 1 2 3 4)) (via "V"))'
        self.assertTrue(text[dsn_keepouts.splice_point(text).start():].startswith('(keepout "" (polygon F.Cu'))

    def test_no_keepout_at_all_splices_before_the_via_line(self):
        text = '(structure (layer F.Cu) (via "Via[0-1]_400:200_um") (rule (width 152)))'
        self.assertTrue(text[dsn_keepouts.splice_point(text).start():].startswith('(via "'))


if __name__ == '__main__':
    unittest.main()

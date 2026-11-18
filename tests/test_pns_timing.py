"""The router-call timing split: measured parts only, never invented ones."""
import unittest

from kicad_fusion.autoroute import pns


class CallSplit(unittest.TestCase):
    def test_split_from_shell_marks_and_adapter_report(self):
        split = pns._call_split(2.0, 'noise\nKFR_TIMING 1000000000 2500000000\n',
                                {'routing_ms': 8.0})
        self.assertAlmostEqual(split['inside'], 1.5)
        self.assertAlmostEqual(split['wsl_start'], 0.5)
        self.assertAlmostEqual(split['routing'], 0.008)
        self.assertEqual(split['call'], 2.0)

    def test_missing_parts_stay_unknown(self):
        split = pns._call_split(1.0, '', {'error': 'refused'})
        self.assertIsNone(split['inside'])
        self.assertIsNone(split['wsl_start'])
        self.assertIsNone(split['routing'])
        self.assertEqual(split['call'], 1.0)


if __name__ == '__main__':
    unittest.main()

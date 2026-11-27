"""The DSN rule-data repair: measured failure modes as tests."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from kicad_fusion.autoroute import AutorouteError, dsn_keepouts  # noqa: E402


KEEPOUT = ('(keepout "" (polygon signal 0  '
           '0.0 0.0 100.0 0.0 100.0 100.0 0.0 100.0))')

DSN = ('(pcb "x.dsn"\n  (resolution um 10)\n  (unit um)\n  (structure\n'
       '    (layer F.Cu\n      (type signal)\n'
       '      (property\n        (index 0)\n      )\n    )\n'
       '    (boundary\n      (path pcb 0  10000 0  10000 10000 '
       '0 10000 0 0)\n    )\n    ' + KEEPOUT + '\n'
       '    (placement\n      (component "C"\n        (place R1 500 500 '
       'front 0)\n      )\n    )\n  )\n)')

NETCLASS = ('(network\n    (class kicad_default NET1 "NET-2"\n'
            '      (circuit\n        (use_via "Via[0-1]_600:300")\n'
            '      )\n      (rule\n        (width 152.4)\n'
            '        (clearance 152.4)\n      )\n    )\n  )\n    ')


class InflateEdgeKeepouts(unittest.TestCase):
    @staticmethod
    def ring(text):
        import re
        rows = re.findall(r'\(keepout "" \(polygon signal 0\s+([-0-9. ]+)\)\)', text)
        values = [float(v) for v in rows[0].split()]
        return list(zip(values[0::2], values[1::2]))

    def test_grows_by_a_true_offset_centred_and_interleaved(self):
        """The bare-factor bug (measured): scaling without the centroid
        anchor threw the keepout to an impossible position; a grouped
        xs-then-ys rewrite scrambled the ring into a bowtie.  The kept
        shape stays a square, centred and interleaved -- and every edge moves
        out by the full distance (a scale about the centroid moved them 35.4)."""
        text, n = dsn_keepouts.inflate_edge_keepouts(DSN, 50.0)
        self.assertEqual(n, 1)
        self.assertNotIn(KEEPOUT, text)
        self.assertEqual(sorted(self.ring(text)), [(-50, -50), (-50, 150), (150, -50), (150, 150)])

    def test_a_narrow_slot_gets_the_full_clearance_on_its_narrow_side(self):
        slot = '(keepout "" (polygon signal 0  0 0 10000 0 10000 1000 0 1000))'
        text, n = dsn_keepouts.inflate_edge_keepouts(slot, 860.0)
        xs = [x for x, _ in self.ring(text)]; ys = [y for _, y in self.ring(text)]
        self.assertEqual((min(xs), max(xs), min(ys), max(ys)), (-860, 10860, -860, 1860))

    def test_tiny_polygons_left_alone(self):
        row = ('(keepout "" (polygon signal 0  '
               '0.0 0.0 0.5 0.0 0.5 0.5 0.0 0.5))')
        text, n = dsn_keepouts.inflate_edge_keepouts(DSN + row, 50.0)
        self.assertEqual(n, 1)                    # only the big one scaled
        self.assertIn(row, text)


class OutlineBand(unittest.TestCase):
    def test_band_is_four_quads_around_the_edges(self):
        rows = dsn_keepouts.outline_band_rows(DSN, 100.0)
        self.assertEqual(len(rows), 4)            # one quad per edge
        self.assertTrue(all('polygon signal 0' in r for r in rows))
        # the board interior stays free: no band vertex reaches (2000, 2000)
        text = ' '.join(rows)
        self.assertNotIn(' 2000.0 2000.0', text)


class BalanceGuard(unittest.TestCase):
    def test_refuses_unbalanced(self):
        with self.assertRaises(AutorouteError):
            dsn_keepouts.assert_balanced('((a) (b)')
        with self.assertRaises(AutorouteError):
            dsn_keepouts.assert_balanced('(a (b')
        dsn_keepouts.assert_balanced('(a (b (c 1)) )')


class ClassWidths(unittest.TestCase):
    def test_classes_parse_members_and_rules(self):
        dsn = DSN.replace('(placement', NETCLASS + '(placement')
        widths, nets = dsn_keepouts._class_widths(dsn)
        self.assertEqual(widths.get('kicad_default'), 152.4)
        self.assertEqual(nets.get('NET1'), 'kicad_default')
        self.assertEqual(nets.get('NET-2'), 'kicad_default')


class FloorSession(unittest.TestCase):
    def test_widens_only_below_the_rule(self):
        ses = ('(session "x"\n  (resolution um 100)\n  (baseDesign "x.dsn")\n'
               '  (route\n    (net "NET-2"\n      (wire\n'
               '        (path F.Cu 122\n          100 100\n'
               '          200 100\n        )\n      )\n      (wire\n'
               '        (path F.Cu 1524\n          100 200\n'
               '          200 200\n        )\n      )\n    )\n  )\n)')
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            ses_path = Path(tmp) / 'out.ses'
            dsn_path = Path(tmp) / 'out.dsn'
            dsn = DSN.replace('(placement', NETCLASS + '(placement')
            dsn_path.write_text(dsn, encoding='utf-8')
            ses_path.write_text(ses, encoding='utf-8')
            report = dsn_keepouts.floor_session_widths(ses_path, dsn_path)
            # DSN rule 152.4, session resolution 10x the DSN's -> floor 1524
            self.assertEqual(report['floored'], 1)
            self.assertAlmostEqual(report['floors'].get('NET-2'), 1524.0)
            out = ses_path.read_text(encoding='utf-8')
            self.assertIn('(path F.Cu 1524', out)
            self.assertNotIn('(path F.Cu 122', out)


if __name__ == '__main__':
    unittest.main()
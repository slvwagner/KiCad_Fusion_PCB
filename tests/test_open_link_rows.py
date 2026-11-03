"""Which open DRC rows each link pass takes, and how it reads their ends."""

import unittest

from kicad_fusion.autoroute import links, pns

DRC = {'unconnected_items': [
    {'items': [{'description': 'PTH pad 4 [DT3_MOT-U] of J3', 'pos': {'x': 60.47, 'y': -10.89}},
               {'description': 'Pad 9 [DT3_MOT-U] of J2 on B.Cu', 'pos': {'x': 113.0, 'y': -41.5}}]},
    {'items': [{'description': 'PTH pad 2 [+24V] of J7', 'pos': {'x': 124.12, 'y': -23.65}},
               {'description': 'Track [+24V] on B.Cu, length 1.5115 mm', 'pos': {'x': 127.5, 'y': -26.59}}]},
    {'items': [{'description': 'Zone [GND] on B.Cu, priority 0', 'pos': {'x': -1, 'y': 1}},
               {'description': 'Zone [GND] on B.Cu, priority 0', 'pos': {'x': -1, 'y': 1}}]},
    {'items': [{'description': 'Pad 1 [A] of U1 on F.Cu', 'pos': {'x': 0, 'y': 0}},
               {'description': 'Pad 2 [A] of U2 on B.Cu', 'pos': {'x': 5, 'y': 0}}]},
]}


class LinkRowTests(unittest.TestCase):
    def test_maze_takes_every_same_net_pair_but_not_zone_islands(self):
        rows = links._open_rows(DRC)
        self.assertEqual([r['net'] for r in rows], ['DT3_MOT-U', '+24V', 'A'])
        self.assertEqual(rows[1]['ends'][1]['description'][:5], 'Track')

    def test_pns_takes_pad_pairs_with_their_shared_layers(self):
        rows = pns._pad_rows(DRC)
        self.assertEqual([r['net'] for r in rows], ['DT3_MOT-U', 'A'])
        first = rows[0]
        # A through-hole pad reaches both faces; the SMD end fixes the layer.
        self.assertEqual(first['layers'], ['B.Cu'])
        self.assertEqual(first['from'], {'reference': 'J3', 'pad': '4'})
        self.assertEqual(first['to'], {'reference': 'J2', 'pad': '9'})
        # SMD pads on opposite faces share no layer: listed, but nothing to try.
        self.assertEqual(rows[1]['layers'], [])

    def test_pns_turns_a_track_end_into_the_nearest_same_net_pad(self):
        pads = [('J7.2', '+24V', 124.12, -23.65, {'*.Cu'}),
                ('J6.2', '+24V', 127.5, -30.0, {'B.Cu'}),
                ('J5.2', '+24V', 83.5, -30.0, {'B.Cu'})]
        rows = [r for r in pns._pad_rows(DRC, pads) if r['net'] == '+24V']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['from'], {'reference': 'J7', 'pad': '2'})
        self.assertEqual(rows[0]['to'], {'reference': 'J6', 'pad': '2'})
        self.assertEqual(rows[0]['layers'], ['B.Cu'])


class VariantTests(unittest.TestCase):
    PADS = [('J3.4', 'N', 0.0, 0.0, {'*.Cu'}), ('J2.9', 'N', 40.0, 0.0, {'B.Cu'})]
    ROW = {'net': 'N', 'layers': ['B.Cu'], 'from': {'reference': 'J3', 'pad': '4'},
           'to': {'reference': 'J2', 'pad': '9'}}

    def test_direct_both_ways_first_then_escapes(self):
        v = list(pns._variants(self.ROW, self.PADS))
        self.assertEqual([(r['from']['reference'], r['layer'], 'transitions' in r) for r in v[:2]],
                         [('J3', 'B.Cu', False), ('J2', 'B.Cu', False)])
        # Leave the through-hole connector on F.Cu, drop to B.Cu 3 mm out.
        third = v[2]
        self.assertEqual((third['from']['reference'], third['layer']), ('J3', 'F.Cu'))
        self.assertEqual(third['transitions'], [{'at_nm': [3000000, 0], 'layer': 'B.Cu'}])
        self.assertEqual(len(v), len({str(sorted(r.items())) for r in v}))   # no duplicates

    def test_snapping_moves_vias_and_drops_unplaceable_escapes(self):
        moved = list(pns._variants(self.ROW, self.PADS, snap=lambda n, x, y: (x, y + 0.5)))
        self.assertEqual(moved[2]['transitions'][0]['at_nm'], [3000000, 500000])
        none = list(pns._variants(self.ROW, self.PADS, snap=lambda n, x, y: None))
        self.assertTrue(all('transitions' not in r for r in none))


class CorridorTests(unittest.TestCase):
    def test_blockers_rank_by_copper_inside_the_band(self):
        import tempfile
        from pathlib import Path
        board = '''(kicad_pcb
\t(segment (start 10 -5) (end 10 5) (width 0.2) (layer "B.Cu") (net "CROSS") (uuid "a"))
\t(segment (start 20 -1) (end 30 -1) (width 0.2) (layer "B.Cu") (net "ALONG") (uuid "b"))
\t(segment (start 0 20) (end 40 20) (width 0.2) (layer "B.Cu") (net "FAR") (uuid "c"))
\t(segment (start 5 0) (end 6 0) (width 0.2) (layer "B.Cu") (net "GND") (uuid "d"))
)'''
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'b.kicad_pcb'
            path.write_text(board, encoding='utf-8')
            nets = pns._corridor_nets(path, (0, 0), (40, 0), 3.0, exclude={'GND'})
        self.assertEqual([n for n, _ in nets], ['ALONG', 'CROSS'])
        self.assertAlmostEqual(dict(nets)['ALONG'], 10.0, delta=0.6)


if __name__ == '__main__':
    unittest.main()

"""Route quality: detours against the 45-degree reference, and redundant loops."""

import unittest

from kicad_fusion.verify import route_quality


def wire(net, a, b, layer='B.Cu', width=0.2):
    return {'kind': 'wire', 'net': net, 'layer': layer, 'width': width, 'start': a, 'end': b}


def pad(net, ref, x, y, layer='B.Cu'):
    return {'kind': 'pad', 'net': net, 'x': x, 'y': y, 'w': 1.0, 'h': 1.0, 'pad_shape': 'rect',
            'degrees': 0.0, 'drill': 0.0, 'reference': ref, 'name': '1', 'layer': layer,
            'layers': [layer]}


class RouteQualityTests(unittest.TestCase):
    def test_a_straight_route_has_no_excess(self):
        objs = [pad('S', 'A', 0, 0), pad('S', 'B', 10, 0), wire('S', (0, 0), (10, 0))]
        report = route_quality.analyze(objs)
        self.assertEqual(report['totals']['notable_detours'], 0)
        self.assertAlmostEqual(report['totals']['excess_mm_total'], 0.0)

    def test_a_long_way_round_is_a_detour(self):
        objs = [pad('S', 'A', 0, 0), pad('S', 'B', 10, 0),
                wire('S', (0, 0), (0, 10)), wire('S', (0, 10), (10, 10)), wire('S', (10, 10), (10, 0))]
        report = route_quality.analyze(objs)
        self.assertEqual(report['totals']['notable_detours'], 1)
        detour = report['detours'][0]
        self.assertAlmostEqual(detour['length_mm'], 30.0)
        self.assertAlmostEqual(detour['reference_length_mm'], 10.0)

    def test_a_route_laid_beside_an_old_stub_is_a_redundant_loop(self):
        # Two copper paths between the same pads: the second closes a cycle.
        objs = [pad('P', 'A', 0, 0), pad('P', 'B', 10, 0), wire('P', (0, 0), (10, 0)),
                wire('P', (0, 0), (0, 2)), wire('P', (0, 2), (10, 2)), wire('P', (10, 2), (10, 0))]
        report = route_quality.analyze(objs)
        self.assertEqual(report['totals']['redundant_loops'], 1)
        self.assertEqual(report['loops'][0]['net'], 'P')

    def test_a_loop_splits_into_removable_branches_with_their_segments(self):
        objs = [pad('P', 'A', 0, 0), pad('P', 'B', 10, 0),
                dict(wire('P', (0, 0), (10, 0)), uuid='direct'),
                dict(wire('P', (0, 0), (0, 2)), uuid='u1'),
                dict(wire('P', (0, 2), (10, 2)), uuid='u2'),
                dict(wire('P', (10, 2), (10, 0)), uuid='u3')]
        loops = route_quality.loop_branches(objs, 'P')
        self.assertEqual(len(loops), 1)
        branches = loops[0]['branches']
        self.assertEqual([sorted(b['uuids']) for b in branches], [['u1', 'u2', 'u3'], ['direct']])
        self.assertAlmostEqual(branches[0]['length_mm'], 14.0)

    def test_poured_nets_are_skipped_whatever_their_name(self):
        tracks = [wire('RET', (0, 0), (0, 10)), wire('RET', (0, 10), (10, 10)), wire('RET', (10, 10), (10, 0))]
        objs = [pad('RET', 'A', 0, 0), pad('RET', 'B', 10, 0)] + tracks
        fill = {'kind': 'fill', 'net': 'RET', 'layer': 'B.Cu', 'points': [(0, 0), (1, 0), (1, 1)], 'holes': []}
        self.assertEqual(route_quality.analyze(objs + [fill])['totals']['paths'], 0)
        # Without a pour the same net is a routed net and is measured.
        self.assertEqual(route_quality.analyze(objs)['totals']['notable_detours'], 1)

    def test_a_through_hole_pad_reaches_inner_layers(self):
        tht = dict(pad('S', 'A', 0, 0), layers=['*.Cu'])
        objs = [tht, pad('S', 'B', 10, 0, layer='In2.Cu'), wire('S', (0, 0), (10, 0), layer='In2.Cu')]
        report = route_quality.analyze(objs)
        self.assertEqual(report['per_net']['S']['redundant_loops'], 0)
        self.assertEqual(report['totals']['paths'], 1)
        self.assertEqual(report['totals']['excess_mm_total'], 0.0)


if __name__ == '__main__':
    unittest.main()

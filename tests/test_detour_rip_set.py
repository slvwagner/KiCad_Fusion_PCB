"""Freeing one detoured path of a multi-pad net (``pns.detour_rip_set``)."""
import unittest

from kicad_fusion.autoroute.pns import detour_rip_set

NET = 'P'


def pad(ref, x, y, layer='F.Cu'):
    return dict(kind='pad', net=NET, x=x, y=y, w=1.0, h=1.0, pad_shape='rect', degrees=0,
                drill=0.0, reference=ref, layer=layer, name='1', layers=[layer])


def wire(uuid, a, z, layer='F.Cu'):
    return dict(kind='wire', net=NET, layer=layer, width=0.25, start=a, end=z, uuid=uuid)


def via(uuid, x, y):
    return [dict(kind='via', net=NET, x=x, y=y, size=0.6, drill=0.3, layer=layer,
                 layers=['F.Cu', 'B.Cu'], uuid=uuid) for layer in ('F.Cu', 'B.Cu')]


class DetourRipSet(unittest.TestCase):
    def test_stubs_left_by_the_path_are_peeled_back_to_the_pads(self):
        # A -(F)- via1 =(B, the detour)= via2 -(F)- B
        objects = [pad('A', 0, 0), pad('B', 30, 0),
                   wire('a1', (0, 0), (10, 0)), *via('v1', 10, 0),
                   wire('path', (10, 0), (20, 0), 'B.Cu'), *via('v2', 20, 0),
                   wire('b1', (20, 0), (30, 0))]
        self.assertEqual(set(detour_rip_set(objects, NET, ['path'])),
                         {'path', 'v1', 'v2', 'a1', 'b1'})

    def test_a_junction_stops_the_peeling(self):
        # A and C both reach via1 on F.Cu: deleting the path frees via1 (one
        # layer left, so it is a dangling via) but the junction stays.
        objects = [pad('A', 0, 0), pad('C', 10, 10), pad('B', 30, 0),
                   wire('a1', (0, 0), (10, 0)), wire('c1', (10, 10), (10, 0)),
                   *via('v1', 10, 0), wire('path', (10, 0), (20, 0), 'B.Cu'),
                   *via('v2', 20, 0), wire('b1', (20, 0), (30, 0))]
        rip = set(detour_rip_set(objects, NET, ['path']))
        self.assertNotIn('a1', rip)
        self.assertNotIn('c1', rip)
        self.assertTrue({'path', 'v1', 'v2', 'b1'} <= rip)

    def test_a_via_left_with_copper_on_one_layer_only_is_removed(self):
        # via1 sits on two B.Cu tracks that meet there; its F.Cu side was the
        # detour.  It touches one layer only: KiCad's dangling via.
        objects = [pad('A', 0, 0, 'B.Cu'), pad('B', 30, 0), pad('C', 10, 10, 'B.Cu'),
                   wire('a1', (0, 0), (10, 0), 'B.Cu'), wire('c1', (10, 0), (10, 10), 'B.Cu'),
                   *via('v1', 10, 0), wire('path', (10, 0), (30, 0))]
        rip = set(detour_rip_set(objects, NET, ['path']))
        self.assertIn('v1', rip)
        self.assertFalse({'a1', 'c1'} & rip)

    def test_a_track_wholly_inside_a_pad_is_removed(self):
        # pad A (1 x 1 mm at the origin) carries a 0.2 mm stub inside itself
        # and a real track to pad B; the stub is noise, the track is not.
        objects = [pad('A', 0, 0), pad('B', 10, 0),
                   wire('stub', (-0.1, 0), (0.1, 0)), wire('ab', (0.3, 0), (10, 0)),
                   wire('path', (10, 0), (20, 0))]
        rip = set(detour_rip_set(objects, NET, ['path']))
        self.assertIn('stub', rip)
        self.assertNotIn('ab', rip)

    def test_a_net_with_pour_fills_is_not_peeled(self):
        objects = [pad('A', 0, 0), wire('a1', (0, 0), (10, 0)), wire('path', (10, 0), (20, 0)),
                   dict(kind='fill', net=NET, layer='F.Cu', points=[])]
        self.assertEqual(detour_rip_set(objects, NET, ['path']), ['path'])


if __name__ == '__main__':
    unittest.main()

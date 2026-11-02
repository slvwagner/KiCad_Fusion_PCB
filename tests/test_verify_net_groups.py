"""Filled net groups over synthetic boards (the port's tests, task 3.3).

Touch-join, cross-layer unification, the terminal (pad-holding) group and
the unstitched island candidates — each through a known good case and its
finding case.
"""
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.verify import net_groups


def board(*elements):
    return ('(kicad_pcb (version 20240108) (generator test)\n'
            + '\n'.join(elements) + ')\n')


def pad(x, y, *, net='GND', ref='U1', name='1'):
    return (f'(footprint "PKG:P" (layer "F.Cu") (at {x} {y})\n'
            f'(property "Reference" "{ref}")\n'
            f'(pad "{name}" thru_hole circle (at 0 0) (size 1.2 1.2)'
            f' (drill 0.8) (layers "*.Cu" "*.Mask") (net "{net}")))\n')


def smd(x, y, *, net='GND', ref='U1', name='1'):
    return (f'(footprint "PKG:P" (layer "F.Cu") (at {x} {y})\n'
            f'(property "Reference" "{ref}")\n'
            f'(pad "{name}" smd rect (at 0 0) (size 1 1) (layer "F.Cu")'
            f' (net "{net}")))\n')


def segment(x1, y1, x2, y2, *, net='GND', layer='F.Cu', width=0.2):
    return (f'(segment (start {x1} {y1}) (end {x2} {y2}) (width {width})'
            f' (layer "{layer}") (net "{net}"))\n')


def via(x, y, *, net='GND'):
    return (f'(via (at {x} {y}) (size 0.6) (drill 0.3)'
            f' (layers "F.Cu" "B.Cu") (net "{net}"))\n')


def zone_fill(net, layer, pts):
    return (f'(zone (net 0) (net_name "{net}") (layer "{layer}")\n'
            f' (filled_polygon (layer "{layer}")'
            f' (pts {" ".join(f"(xy {p[0]} {p[1]})" for p in pts)})))\n')


def parse(text):
    from kicad_fusion.ir.sexpr import parse
    return parse(text)


class NetGroupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='netgroups-'))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def groups_for(self, *elements, fills=None):
        from kicad_fusion.verify.copper import copper
        return net_groups.groups(parse(board(*elements)), objects=None, fills=fills)

    def test_touching_copper_and_pad_are_one_group(self):
        text = board(pad(10, 10), segment(0, 10, 10, 10))
        groups = net_groups.groups(objects=self.rows(text), fills=None)['GND']
        self.assertEqual(len(groups), 1)
        kinds = sorted(o['kind'] for o in groups[0])
        self.assertEqual(kinds, ['pad', 'wire'])

    def test_same_net_separate_shapes_are_two_groups(self):
        text = board(pad(10, 10), segment(40, 40, 45, 45))
        groups = net_groups.groups(objects=self.rows(text), fills=None)['GND']
        self.assertEqual(len(groups), 2)
        # the pad-holding group ranks first
        self.assertEqual(groups[0][0]['kind'], 'pad')

    def test_saved_fill_islands_join_their_group(self):
        # the board carries no saved fill; the artifact is the only pour
        # truth, and the island joins the pad+track group by touch
        text = board(pad(10, 10), segment(0, 10, 20, 10))
        groups = net_groups.groups(objects=self.rows(text),
                                   fills=net_groups.fills_of(self._fills_file()))['GND']
        self.assertEqual(len(groups), 1)
        self.assertEqual(sum(o['kind'] == 'fill' for o in groups[0]), 1)

    def test_two_pour_truths_are_refused(self):
        island = zone_fill('GND', 'F.Cu', [(0, 0), (20, 0), (20, 20), (0, 20)])
        text = board(pad(10, 10), island)
        with self.assertRaises(ValueError) as caught:
            net_groups.groups(objects=self.rows(text),
                              fills_path=self._fills_file())
        self.assertIn('saved fill', str(caught.exception))

    def test_via_projections_are_one_member_two_rows(self):
        text = board(via(5, 5), segment(5, 5, 9, 5, layer='B.Cu'))
        groups = net_groups.groups(objects=self.rows(text), fills=None)['GND']
        self.assertEqual(len(groups), 1, 'the via joins its own B.Cu track')

    def test_unstitched_islands_are_candidates_with_position(self):
        island = zone_fill('GND', 'B.Cu', [(100, 100), (104, 100), (104, 104), (100, 104)])
        # the pad group on F.Cu and the far B.Cu island: no pad member
        rows_map = self.groups_map(board(pad(10, 10), island))
        islands = net_groups.unstitched(net_groups=rows_map)
        self.assertEqual(len(islands), 1)
        row = islands[0]
        self.assertEqual(row['net'], 'GND')
        self.assertAlmostEqual(row['position_mm'][0], 102.0, places=3)
        self.assertEqual(row['area_mm2'], 16.0)

    def test_every_group_with_a_pad_is_not_unstitched(self):
        rows_map = self.groups_map(board(pad(10, 10), segment(10, 10, 13, 10)))
        self.assertEqual(net_groups.unstitched(net_groups=rows_map), [])

    def _fills_file(self):
        path = self.tmp / 'fills.json'
        path.write_text(json.dumps({'schema_version': 1, 'islands': [
            {'net': 'GND', 'layer': 'F.Cu',
             'outline': [[0, 0], [20, 0], [20, 20], [0, 20]], 'holes': []}]}),
            encoding='utf-8')
        return path

    def rows(self, text):
        from kicad_fusion.verify.copper import copper
        return copper(parse(text))

    def groups_map(self, text):
        from kicad_fusion.verify.copper import copper
        return net_groups.groups(objects=copper(parse(text)),
                                 fills=net_groups.fills_of(self._fills_file()))


if __name__ == '__main__':
    unittest.main()
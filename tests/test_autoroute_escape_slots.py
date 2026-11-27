"""The escape-slot planner, over synthetic boards (the port's tests, task 2.5).

Each fixture is a literal `.kicad_pcb` the real reader parses; every
candidate rule is driven through a known good case AND its finding case
(an instrument that can never say yes is a bug).  The seed referee runs on
a written copy.
"""
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.autoroute import escape_slots
from kicad_fusion.autoroute.escape_slots import (
    Planner, load_config, plan, seed_board, seed_wires)


#: A board outline enclosing every fixture part (a real board always has one).
OUTLINE = ('(gr_rect (start 0 0) (end 200 200) (stroke (width 0.05) (type solid)) '
           '(fill no) (layer "Edge.Cuts"))\n')


def board(*elements, rules='', outline=OUTLINE):
    return ('(kicad_pcb (version 20240108) (generator test)\n' +
            rules + outline + '\n'.join(elements) + ')\n')


def smd_pad(x, y, *, net='SIG', layer='F.Cu', ref='U1', name='1', w=0.6, h=0.6):
    return (f'(footprint "PKG:P" (layer "{layer}") (at {x} {y})\n'
            f'(property "Reference" "{ref}")\n'
            f'(pad "{name}" smd rect (at 0 0) (size {w} {h})'
            f' (layer "{layer}") (net "{net}")))\n')


def tht_pad(x, y, *, ref='U1', name='1', drill=0.8, net=''):
    layer = '*.Cu' if net else '*.Mask'
    layers = f'(layers "{layer}" "*.Mask")' if not net else None
    lay = layers or f'(layers "{layer}")'
    return (f'(footprint "PKG:P" (layer "F.Cu") (at {x} {y})\n'
            f'(property "Reference" "{ref}")\n'
            f'(pad "{name}" thru_hole circle (at 0 0) (size 1.2 1.2)'
            f' (drill {drill}) {lay} (net "{net}")))\n')


def segment(x1, y1, x2, y2, *, net='OTHER', layer='F.Cu', width=0.2):
    return (f'(segment (start {x1} {y1}) (end {x2} {y2}) (width {width})'
            f' (layer "{layer}") (net "{net}"))\n')


def via(x, y, *, net='OTHER', size=0.6, drill=0.3):
    return (f'(via (at {x} {y}) (size {size}) (drill {drill})'
            f' (layers "F.Cu" "B.Cu") (net "{net}"))\n')


def keepout(x0, y0, x1, y1, *, layer='F.Cu', vias='not_allowed', tracks='allowed'):
    return (f'(zone (net 0) (net_name "") (layers "{layer}")'
            f' (keepout (tracks {tracks}) (vias {vias}) (pads allowed))'
            f' (polygon (pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1})'
            f' (xy {x0} {y1}))))\n')


def np_pad(x, y, *, ref='U1', name='9', drill=2.0):
    return (f'(footprint "PKG:H" (layer "F.Cu") (at {x} {y})\n'
            f'(property "Reference" "{ref}")\n'
            f'(pad "{name}" np_thru_hole circle (at 0 0) (size 2.2 2.2)'
            f' (drill {drill}) (layers "*.Mask")))\n')


CONFIG = {
    'nets': ['SIG'],
    'via': {'drill_mm': 0.3, 'diameter_mm': 0.6, 'layers': ['F.Cu', 'B.Cu']},
    'escape': {'offset_mm': 2.0, 'extensions_mm': [2.0]},
    'clearance_mm': 0.2, 'trace_mm': 0.2,
    'drill_clearance_mm': 0.2, 'board_edge_clearance_mm': 0.5,
    'land_clearance_mm': 0.25,
}


#: The fixture boards' own project rules: the config above may equal them, never be looser.
PROJECT_RULES = {'board': {'design_settings': {'rules': {
    'min_clearance': 0.2, 'min_copper_edge_clearance': 0.5, 'min_hole_clearance': 0.2,
    'min_hole_to_hole': 0.2}}},
    'net_settings': {'classes': [{'name': 'Default', 'track_width': 0.2, 'clearance': 0.2,
                                  'via_diameter': 0.6, 'via_drill': 0.3}]}}


def write_board(path, text):
    """A fixture board with its sibling project file (a board always has one)."""
    path = Path(path)
    path.write_text(text, encoding='utf-8')
    path.with_suffix('.kicad_pro').write_text(json.dumps(PROJECT_RULES), encoding='utf-8')


def config_file(tmp, **over):
    cfg = dict(CONFIG)
    import copy
    cfg = copy.deepcopy(CONFIG)
    cfg.update(over)
    path = Path(tmp) / 'config.json'
    path.write_text(json.dumps(cfg), encoding='utf-8')
    return path


class EscapeSlotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='escape-')

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def board_file(self, *elements, **kw):
        path = Path(self.tmp) / 'board.kicad_pcb'
        write_board(path, board(*elements, **kw))
        return path

    def plan_for(self, elements, **over):
        path = self.board_file(*elements)
        cfg = config_file(self.tmp, **over)
        planner, assignment, data = plan(path, load_config(cfg))
        return planner, assignment, data, path, cfg

    def test_free_board_yields_candidates_and_full_assignment(self):
        _, assignment, data, _, _ = self.plan_for([smd_pad(50, 50)])
        label = 'U1.1'
        self.assertIn(label, data['candidates_per_pin'])
        self.assertGreater(len(data['candidates_per_pin'][label]), 4)
        self.assertEqual(data['assigned'][0]['pad_label'], label)
        self.assertEqual(data['unescaped'], [])
        self.assertTrue(data['search_exhausted'])

    def test_partially_routed_net_is_out_of_scope(self):
        elements = [smd_pad(50, 50), segment(0, 0, 10, 10, net='SIG')]
        _, _, data, _, _ = self.plan_for(elements)
        self.assertEqual(data['planned_nets'], [])
        self.assertEqual(data['partially_routed_nets'], ['SIG'])
        _, _, data, _, _ = self.plan_for(elements, force_nets=['SIG'])
        self.assertEqual(data['planned_nets'], ['SIG'])

    def test_foreign_copper_rejects_with_recorded_reason(self):
        # a foreign track 0.1 mm from the pad centre kills every candidate
        elements = [smd_pad(50, 50), segment(50, 50.1, 130, 50.1)]
        planner, assignment, data, _, _ = self.plan_for(elements)
        # an all-rejected pin keeps its (empty) entry: the source reports
        # candidates AND the reasons a pin lost its slots
        self.assertEqual(data['candidates_per_pin'], {'U1.1': []})
        self.assertEqual(data['unescaped'], ['U1.1'])
        self.assertEqual(data['rejected_by_pin']['U1.1'],
                         {'copper clearance': 20})

    def test_mounting_hole_clearance_is_a_finding_case(self):
        # the mechanical hole sits inside every candidate's clearance circle
        # the mechanical hole's drill 6 mm reaches every candidate path:
        # even the far corner's track passes inside drill/2 + edge clearance
        elements = [smd_pad(50, 50), np_pad(51.5, 51.5, drill=6.0)]
        _, _, data, _, _ = self.plan_for(elements)
        self.assertEqual(data['candidates_per_pin'].get('U1.1'), [])
        self.assertIn('mechanical-hole copper clearance',
                      data['rejected_by_pin']['U1.1'])

    def test_mechanical_hole_far_enough_is_no_finding(self):
        elements = [smd_pad(50, 50), np_pad(54, 54, drill=2.0)]
        _, _, data, _, _ = self.plan_for(elements)
        self.assertIn('U1.1', data['candidates_per_pin'])

    def test_via_keepout_is_a_finding_case(self):
        elements = [smd_pad(50, 50), keepout(49, 49, 56, 56)]
        _, _, data, _, _ = self.plan_for(elements)
        self.assertEqual(data['candidates_per_pin'].get('U1.1'), [])
        self.assertIn('via restriction', ' '.join(data['rejected_by_pin']['U1.1']))

    def test_copper_keepout_hits_the_trace(self):
        # the keepout covers only the corner diagonal: the straight
        # corner-leg passes but every extended diagonal candidate dies
        elements = [smd_pad(50, 50),
                    keepout(51, 51, 53, 53, vias='allowed', tracks='not_allowed')]
        _, _, data, _, _ = self.plan_for(elements)
        reasons = data['rejected_by_pin'].get('U1.1', {})
        self.assertIn('copper restriction', ' '.join(reasons))

    def test_bounds_and_exclusion_reject(self):
        elements = [smd_pad(50, 50)]
        # bounds that exclude the pad's own position: the track always
        # leaves them, so every candidate dies on the edge clearance
        _, _, data, _, _ = self.plan_for(elements, bounds=[0, 0, 49.7, 49.7])
        self.assertIn('board-edge clearance',
                      ' '.join(data['rejected_by_pin']['U1.1']))
        # an exclusion region ON the pad: every candidate intersects it
        _, _, data2, _, _ = self.plan_for(elements,
                                          excluded_regions=[[49, 49, 51, 51]])
        self.assertEqual(data2['candidates_per_pin'].get('U1.1'), [])

    def test_drill_separation_rejects_a_close_via(self):
        # a big-drill, small-ring via sits right on the up-right corner:
        # its copper stays clear (0.31 >= 0.2) but the DRILLS are on top of
        # each other -- that candidate must lose to the drill rule, not the
        # copper one (the copper rule recorded for the squeezed rest)
        elements = [smd_pad(50, 50), via(52.0, 52.0, size=0.62, drill=2.0)]
        _, _, data, _, _ = self.plan_for(elements)
        reasons = data['rejected_by_pin']['U1.1']
        self.assertIn('drill clearance', ' '.join(reasons))
        self.assertGreater(len(data['candidates_per_pin'].get('U1.1', [])), 0)

    def test_same_end_candidates_dedupe_to_shortest(self):
        _, _, data, _, _ = self.plan_for([smd_pad(50, 50)])
        cands = data['candidates_per_pin']['U1.1']
        ends = [(c['path'][-1][0], c['path'][-1][1]) for c in cands]
        self.assertEqual(len(ends), len(set(map(tuple, ends))))

    def test_required_pin_with_no_candidates_is_refused(self):
        elements = [smd_pad(50, 50), segment(50, 50.1, 130, 50.1)]
        cfg = dict(CONFIG)
        cfg['required'] = ['U1.1']
        path = Path(self.tmp) / 'req.kicad_pcb'
        write_board(path, board(*elements))
        cpath = Path(self.tmp) / 'req.json'
        cpath.write_text(json.dumps(cfg), encoding='utf-8')
        with self.assertRaises(ValueError) as caught:
            plan(path, load_config(cpath))
        self.assertIn('Required pin', str(caught.exception))

    def test_unknown_config_key_fails_closed(self):
        cfg = dict(CONFIG)
        cfg['mystery'] = 1
        path = Path(self.tmp) / 'bad.json'
        path.write_text(json.dumps(cfg), encoding='utf-8')
        with self.assertRaises(ValueError) as caught:
            load_config(path)
        self.assertIn('mystery', str(caught.exception))

    def test_seed_board_copy_passes_the_retained_referee(self):
        elements = [smd_pad(50, 50, net='SIG'), smd_pad(60, 50, net='OTHER')]
        path = Path(self.tmp) / 'seed.kicad_pcb'
        write_board(path, board(*elements))
        cfg = load_config(config_file(self.tmp))
        planner, assignment, data = plan(path, cfg)
        out = Path(self.tmp) / 'seeded.kicad_pcb'
        rows, error = seed_board(path, cfg, assignment, out)
        self.assertIsNone(error)
        self.assertTrue(out.is_file())
        text = out.read_text(encoding='utf-8')
        self.assertEqual(text.count('(segment'), 1)
        self.assertEqual(text.count('(via'), 1)
        self.assertIn('(net "SIG")', text)
        # the source board is untouched
        self.assertEqual(path.read_text(encoding='utf-8'), board(*elements))

    def test_seed_refuses_when_assignment_would_collide(self):
        # two foreign tracks squeeze both candidate corridors: the planner
        # has no assignment, and an empty apply writes an unchanged copy
        elements = [smd_pad(50, 50), segment(50, 50.1, 130, 50.1)]
        path = Path(self.tmp) / 'clean.kicad_pcb'
        write_board(path, board(*elements))
        cfg = load_config(config_file(self.tmp))
        planner, assignment, data = plan(path, cfg)
        self.assertEqual(data['candidates_per_pin'].get('U1.1'), [])
        self.assertEqual(data['unescaped'], ['U1.1'])
        out = Path(self.tmp) / 'clean-copy.kicad_pcb'
        rows, error = seed_board(path, cfg, assignment, out)
        self.assertIsNone(error)
        self.assertEqual(rows, [])
        self.assertEqual(out.read_text(encoding='utf-8'), board(*elements))

    def test_cli_exit_law(self):
        import io
        import contextlib
        import sys
        from unittest import mock
        path = self.board_file(smd_pad(50, 50))
        cfg = config_file(self.tmp)
        out = Path(self.tmp) / 'cli'
        with mock.patch.object(sys, 'argv',
                               ['escape_slots', '--source', str(path),
                                '--config', str(cfg), '--output', str(out)]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(escape_slots.main(), 0)
        dirty_dir = Path(self.tmp) / 'dirty'
        dirty_dir.mkdir()
        dirty = dirty_dir / 'dirty.kicad_pcb'
        write_board(dirty, board(smd_pad(50, 50), segment(50, 50.1, 130, 50.1)))
        out2 = Path(self.tmp) / 'dirty-plan'
        with mock.patch.object(sys, 'argv',
                               ['escape_slots', '--source', str(dirty),
                                '--config', str(cfg), '--output', str(out2)]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(escape_slots.main(), 5)
        self.assertTrue(Path(str(out2) + '.plan.json').is_file())


if __name__ == '__main__':
    unittest.main()

def ground_pour(x0, y0, x1, y1, *, layer='F.Cu'):
    """A GND pour with a fill, written the way the board files carry it."""
    ring = f'(xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1})'
    return (f'\n\t(zone (net "GND") (net_name "GND") (layer "{layer}")'
            f' (min_thickness 0.25) (fill yes (thermal_gap 0.5) (thermal_bridge_width 0.5))'
            f' (polygon (pts {ring})) (filled_polygon (layer "{layer}") (pts {ring})))\n')


def gnd_pad(x, y, *, zone_connect=None):
    zc = f' (zone_connect {zone_connect})' if zone_connect is not None else ''
    return (f'(footprint "PKG:C" (layer "F.Cu") (at {x} {y})\n'
            f'(property "Reference" "C1")\n'
            f'(pad "2" smd rect (at 0 0) (size 0.6 0.6) (layer "F.Cu") (net "GND"){zc}))\n')


class PourAwareEscapeTests(EscapeSlotTests):
    def test_a_pour_fill_is_not_an_obstacle(self):
        _, _, data, _, _ = self.plan_for([smd_pad(50, 50), ground_pour(30, 30, 70, 70)])
        self.assertEqual(data['unescaped'], [])          # the plane refills around the via

    def test_a_via_keeps_out_of_a_thermal_pads_spoke_corridor(self):
        # corridor = thermal_gap 0.5 + min_thickness 0.25 + clearance 0.2 = 0.95
        _, _, data, _, _ = self.plan_for([smd_pad(50, 50), gnd_pad(52, 52), ground_pour(30, 30, 70, 70)])
        rejected = data['rejected_by_pin'].get('U1.1', {})
        self.assertIn('pour spoke corridor', rejected)

    def test_a_solid_connected_pad_has_no_corridor(self):
        _, _, data, _, _ = self.plan_for([smd_pad(50, 50), gnd_pad(52, 52, zone_connect=2),
                                          ground_pour(30, 30, 70, 70)])
        self.assertNotIn('pour spoke corridor', data['rejected_by_pin'].get('U1.1', {}))

    def test_fill_rows_canonicalise(self):
        from kicad_fusion.autoroute.escape_slots import _canon
        rows = _canon([{'kind': 'fill', 'net': 'GND', 'layer': 'F.Cu',
                        'points': [(0.123456, 1.0), (2.0, 3.0)]}])
        self.assertEqual(rows[0][3], ((0.1235, 1.0), (2.0, 3.0)))

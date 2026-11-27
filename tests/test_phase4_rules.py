"""Regression tests for phase 4 of the generalization fixes (2026-11-27): routing rules come
from the project and are never relaxed (IDs R4-R9). Synthetic data only."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kicad_fusion.autoroute import AutorouteError, campaign, maze
from kicad_fusion.ir.sexpr import parse

RULES = {'track_width': 0.2}


class PowerWidth(unittest.TestCase):  # R4
    def test_a_profile_may_only_widen(self):
        self.assertEqual(campaign.power_width({}, RULES), 0.2)
        self.assertEqual(campaign.power_width({'power_width_mm': 0.5}, RULES), 0.5)
        with self.assertRaisesRegex(AutorouteError, 'only widen'):
            campaign.power_width({'power_width_mm': 0.15}, RULES)


class DrillsAndEdges(unittest.TestCase):  # R5, R6
    def test_oval_drills_keep_their_hole_clearance(self):
        self.assertEqual(maze.drill_radius(parse('(drill oval 1.0 2.0)')), 1.0)
        self.assertEqual(maze.drill_radius(parse('(drill 0.8)')), 0.4)
        self.assertEqual(maze.drill_radius(None), 0.0)

    def test_the_outline_margin_is_the_edge_clearance(self):
        board = parse('(kicad_pcb (gr_line (start 0 0) (end 10 0) (layer "Edge.Cuts")))')
        common = dict(track_width=0.2, clearance=0.2, hole_clearance=0.2, drill_clearance=0.2,
                      via_drill=0.3, via_diameter=0.6)
        with_edge = maze.BoardModel(board, {'Default': maze.Profile(edge_clearance=0.5, **common)})
        without = maze.BoardModel(board, {'Default': maze.Profile(**common)})
        self.assertEqual(with_edge._outline_margin(), 0.5)
        self.assertEqual(without._outline_margin(), 0.2)


class EscapeSlots(unittest.TestCase):  # R8
    def setUp(self):
        import test_autoroute_escape_slots as fx
        self.fx = fx
        self.tmp = tempfile.mkdtemp(prefix='rules-')
        self.board = Path(self.tmp) / 'board.kicad_pcb'
        fx.write_board(self.board, fx.board())

    def planner(self, **over):
        from kicad_fusion.autoroute.escape_slots import Planner
        import copy
        cfg = copy.deepcopy(self.fx.CONFIG)
        cfg.update(over)
        return Planner(self.board, cfg)

    def test_a_config_looser_than_the_project_is_refused(self):
        self.planner()                                          # equal to the project: fine
        for over in (dict(clearance_mm=0.1), dict(trace_mm=0.1), dict(board_edge_clearance_mm=0.3),
                     dict(via={'drill_mm': 0.2, 'diameter_mm': 0.6, 'layers': ['F.Cu', 'B.Cu']})):
            with self.assertRaisesRegex(ValueError, 'looser than the project'):
                self.planner(**over)

    def test_the_land_clearance_must_be_stated(self):
        from kicad_fusion.autoroute.escape_slots import Planner
        import copy
        cfg = copy.deepcopy(self.fx.CONFIG)
        cfg.pop('land_clearance_mm')
        with self.assertRaisesRegex(ValueError, 'land_clearance_mm is required'):
            Planner(self.board, cfg)


class ProposeEscape(unittest.TestCase):  # R9
    def test_sizes_below_the_project_rules_are_refused(self):
        import test_autoroute_escape_slots as fx
        from kicad_fusion.review.board_revision import propose_escape
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / 'board.kicad_pcb'
            fx.write_board(board, fx.board())
            for kwargs in (dict(width=0.1), dict(drill=0.2), dict(diameter=0.5)):
                with self.assertRaisesRegex(ValueError, 'below the project rule'):
                    propose_escape(board, 'X1.1', 'F.Cu', **kwargs)



class NetClasses(unittest.TestCase):  # R3
    def project(self, settings, nets=('/SIG', '/PWR', '/BUS1', '/BUS2')):
        tmp = Path(tempfile.mkdtemp(prefix='classes-'))
        board = tmp / 'b.kicad_pcb'
        board.write_text('(kicad_pcb %s)' % ' '.join('(net %d "%s")' % (i + 1, n) for i, n in enumerate(nets)),
                         encoding='utf-8')
        classes = [{'name': 'Default', 'track_width': 0.2, 'clearance': 0.2, 'via_diameter': 0.6, 'via_drill': 0.3},
                   {'name': 'Wide', 'track_width': 0.5, 'clearance': 0.25, 'via_diameter': 0.8, 'via_drill': 0.4},
                   {'name': 'Bus', 'track_width': 0.3, 'clearance': 0.3}]
        doc = {'board': {'design_settings': {'rules': {'min_clearance': 0.2}}},
               'net_settings': dict({'classes': classes}, **settings)}
        board.with_suffix('.kicad_pro').write_text(json.dumps(doc), encoding='utf-8')
        return board

    def test_assignments_and_patterns_give_each_net_its_class(self):
        board = self.project({'netclass_assignments': {'/PWR': 'Wide'},
                              'netclass_patterns': [{'netclass': 'Bus', 'pattern': '/BUS*'}]})
        self.assertEqual(campaign.net_classes(board), {'/PWR': ['Wide'], '/BUS1': ['Bus'], '/BUS2': ['Bus']})
        rules = campaign.project_rules(board)
        profiles, class_of = campaign.class_profiles(board, rules)
        self.assertEqual(profiles[class_of['/PWR']].track_width, 0.5)
        self.assertEqual(profiles[class_of['/PWR']].via_drill, 0.4)
        self.assertEqual(profiles[class_of['/BUS1']].clearance, 0.3)
        self.assertNotIn('/SIG', class_of)                  # Default

    def test_several_classes_take_the_strictest_and_power_only_widens(self):
        board = self.project({'netclass_assignments': {'/PWR': ['Wide', 'Bus']}})
        rules = campaign.project_rules(board)
        profiles, class_of = campaign.class_profiles(board, rules, power={'/PWR', '/SIG'}, power_width_mm=0.4)
        wide_bus = profiles[class_of['/PWR']]
        self.assertEqual((wide_bus.track_width, wide_bus.clearance), (0.5, 0.3))   # 0.4 does not narrow 0.5
        self.assertEqual(profiles[class_of['/SIG']].track_width, 0.4)             # Default widened

    def test_an_undefined_class_is_refused_and_unassigned_classes_change_nothing(self):
        with self.assertRaisesRegex(AutorouteError, 'undefined netclass'):
            campaign.net_classes(self.project({'netclass_assignments': {'/PWR': 'Missing'}}))
        self.assertEqual(campaign.net_classes(self.project({})), {})


if __name__ == '__main__':
    unittest.main()

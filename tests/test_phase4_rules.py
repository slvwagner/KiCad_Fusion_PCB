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

    def test_neither_outline_nor_bounds_is_refused(self):
        self.fx.write_board(self.board, self.fx.board(outline=''))
        with self.assertRaisesRegex(ValueError, 'no Edge.Cuts outline and the config states no bounds'):
            self.planner()
        self.planner(bounds=[0, 0, 200, 200])                  # bounds say where the board is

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
    def project(self, settings, nets=('/SIG', '/PWR', '/BUS1', '/BUS2'), extra=()):
        tmp = Path(tempfile.mkdtemp(prefix='classes-'))
        board = tmp / 'b.kicad_pcb'
        board.write_text('(kicad_pcb %s)' % ' '.join('(net %d "%s")' % (i + 1, n) for i, n in enumerate(nets)),
                         encoding='utf-8')
        classes = [{'name': 'Default', 'track_width': 0.2, 'clearance': 0.2, 'via_diameter': 0.6, 'via_drill': 0.3},
                   {'name': 'Wide', 'track_width': 0.5, 'clearance': 0.25, 'via_diameter': 0.8, 'via_drill': 0.4},
                   {'name': 'Bus', 'track_width': 0.3, 'clearance': 0.3}] + list(extra)
        doc = {'board': {'design_settings': {'rules': {'min_clearance': 0.05}}},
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

    def test_a_class_keeps_its_own_values_and_default_only_fills_gaps(self):
        # KiCad's resolution: a 0.1 mm class stays 0.1 mm; Default fills what the class omits
        board = self.project({'netclass_assignments': {'/SIG': 'Fine', '/BUS1': 'Bus'}},
                             extra=[{'name': 'Fine', 'track_width': 0.1, 'clearance': 0.1}])
        rules = campaign.project_rules(board)
        profiles, class_of = campaign.class_profiles(board, rules)
        fine, bus = profiles[class_of['/SIG']], profiles[class_of['/BUS1']]
        self.assertEqual((fine.track_width, fine.clearance, fine.via_drill), (0.1, 0.1, 0.3))
        self.assertEqual((bus.track_width, bus.via_diameter), (0.3, 0.6))

    def test_disagreeing_classes_are_refused_and_power_only_widens(self):
        board = self.project({'netclass_assignments': {'/PWR': ['Wide', 'Bus']}})
        with self.assertRaisesRegex(AutorouteError, 'disagree on track_width'):
            campaign.class_profiles(board, campaign.project_rules(board))
        board = self.project({'netclass_assignments': {'/PWR': 'Wide'}})
        profiles, class_of = campaign.class_profiles(board, campaign.project_rules(board), power={'/PWR', '/SIG'},
                                                     power_width_mm=0.4)
        self.assertEqual(profiles[class_of['/PWR']].track_width, 0.5)   # 0.4 does not narrow 0.5
        self.assertEqual(profiles[class_of['/SIG']].track_width, 0.4)   # Default widened

    def test_class_names_cannot_collide(self):
        # classes A and B together must not share a profile with a single class named "A+B"
        board = self.project({'netclass_assignments': {'/BUS1': ['A', 'B'], '/BUS2': 'A+B'}},
                             extra=[{'name': 'A', 'track_width': 0.25}, {'name': 'B', 'clearance': 0.3},
                                    {'name': 'A+B', 'track_width': 0.45}])
        profiles, class_of = campaign.class_profiles(board, campaign.project_rules(board))
        self.assertNotEqual(class_of['/BUS1'], class_of['/BUS2'])
        self.assertEqual(profiles[class_of['/BUS1']].track_width, 0.25)
        self.assertEqual(profiles[class_of['/BUS2']].track_width, 0.45)

    def test_an_undefined_class_is_refused_and_unassigned_classes_change_nothing(self):
        with self.assertRaisesRegex(AutorouteError, 'undefined netclass'):
            campaign.net_classes(self.project({'netclass_assignments': {'/PWR': 'Missing'}}))
        self.assertEqual(campaign.net_classes(self.project({})), {})


class GlobalMinimaBoundEveryClass(unittest.TestCase):
    def test_a_class_below_the_global_minimum_is_raised(self):
        tmp = Path(tempfile.mkdtemp(prefix='minima-'))
        board = tmp / 'b.kicad_pcb'
        board.write_text('(kicad_pcb (net 1 "/FINE"))', encoding='utf-8')
        doc = {'board': {'design_settings': {'rules': {'min_clearance': 0.1, 'min_track_width': 0.15,
                                                       'min_through_hole_diameter': 0.3,
                                                       'min_via_annular_width': 0.15}}},
               'net_settings': {'classes': [{'name': 'Default', 'track_width': 0.1, 'clearance': 0.1,
                                             'via_diameter': 0.4, 'via_drill': 0.2}],
                                'netclass_assignments': {}}}
        board.with_suffix('.kicad_pro').write_text(json.dumps(doc), encoding='utf-8')
        profiles, _ = campaign.class_profiles(board, campaign.project_rules(board))
        d = profiles['Default']
        self.assertEqual((d.track_width, d.via_drill, d.via_diameter), (0.15, 0.3, 0.6))


class RuleProfileLabels(unittest.TestCase):  # R2
    def test_confirmed_means_at_or_above_a_published_fabricator_minimum(self):
        from kicad_fusion import rules as rule_module
        doc = json.loads(rule_module.PROFILES.read_text(encoding='utf-8'))
        for name, profile in doc['profiles'].items():
            for key in rule_module.RULE_KEYS:
                rule = profile['rules'][key]
                self.assertIn(rule['source'], ('fabricator', 'design', 'owner'), (name, key))
                published = rule['fabricator_min']
                expected = published is not None and rule['value'] >= published - 1e-9
                self.assertEqual(rule['confirmed'], expected, (name, key))
                if rule['source'] == 'fabricator':
                    self.assertEqual(rule['value'], published, (name, key))


class SynthesisRuleSource(unittest.TestCase):  # R1
    MODEL = {'track_width': 0.25, 'clearance': 0.2, 'via_drill': 0.4, 'via_diameter': 0.8}

    def test_without_a_profile_the_rules_are_the_tools_and_not_verified(self):
        from kicad_fusion.emit.kicad_pcb import synthesis_rules, TOOL_CHOSEN_RULES
        from kicad_fusion.fab.gate import rule_source_clause
        rules = synthesis_rules(dict(self.MODEL))
        self.assertEqual({k: rules[k] for k in TOOL_CHOSEN_RULES}, TOOL_CHOSEN_RULES)
        clause = rule_source_clause(None)
        self.assertEqual((clause['status'], clause['kind']), ('not_verified', 'hard'))

    def test_no_waiver_can_make_a_tool_chosen_rule_set_ready(self):
        from kicad_fusion.fab.gate import rule_source_clause, apply_waivers, verdict, EXIT_NOT_VERIFIED
        clause = rule_source_clause(None)
        waiver = {'clause': 'R1_rule_source', 'reason': 'prototype', 'authorized_by': 'someone', 'date': '2026-11-27'}
        self.assertEqual(apply_waivers([clause], [waiver]), [])
        _, code, ready = verdict([clause], [])
        self.assertEqual((code, ready), (EXIT_NOT_VERIFIED, False))
        self.assertIn('chosen by the synthesis tool', clause['reason'])

    def test_a_named_profile_is_written_and_a_board_routed_below_it_is_refused(self):
        from kicad_fusion.emit.kicad_pcb import synthesis_rules
        rules = synthesis_rules(dict(self.MODEL, rule_profile='high_bga'))
        self.assertEqual(rules['min_track_width'], 0.125)
        with self.assertRaisesRegex(ValueError, 'routed below rule profile'):
            synthesis_rules(dict(self.MODEL, track_width=0.1, rule_profile='high_bga'))

    def test_the_clause_passes_only_for_a_fully_confirmed_profile(self):
        from kicad_fusion.fab.gate import rule_source_clause
        self.assertEqual(rule_source_clause('high_bga')['status'], 'pass')
        clause = rule_source_clause('low_cost')
        self.assertEqual(clause['status'], 'not_verified')
        self.assertIn('min_through_hole_diameter', clause['detail']['unconfirmed'])

    def test_the_spec_accepts_only_a_known_profile(self):
        from kicad_fusion.ir import spec as spec_module
        import test_spec
        self.assertEqual(spec_module.parse_spec(test_spec.BASE + 'rule_profile: high_bga' + chr(10))['rule_profile'], 'high_bga')
        with self.assertRaisesRegex(spec_module.SpecError, 'rule_profile must name one of'):
            spec_module.parse_spec(test_spec.BASE + 'rule_profile: nonexistent' + chr(10))


if __name__ == '__main__':
    unittest.main()

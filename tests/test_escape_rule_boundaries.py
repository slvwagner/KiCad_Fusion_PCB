"""Escape planners respect explicit global minima and board material boundaries."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shapely.geometry import Point, LineString
from kicad_fusion.autoroute import campaign
from kicad_fusion.autoroute.escape_slots import Planner
from kicad_fusion.autoroute.rule_dimensions import effective_dimensions
from kicad_fusion.review.board_revision import propose_escape
from tests.test_autoroute_escape_slots import CONFIG, write_board, board


class EscapeBoundaries(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'board.kicad_pcb'
        write_board(self.path, board())
        self.config = copy.deepcopy(CONFIG)

    def rules(self, **values):
        path = self.path.with_suffix('.kicad_pro')
        doc = json.loads(path.read_text())
        doc['board']['design_settings']['rules'].update(values)
        path.write_text(json.dumps(doc))

    def test_global_minima_override_netclass_sizes_in_both_entry_points(self):
        for rule, value, kwargs in (
                ('min_track_width', .4, {'width': .2}),
                ('min_via_diameter', .8, {'diameter': .6}),
                ('min_through_hole_diameter', .4, {'drill': .3})):
            with self.subTest(rule=rule):
                write_board(self.path, board())
                self.rules(**{rule: value})
                with self.assertRaisesRegex(ValueError, 'looser than the project'):
                    Planner(self.path, self.config)
                with self.assertRaisesRegex(ValueError, 'below the project rule'):
                    propose_escape(self.path, 'X1.1', 'F.Cu', **kwargs)

    def test_defaults_are_raised_and_project_bytes_unchanged(self):
        self.rules(min_track_width=.4, min_through_hole_diameter=.5,
                   min_via_diameter=.7, min_via_annular_width=.2)
        path = self.path.with_suffix('.kicad_pro')
        before = path.read_bytes()
        result = effective_dimensions(self.path, campaign.project_rules(self.path))
        self.assertEqual((result['track_width'], result['via_drill'], result['via_diameter']),
                         (.4, .5, .9))
        self.config.update(trace_mm=.4, via={'drill_mm': .5, 'diameter_mm': .9,
                                           'layers': ['F.Cu', 'B.Cu']})
        Planner(self.path, self.config)
        with patch('kicad_fusion.autoroute.maze.BoardModel') as model:
            model.return_value.pads = []
            with self.assertRaisesRegex(ValueError, 'Escape pad absent'):
                propose_escape(self.path, 'X1.1', 'F.Cu')
            profile = model.call_args.args[1]['Default']
            self.assertEqual((profile.track_width, profile.via_drill, profile.via_diameter),
                             (.4, .5, .9))
        self.assertEqual(before, path.read_bytes())

    def test_enlarged_drill_must_keep_annular_width(self):
        self.rules(min_via_annular_width=.15)
        self.config['via']['drill_mm'] = .5
        with self.assertRaisesRegex(ValueError, 'annular width'):
            Planner(self.path, self.config)
        with self.assertRaisesRegex(ValueError, 'annular width'):
            propose_escape(self.path, 'X1.1', 'F.Cu', drill=.5, diameter=.6)

    def planner_with_outline(self, *shapes):
        self.path.write_text(board(*shapes, outline=''))   # these shapes are the whole outline
        return Planner(self.path, self.config)

    def test_cutouts_outside_and_crossing_are_rejected_material_is_accepted(self):
        planner = self.planner_with_outline(
            '(gr_rect (start 0 0) (end 20 20) (layer "Edge.Cuts"))',
            '(gr_rect (start 5 5) (end 15 15) (layer "Edge.Cuts"))')
        for point, rejected in ((Point(10, 10), True), (Point(25, 10), True),
                                (Point(2, 2), False)):
            labels = planner.candidate_legal({'layer': 'F.Cu'}, point.buffer(.3), point, 'SIG')
            self.assertEqual('outside board material' in labels, rejected)
        crossing = LineString([(2, 10), (18, 10)]).buffer(.1)
        self.assertIn('outside board material', planner.candidate_legal(
            {'layer': 'F.Cu'}, crossing, Point(18, 10), 'SIG'))

    def test_circle_and_separate_board_regions(self):
        planner = self.planner_with_outline(
            '(gr_circle (center 0 0) (end 4 0) (layer "Edge.Cuts"))',
            '(gr_rect (start 10 10) (end 20 20) (layer "Edge.Cuts"))')
        self.assertTrue(planner.board_material.covers(Point(0, 0).buffer(.3)))
        self.assertTrue(planner.board_material.covers(Point(15, 15).buffer(.3)))
        self.assertFalse(planner.board_material.covers(Point(7, 7)))

    def test_open_outline_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'closed board material'):
            self.planner_with_outline('(gr_line (start 0 0) (end 20 0) (layer "Edge.Cuts"))')

"""Curved edge clearance and DSN settings retain their geometric/structural bounds."""
import math
import tempfile
import unittest
from pathlib import Path

from shapely.geometry import Point

from kicad_fusion.autoroute import AutorouteError, campaign, maze
from kicad_fusion.autoroute.escape_slots import Planner
from kicad_fusion.ir.sexpr import parse, child
from tests.test_autoroute_escape_slots import CONFIG, board, write_board


CIRCLE = '(gr_circle (center 0 0) (end 10 0) (layer "Edge.Cuts"))'
OUTER = '(gr_rect (start -20 -20) (end 20 20) (layer "Edge.Cuts"))'


class CurveClearance(unittest.TestCase):
    def test_circle_chords_bound_radial_error_and_close_exactly(self):
        for radius in (.5, 10, 100):
            segments = maze._edge_segments('gr_circle', parse(
                f'(gr_circle (center 0 0) (end {radius} 0))'))
            self.assertEqual(segments[0][0], segments[-1][1])
            for a, b in segments:
                error = radius - math.hypot((a[0]+b[0])/2, (a[1]+b[1])/2)
                self.assertLessEqual(error, maze.ARC_TOLERANCE_MM + 1e-12)

    def test_via_clearance_includes_curve_error(self):
        profile = maze.Profile(track_width=.2, clearance=.2, hole_clearance=.2,
                               drill_clearance=.2, via_drill=.3, via_diameter=.6,
                               edge_clearance=.2)
        model = maze.BoardModel(parse(board(CIRCLE, outline=OUTER)), {'Default': profile})
        angle = math.pi / maze._curve_steps(10, 2 * math.pi)
        for radius, allowed in ((10.48, False), (10.4996, False), (10.51, True)):
            self.assertEqual(model.via_clear('SIG', radius*math.cos(angle),
                                            radius*math.sin(angle)), allowed)
        flat = maze.BoardModel(parse(board(outline=OUTER)), {'Default': profile})
        self.assertEqual(flat._outline_margin(), .2)

    def test_escape_clearance_includes_curve_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'board.kicad_pcb'
            write_board(path, board(CIRCLE, outline=OUTER))
            planner = Planner(path, CONFIG)
            angle = math.pi / maze._curve_steps(10, 2 * math.pi)
            for radius, rejected in ((10.7996, True), (10.81, False)):
                point = Point(radius*math.cos(angle), radius*math.sin(angle))
                labels = planner.candidate_legal({'layer': 'F.Cu'},
                                                point.buffer(.3, resolution=512), point, 'SIG')
                self.assertEqual('board-edge clearance (outline)' in labels, rejected)


class DsnSettings(unittest.TestCase):
    def rewrite(self, source, layers):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'board.dsn'
            path.write_text(source)
            try:
                campaign.add_autoroute_settings(path, {'layers': layers})
            except AutorouteError:
                self.assertEqual(path.read_text(), source)
                raise
            return path.read_text()

    def test_compact_dsn_keeps_settings_inside_structure(self):
        result = self.rewrite('(pcb test (structure (layer F.Cu (type signal)) '
                              '(boundary (rect pcb 0 0 100 100))))', {'top': 'horizontal'})
        structure = child(parse(result), 'structure')
        self.assertIsNotNone(child(structure, 'autoroute_settings'))
        self.assertLess(result.index('(layer F.Cu'), result.index('(autoroute_settings'))
        self.assertLess(result.index('(autoroute_settings'), result.index('(boundary'))

    def test_no_declared_layer_is_refused_without_changing_file(self):
        with self.assertRaisesRegex(AutorouteError, 'declares no layer'):
            self.rewrite('(pcb test (structure (boundary (rect pcb 0 0 100 100))))',
                         {'top': 'horizontal'})

    def test_layer_names_with_spaces_and_property_order(self):
        result = self.rewrite('(pcb test (structure (layer "Inner signal" '
                              '(property (index 1)) (type signal)) '
                              '(boundary (rect pcb 0 0 100 100))))',
                              {'Inner signal': 'vertical'})
        settings = child(child(parse(result), 'structure'), 'autoroute_settings')
        self.assertEqual(child(settings, 'layer_rule')[1], 'Inner signal')
        with self.assertRaisesRegex(AutorouteError, 'declares no layer'):
            self.rewrite('(pcb test (structure (layer F.Cu (property (index 0)) '
                         '(type signal)) (boundary (rect pcb 0 0 100 100))))',
                         {'bottom': 'horizontal'})

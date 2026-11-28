"""STEP placement: each part's offset is measured, one rigid frame offset of the whole board is
allowed (every part must agree), and a part off by anything else is refused. Synthetic data."""
import inspect
import unittest
import tempfile
from pathlib import Path

from kicad_fusion.review import step3d


class StepFrame(unittest.TestCase):
    def test_the_raw_offset_of_a_placement_is_reported(self):
        part = {'position': [10.0, 20.0], 'rotation': 0, 'side': 'top'}
        matrix = [[1, 0, 0, 15.0], [0, 1, 0, -18.0], [0, 0, 1, 0]]
        error = step3d.placement_error(part, matrix)
        self.assertEqual(error['delta_step_mm'], [5.0, 2.0])
        self.assertEqual(error['rotation'], 0)

    def frame(self, slab, deltas, outline=None):
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp)/'board.kicad_pcb'
            board.write_text('(kicad_pcb ' + (outline if outline is not None else
                '(gr_rect (start 0 0) (end 100 80) (stroke (width 2)) (layer "Edge.Cuts"))') + ')')
            return step3d.verified_frame_offset(board, slab, deltas)

    def test_board_and_components_shift_together(self):
        self.assertEqual(self.frame([5,-78,0,105,2,1.5], {'R1':[5,2], 'R2':[5,2]}), [5,2])

    def test_components_cannot_define_the_board_frame(self):
        for deltas in ({'R1':[10,0], 'R2':[10,0]}, {'R1':[10,0]}, {'R1':[0,0], 'R2':[1,0]}):
            with self.subTest(deltas=deltas), self.assertRaisesRegex(ValueError, 'board frame'):
                self.frame([0,-80,0,100,0,1.5], deltas)

    def test_changed_board_size_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'extents differ'):
            self.frame([0,-80,0,101,0,1.5], {'R1':[0,0]})

    def test_missing_or_unsupported_edges_are_refused(self):
        for outline in ('', '(gr_curve (layer "Edge.Cuts"))'):
            with self.subTest(outline=outline), self.assertRaises(ValueError):
                self.frame([0,-80,0,100,0,1.5], {}, outline)

    def test_curved_footprint_outline_uses_arc_extrema_and_no_stroke(self):
        # Semicircle passes the x=10 extremum between its defining points.
        outline = '(footprint "P" (at 5 8) (fp_arc (start 7.071067812 -7.071067812) (mid 7.071067812 7.071067812) (end -7.071067812 7.071067812) (stroke (width 2)) (layer "Edge.Cuts")))'
        self.assertEqual(self.frame([-2.071067812,-18,0,15,-0.928932188,1.5], {}, outline), [0,0])

    def test_an_importer_named_part_matches_only_its_own_package(self):
        source = inspect.getsource(step3d.inspect_and_export)
        self.assertIn("product==parts['UNK'+ref]['family'].split(':')[-1]", source)

    def test_the_slab_is_compared_with_the_kicad_board_body(self):
        self.assertIn('engine_outer_allowance_mm', inspect.getsource(step3d.inspect_and_export))


if __name__ == '__main__':
    unittest.main()

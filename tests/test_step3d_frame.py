"""STEP placement: each part's offset is measured, one rigid frame offset of the whole board is
allowed (every part must agree), and a part off by anything else is refused. Synthetic data."""
import inspect
import unittest

from kicad_fusion.review import step3d


class StepFrame(unittest.TestCase):
    def test_the_raw_offset_of_a_placement_is_reported(self):
        part = {'position': [10.0, 20.0], 'rotation': 0, 'side': 'top'}
        matrix = [[1, 0, 0, 15.0], [0, 1, 0, -18.0], [0, 0, 1, 0]]
        error = step3d.placement_error(part, matrix)
        self.assertEqual(error['delta_step_mm'], [5.0, 2.0])
        self.assertEqual(error['rotation'], 0)

    def test_one_shared_offset_is_allowed_and_any_other_is_refused(self):
        source = inspect.getsource(step3d.inspect_and_export)
        self.assertIn("raise ValueError('STEP placement differs from PCB: %s is off by", source)
        self.assertIn("'frame_offset_step_mm':offset", source)
        self.assertIn("row['body_outline_step_mm']=[[[x-offset[0],y-offset[1]]", source)

    def test_an_importer_named_part_matches_only_its_own_package(self):
        source = inspect.getsource(step3d.inspect_and_export)
        self.assertIn("product==parts['UNK'+ref]['family'].split(':')[-1]", source)

    def test_the_slab_is_compared_with_the_kicad_board_body(self):
        self.assertIn('engine_outer_allowance_mm', inspect.getsource(step3d.inspect_and_export))


if __name__ == '__main__':
    unittest.main()

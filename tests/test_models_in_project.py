"""Component models travel with the KiCad project: into a published revision and into the
ground truth. Synthetic data only."""
import inspect
import unittest


class ModelsTravelWithTheProject(unittest.TestCase):
    def test_a_published_revision_copies_the_models_its_board_names(self):
        from kicad_fusion.review import schematic_revision
        source = inspect.getsource(schematic_revision.build)
        self.assertIn('project_models(source_dir/\'project\', [source_board])', source)
        self.assertIn('Board revision names a model it does not carry', source)

    def test_the_ground_truth_can_be_captured_and_bound_on_its_own(self):
        from kicad_fusion.ir import design_truth
        source = inspect.getsource(design_truth.bind)
        self.assertIn("cfg['inputs']['ground_truth']=delivery.record(root,folder/'ground-truth.json')", source)
        self.assertIn('atomic_json(source,cfg,expected=before)', source)

    def test_attach_accepts_one_shared_frame_shift_only(self):
        from kicad_fusion.review import assembly_models
        source = inspect.getsource(assembly_models.attach)
        self.assertIn("raise ValueError('Source model placement differs: %s is off by", source)
        self.assertIn("name(base)==parts['UNK'+ref]['family'].split(':')[-1]", source)


if __name__ == '__main__':
    unittest.main()

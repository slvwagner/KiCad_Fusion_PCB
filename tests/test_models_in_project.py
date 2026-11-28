"""Component models travel with the KiCad project: into a published revision and into the
ground truth. Synthetic data only."""
import inspect
import json
from unittest.mock import patch
import unittest
import tempfile
from pathlib import Path
from kicad_fusion.review import schematic_revision as revision


class ModelsTravelWithTheProject(unittest.TestCase):
    def copy_case(self, changed=False, missing_hash=False, baseline=False):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); src=root/'source'; dst=root/'output'; base=root/'baseline'
            (src/'models').mkdir(parents=True); dst.mkdir(); base.mkdir()
            board=src/'board.kicad_pcb'
            board.write_text('(kicad_pcb (footprint "P" (model "${KIPRJMOD}/models/p.step")))')
            model=src/'models/p.step'; model.write_bytes(b'original')
            expected=revision.sha(model)
            report={'models':{'models':[] if missing_hash else [{'path':'models/p.step','sha256':expected}]}}
            pins={str(base/'models/p.step'):expected} if baseline else {}
            if changed:model.write_bytes(b'changed after report')
            revision.copy_revision_models(src,dst,board,report,base,pins)
            self.assertEqual((dst/'models/p.step').read_bytes(),b'original')
            self.assertEqual(pins[str(model)],expected)
            self.assertEqual(pins[str(dst/'models/p.step')],expected)
            # Later source/output edits can be detected by the build's pin recheck.
            for path in (model,dst/'models/p.step'):
                path.write_bytes(b'changed during build')
                self.assertNotEqual(revision.sha(path),pins[str(path)])

    def test_models_are_copied_and_both_paths_remain_hash_bound(self):
        self.copy_case()

    def test_changed_model_is_refused(self):
        with self.assertRaisesRegex(ValueError,'changed after its report'):
            self.copy_case(changed=True)

    def test_new_model_without_a_pin_is_refused(self):
        with self.assertRaisesRegex(ValueError,'no recorded hash'):
            self.copy_case(missing_hash=True)

    def test_legacy_revision_can_retain_a_model_pinned_by_baseline(self):
        self.copy_case(missing_hash=True,baseline=True)
        with self.assertRaisesRegex(ValueError,'changed after its report'):
            self.copy_case(missing_hash=True,baseline=True,changed=True)

    def test_revision_build_rejects_model_changed_after_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);base=root/'baseline/project';base.mkdir(parents=True)
            for name,data in [('x.kicad_pcb','(kicad_pcb)'),('x.kicad_sch','(kicad_sch)'),('x.kicad_pro','{}')]:
                (base/name).write_text(data)
            record=lambda p:dict(path=p.relative_to(root).as_posix(),sha256=revision.sha(p))
            source=root/'review-source.json'
            source.write_text(json.dumps({'inputs':{'board':record(base/'x.kicad_pcb'),'schematic':record(base/'x.kicad_sch')}}))
            revised=root/'revised';project=revised/'project';(project/'models').mkdir(parents=True)
            board=project/'x.kicad_pcb'
            board.write_text('(kicad_pcb (footprint "P" (model "${KIPRJMOD}/models/p.step")))')
            model=project/'models/p.step';model.write_bytes(b'original')
            report=dict(input_revision=str(base.parent),board_sha256=revision.sha(board),
                        models={'models':[dict(path='models/p.step',sha256=revision.sha(model))]})
            (revised/'board-revision-report.json').write_text(json.dumps(report))
            model.write_bytes(b'changed')
            recipe=root/'recipe.json'
            recipe.write_text(json.dumps(dict(source=record(source),expected_version='test',board_from_revision='revised')))
            with patch.object(revision.env,'kicad_version',return_value='test'), patch.object(revision,'_run') as native:
                with self.assertRaisesRegex(ValueError,'changed after its report'):
                    revision.build(root,recipe,'output')
                native.assert_not_called()
            self.assertFalse((root/'output/project/models/p.step').exists())

    def test_the_ground_truth_can_be_captured_and_bound_on_its_own(self):
        from kicad_fusion.ir import design_truth
        source = inspect.getsource(design_truth.bind)
        self.assertIn("cfg['inputs']['ground_truth']=delivery.record(root,folder/'ground-truth.json')", source)
        self.assertIn('atomic_json(source,cfg,expected=before)', source)

    def test_attach_accepts_one_shared_frame_shift_only(self):
        from kicad_fusion.review import assembly_models
        source = inspect.getsource(assembly_models.attach)
        self.assertIn("shared=verified_frame_offset(board_path, slabs[0], deltas)", source)
        self.assertIn("name(base)==parts['UNK'+ref]['family'].split(':')[-1]", source)


if __name__ == '__main__':
    unittest.main()

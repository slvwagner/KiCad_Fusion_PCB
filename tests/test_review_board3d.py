"""Unit tests for review.board3d's measurable producers.

Only the KiCad-free pieces: the feature measurement and the derive-side
row/sidecar emission; the engine export itself is exercised on the bench.
"""

import unittest
from unittest.mock import patch
import json
import shutil
from pathlib import Path
import tempfile

from kicad_fusion.ir.sexpr import parse, children, child
from kicad_fusion.review.board3d import derive, features_from_board, build, to_glb, sha

BOARD_TEXT = '''(kicad_pcb (version 20241229) (generator "test")
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
  (footprint "MOUNT" (layer "F.Cu") (at 40 -8)
    (property "Reference" "H1" (at 0 0 0))
    (pad "1" thru_hole circle (at 1.5 0.5) (size 4.5 4.5) (drill 2.7)
      (layers "*.Cu" "*.Mask")))
  (footprint "MOUNT_OVAL" (layer "F.Cu") (at 60 -8)
    (property "Reference" "H2" (at 0 0 0))
    (pad "1" thru_hole oval (at 0 0) (size 4 5) (drill oval 2.5 3.5)
      (layers "*.Cu" "*.Mask")))
  (footprint "FID" (layer "F.Cu") (at 100 -20)
    (property "Reference" "FID1" (at 0 0 0))
    (pad "1" smd custom (at 1 2) (size 1 1)
      (layers "F.Cu"))
    (attr fiducial))
  (footprint "SMD" (layer "F.Cu") (at 120 -20)
    (property "Reference" "C1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu")))
)'''


class FeatureMeasureTest(unittest.TestCase):
    def test_native_coordinate_frame_keeps_board_y_sign(self):
        self.assertEqual(to_glb([12,-7]),[.012,0,-.007])

    def test_build_does_not_reflect_asymmetric_exported_geometry(self):
        from tests.test_review_derived3d import MirrorGlZTest
        from kicad_fusion.review.glb_optimize import read,signature
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);board=root/'board.kicad_pcb';board.write_text(BOARD_TEXT)
            (root/'review-source.json').write_text(json.dumps({'inputs':{'board':{'path':board.name,'sha256':sha(board)}}}))
            original=root/'native.glb';MirrorGlZTest().build_glb(original)
            from kicad_fusion.review.derived3d import _write_glb
            fixture,binary=read(original);fixture['materials']=[];_write_glb(original,fixture,binary)
            def enhance(source,target,features):
                shutil.copyfile(source,target);return {}
            with patch('kicad_fusion.review.board3d.export_model',side_effect=lambda board,out:shutil.copyfile(original,out)), \
                 patch('kicad_fusion.review.board3d.enhance',side_effect=enhance), \
                 patch('kicad_fusion.review.board3d.env.kicad_version',return_value='test'):
                record=build(root)
            before,data=read(original);after,result=read(root/record['model']['path'])
            self.assertEqual(signature(before,data,before['meshes'][0]),signature(after,result,after['meshes'][0]))
            self.assertEqual(before['nodes'],after['nodes'])
            self.assertEqual(record['features']['mirrored_accessors'],0)
            self.assertEqual(record['rows'][0]['footprint_pivot_glb'],[.04,0,-.008])

    def test_reference_model_does_not_replace_same_family_sibling(self):
        text='''(kicad_pcb (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
          (footprint "SHARED" (layer "F.Cu") (at 1 1)
            (property "Reference" "J1") (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu")))
          (footprint "SHARED" (layer "F.Cu") (at 5 1)
            (property "Reference" "J2") (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu"))))'''
        with tempfile.TemporaryDirectory() as tmp:
            board=Path(tmp)/'board.kicad_pcb';out=Path(tmp)/'derived.kicad_pcb';board.write_text(text)
            mapping={ref:(model,[0,0,0],[0,0,0],[1,1,1]) for ref,model in (('@J1','first.step'),('@J2','second.step'))}
            derive(board,mapping,out)
            models=[str(child(fp,'model')[1]) for fp in children(parse(out.read_text()),'footprint')]
            self.assertEqual(models,['first.step','second.step'])

    def setUp(self):
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / 'b.kicad_pcb'
            board.write_text(BOARD_TEXT, encoding='utf-8')
            self.features = features_from_board(board)

    def test_mount_hole_placed_at_absolute_pad_position(self):
        holes = self.features['mounting_holes']
        self.assertEqual(len(holes), 1)
        # fp at (40,-8) + pad at (1.5,0.5), placed (theta 0)
        self.assertEqual(holes[0]['x_mm'], 41.5)
        self.assertEqual(holes[0]['z_mm'], -7.5)
        self.assertEqual(holes[0]['diameter_mm'], 2.7)

    def test_oval_drill_refused(self):
        # H2's (drill oval ...) cannot match a ring cutout: refused, not guessed
        self.assertEqual(len(self.features['mounting_holes']), 1)

    def test_fiducial_measured_from_copper_pad(self):
        fids = self.features['fiducials']
        self.assertEqual(len(fids), 1)
        self.assertEqual(fids[0]['reference'], 'FID1')
        self.assertEqual(fids[0]['side'], 'top')
        self.assertEqual(fids[0]['copper_diameter_mm'], 1.0)
        self.assertEqual(fids[0]['x_mm'], 101.0)
        self.assertEqual(fids[0]['z_mm'], -18.0)

    def test_plain_smd_pad_is_neither(self):
        # C1's SMD pad belongs to no fiducial footprint: both lists exclude it
        self.assertEqual(len(self.features['fiducials']), 1)
        self.assertEqual(len(self.features['mounting_holes']), 1)

    def test_catalogued_fiducial_can_be_identified_by_its_preserved_value(self):
        text=BOARD_TEXT.replace('(footprint "FID"', '(footprint "ProjectFootprints:FP_opaque" (property "Value" "FID")')
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'board.kicad_pcb';path.write_text(text)
            self.assertEqual(len(features_from_board(path)['fiducials']),1)

    def test_all_mounting_drills_in_one_footprint_are_measured(self):
        text=BOARD_TEXT.replace('(footprint "MOUNT"', '(footprint "MOUNT" (pad "" np_thru_hole circle (at -2 0) (size 3 3) (drill 3) (layers "*.Cu" "*.Mask"))')
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'board.kicad_pcb';path.write_text(text)
            self.assertEqual(len(features_from_board(path)['mounting_holes']),2)

    def test_mounting_holes_are_known_by_their_footprint_not_their_size(self):
        extra = ('''  (footprint "SMALL_MOUNT" (layer "F.Cu") (at 10 10)
    (property "Reference" "H3" (at 0 0 0))
    (pad "1" thru_hole circle (at 0 0) (size 3 3) (drill 1.6) (layers "*.Cu" "*.Mask") (net 1 "GND"))
    (pad "1" thru_hole circle (at 1.2 0) (size 0.6 0.6) (drill 0.3) (layers "*.Cu" "*.Mask") (net 1 "GND")))
  (footprint "CONN" (layer "F.Cu") (at 30 10)
    (property "Reference" "J1" (at 0 0 0))
    (pad "1" thru_hole circle (at 0 0) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask"))
    (pad "2" thru_hole circle (at 2.54 0) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask"))
    (pad "" np_thru_hole circle (at 1.27 2) (size 2.2 2.2) (drill 2.2) (layers "*.Cu" "*.Mask")))
)''')
        text = BOARD_TEXT.rstrip()[:-1] + extra
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'board.kicad_pcb'; path.write_text(text)
            holes = {(h['x_mm'], h['diameter_mm']) for h in features_from_board(path)['mounting_holes']}
        self.assertEqual(holes, {(41.5, 2.7), (10.0, 1.6)})   # the M1.6 hole counts, the via ring and the peg do not


class DeriveRowEmissionTest(unittest.TestCase):
    """derive() emits the families/sidecar rows: occurrence suffixes for the
    same-named references, and no model for unmapped footprints."""

    def test_occurrence_suffix_and_unmapped(self):
        board_text = '''(kicad_pcb (version 20241229) (generator "test")
  (layers (0 "F.Cu" signal) (1 "B.Cu") (44 "Edge.Cuts" user))
  (footprint "CONN" (layer "F.Cu") (at 10 -10)
    (property "Reference" "J1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu")))
  (footprint "CONN" (layer "F.Cu") (at 20 -10)
    (property "Reference" "J1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu")))
  (footprint "SMD" (layer "F.Cu") (at 30 -10)
    (property "Reference" "C1" (at 0 0 0)))
  (gr_line (start 0 0) (end 40 0) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))
  (gr_line (start 40 0) (end 40 -20) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))
  (gr_line (start 40 -20) (end 0 -20) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))
  (gr_line (start 0 -20) (end 0 0) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))
)'''
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / 'b.kicad_pcb'
            board.write_text(board_text, encoding='utf-8')
            mapping = {'CONN': ('C:/nowhere/model.step', [0, 0, 0], [0, 0, 0], [1, 1, 1])}
            derived = Path(tmp) / 'd.kicad_pcb'
            families, pivots, origins, counts = derive(board, mapping, derived)
        self.assertEqual(families, {'J1': 'CONN', 'J1_1': 'CONN'})
        self.assertEqual(sorted(pivots), ['J1', 'J1_1'])
        self.assertEqual(counts['placed'], 2)
        self.assertEqual(counts['total'], 3)


if __name__ == '__main__':
    unittest.main()

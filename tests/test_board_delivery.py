"""Saved-board review must preserve model assignments and translated body selection."""
import copy
import hashlib
from pathlib import Path
import tempfile
import unittest
from kicad_fusion.review.assembly_models import inventory
from kicad_fusion.review.board_delivery import carry_body_outlines


class SavedBoardReviewTests(unittest.TestCase):
    def test_outline_translation_uses_step_y_up(self):
        old=dict(reference='J1',family='Connector',side='bottom',position=[1,2],rotation=90,
            body_outline_step_mm=[[[0,-1],[2,-1],[2,-3],[0,-3]]],body_outline_source='measured')
        row=dict(reference='J1',family='Connector',side='B',position=[11,22],rotation=90)
        carry_body_outlines(row,old,[10,20])
        self.assertEqual(row['body_outline_step_mm'][0],[[10,-21],[12,-21],[12,-23],[10,-23]])
        changed=copy.deepcopy(row);changed.pop('body_outline_step_mm');changed['rotation']=0
        carry_body_outlines(changed,old,[10,20]);self.assertNotIn('body_outline_step_mm',changed)

    def test_inventory_preserves_saved_model_and_board_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'models').mkdir();model=root/'models/part.step';model.write_bytes(b'fixture')
            board=root/'board.kicad_pcb';board.write_text('''(kicad_pcb (general (thickness 1.6))
              (footprint "Package" (layer "F.Cu") (at 10 20)
                (property "Reference" "U1") (model "${KIPRJMOD}/models/part.step"
                  (offset (xyz 0 0 .1)) (rotate (xyz 0 0 90)) (scale (xyz 1 1 1)))))''')
            before=board.read_bytes();report=inventory(board)
            self.assertEqual(before,board.read_bytes())
            self.assertEqual(report['missing_models'],[])
            self.assertEqual(report['models'][0]['sha256'],hashlib.sha256(b'fixture').hexdigest())
            self.assertEqual(report['models'][0]['transform']['offset'],[0,0,.1])
            model.unlink()
            with self.assertRaisesRegex(ValueError,'Saved model missing'):inventory(board)


if __name__=='__main__':unittest.main()

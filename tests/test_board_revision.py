"""Placement proposals must stay inside the board and clear retained copper."""
import json
from pathlib import Path
import tempfile
import unittest

from kicad_fusion.review.board_revision import propose_passives


class BoardRevisionTests(unittest.TestCase):
    def test_outside_outline_is_not_free_space(self):
        board='''(kicad_pcb (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
          (gr_line (start 0 0) (end 10 0) (layer "Edge.Cuts"))
          (gr_line (start 10 0) (end 10 10) (layer "Edge.Cuts"))
          (gr_line (start 10 10) (end 0 10) (layer "Edge.Cuts"))
          (gr_line (start 0 10) (end 0 0) (layer "Edge.Cuts")))'''
        rules={'board':{'design_settings':{'rules':{'min_clearance':0.2,'min_copper_edge_clearance':0.5}}},
               'net_settings':{'classes':[{'name':'Default','track_width':0.2,'clearance':0.2,'via_diameter':0.8,'via_drill':0.35}]}}
        request=dict(anchor=[5,12],radius=0.5,step=0.5,pad_size=[0.5,0.5],pad_spacing=1,body_size=[2.0,1.2],nets=['V','GND'])
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'board.kicad_pcb';path.write_text(board)
            path.with_suffix('.kicad_pro').write_text(json.dumps(rules))
            with self.assertRaisesRegex(ValueError,'No conservative placement'):
                propose_passives(path,{'C1':request},[])
            request['anchor']=[5,5]
            result=propose_passives(path,{'C1':request},[])['C1']
            self.assertTrue(0<result['x']<10 and 0<result['y']<10)
            del request['body_size']
            with self.assertRaisesRegex(ValueError,'body_size'):
                propose_passives(path,{'C1':request},[])
            request['body_size']=[2.0,1.2]
            blocker=[result['x']-1.5,result['y']-0.7,result['x']+1.5,result['y']+0.7]
            moved=propose_passives(path,{'C1':dict(request,radius=3)},[blocker])['C1']
            self.assertNotEqual((moved['x'],moved['y']),(result['x'],result['y']))


if __name__=='__main__':unittest.main()

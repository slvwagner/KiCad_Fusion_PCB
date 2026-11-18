"""STEP review frame conversion must preserve instances, triangles and source identity."""
import math
import struct
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from kicad_fusion.review import step3d
from kicad_fusion.review.derived3d import _write_glb
from kicad_fusion.review.glb_optimize import read,arrays
from tests import test_review_derived3d as glb_fixture


class StepReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.source=self.root/'in.glb';self.target=self.root/'out.glb'
        glb_fixture.MirrorGlZTest().build_glb(self.source)

    def test_nested_instances_and_shared_geometry_survive_frame_reflection(self):
        doc,raw=read(self.source)
        doc['nodes'][0]['name']='Package:R1'
        doc['nodes'] += [{'name':'Assembly','translation':[1,2,3],'children':[0,2]},
                         {'name':'Board:1','mesh':0,'translation':[5,6,7]}]
        doc['scenes']=[{'nodes':[1]}];_write_glb(self.source,doc,raw)
        self.assertEqual(step3d.prepare_glb(self.source,self.target,{'Package:R1':'R1'},'Board:1'),['R1'])
        result,binary=read(self.target)
        self.assertEqual(result['nodes'][2]['extras']['reviewRole'],'substrate')
        index=arrays(result,binary,2)[1];self.assertEqual(struct.unpack('<3I',index),(1,0,2))
        normal=struct.unpack('<9f',arrays(result,binary,1)[1]);self.assertEqual(normal[2],1.)
        bounds=step3d.glb_component_bounds(self.target,{'R1'})['R1']
        for a,b in zip(bounds,[11.001,2,-7.998,31.001,2,2.002]):self.assertAlmostEqual(a,b,places=5)
        self.assertEqual(result['nodes'][-1]['children'],[0,2])

    def test_duplicate_occurrences_refuse(self):
        doc,raw=read(self.source);doc['nodes'][0]['name']='Package:R1'
        doc['nodes']+=[dict(doc['nodes'][0]),{'children':[0,1]}];doc['scenes']=[{'nodes':[2]}]
        _write_glb(self.source,doc,raw)
        with self.assertRaisesRegex(ValueError,'Duplicate'):
            step3d.prepare_glb(self.source,self.target,{'Package:R1':'R1'},'Board')

    def test_placement_checks_rotated_bottom_frame_and_rejects_reflection_error(self):
        c=math.sqrt(.5);part={'rotation':45,'position':[12,9],'side':'bottom'}
        matrix=[[c,c,0,12],[c,-c,0,-9],[0,0,-1,-.2]]
        self.assertLess(step3d.placement_error(part,matrix)['rotation'],1e-12)
        matrix[1][3]=9;self.assertEqual(step3d.placement_error(part,matrix)['origin_mm'],18)
        matrix[2][2]=1;self.assertEqual(step3d.placement_error(part,matrix)['rotation'],2)

    def test_duplicate_board_references_refuse(self):
        board=self.root/'board.kicad_pcb'
        fp='(footprint "R" (layer "F.Cu") (at 1 2) (property "Reference" "R1"))'
        board.write_text('(kicad_pcb '+fp+fp+')')
        with self.assertRaisesRegex(ValueError,'unique'):step3d.board_parts(board)

    def test_cli_keeps_findings_and_unverified_exit_codes(self):
        for status,code in [('passed',0),('findings',5),('not_verified',6)]:
            with self.subTest(status=status), patch('sys.argv',['step3d','--root',str(self.root),'--step','input.step','--out','new']), patch.object(step3d,'build',return_value={'status':status,'coverage':{},'model':{'note':''}}), patch('builtins.print'):
                self.assertEqual(step3d.main(),code)


if __name__=='__main__':unittest.main()

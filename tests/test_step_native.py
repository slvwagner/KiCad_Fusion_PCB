"""Optional engine/OCP integration on a synthetic board with a real cutout."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from kicad_fusion import env
from kicad_fusion.fab import step


@unittest.skipUnless(os.environ.get('KFR_KICAD_ROOT') and os.environ.get('KFR_OCP_BINDINGS'),
                     'set KFR_KICAD_ROOT and KFR_OCP_BINDINGS for native STEP verification')
class NativeStepTest(unittest.TestCase):
    def test_export_readback_and_closed_cutout_negative_control(self):
        sys.path.insert(0, os.environ['KFR_OCP_BINDINGS'])
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            writer = STEPControl_Writer()
            writer.Transfer(BRepPrimAPI_MakeBox(4, 2, 1).Shape(), STEPControl_AsIs)
            self.assertEqual(int(writer.Write(str(root / 'body.step'))), 1)
            code = '''import pcbnew as p, sys
from pathlib import Path
root=Path(sys.argv[1]); b=p.BOARD()
def v(x,y): return p.VECTOR2I(p.FromMM(x),p.FromMM(y))
for points in ([(0,0),(20,0),(20,10),(0,10)], [(2,2),(4,2),(4,4),(2,4)]):
 for a,z in zip(points,points[1:]+points[:1]):
  edge=p.PCB_SHAPE(); edge.SetShape(p.SHAPE_T_SEGMENT); edge.SetLayer(p.Edge_Cuts)
  edge.SetStart(v(*a)); edge.SetEnd(v(*z)); edge.SetWidth(p.FromMM(.05)); b.Add(edge)
fp=p.FOOTPRINT(b); fp.SetReference('U1'); fp.SetPosition(v(10,5))
model=p.FP_3DMODEL(); model.m_Filename=str(root/'body.step'); fp.Models().push_back(model); b.Add(fp)
p.SaveBoard(str(root/'board.kicad_pcb'),b)
'''
            run = env.run_hidden([str(env.kicad_python()), '-c', code, str(root)],
                                 kicad_config_home=root / 'config', timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)
            # STEP uses a right-handed XY frame: KiCad's downward Y is negated.
            expected = dict(component_references=['U1'], board_bounds_xy_mm=[0,-10,20,0],
                            board_cutout_probe_points_mm=[[3,-3]])
            path = root / 'expected.json'
            path.write_text(json.dumps(expected))
            proof = step.export(root/'board.kicad_pcb', path, root/'export', expected_version='10.0.6')
            self.assertTrue(proof['passed'])
            self.assertEqual(proof['readback']['open_cutouts_checked'], 1)
            with self.assertRaisesRegex(step.StepMismatch, 'cutout is closed'):
                step.inspect(root/'export/assembly.step', dict(expected, board_cutout_probe_points_mm=[[8,-3]]))
            with self.assertRaises(step.StepMismatch):
                step.inspect(root/'export/assembly.step', dict(expected, component_references=['U2']))

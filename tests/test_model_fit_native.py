"""The placement law of the model fit check, against the engine's own STEP export.

``verify/model_fit.py`` predicts where a model lands from the board file and
the ``(model ...)`` entry.  A law checked only against fixtures written by the
same hand proves nothing (docs/findings.md, "Verify a placement law against
the engine's own render"), so here KiCad exports a synthetic board -- one
asymmetric part on top and one on the bottom, both rotated, each with a model
offset and a model rotation -- and the exported assembly is read back with
OpenCascade.  The prediction must equal what the engine placed.

Needs ``KFR_KICAD_ROOT`` and the OCP bindings; skipped otherwise.
"""
import os
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import env, ocp
from kicad_fusion.verify import model_fit
from tests.test_model_fit import footprint, model_node, write_board, write_step

# Asymmetric in every axis and off its own origin, so a wrong sign, a swapped
# axis or a wrong turn moves the box somewhere else.
BOX = (0.5, 1.0, 0.0, 4.5, 2.0, 0.7)
SEAT_OUTSIDE_BODY_MM = 0.085     # where the engine seats a model, from the body face


def assembly_bounds(path, references):
    """World bounds of each named component and of the board body."""
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TDocStd import TDocStd_Document
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from OCP.TDF import TDF_Label, TDF_LabelSequence
    from OCP.TDataStd import TDataStd_Name
    from OCP.TopLoc import TopLoc_Location
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    assert int(reader.ReadFile(str(path))) == 1
    document = TDocStd_Document(TCollection_ExtendedString('BinXCAF'))
    assert reader.Transfer(document)
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    found = {}

    def name(label):
        attribute = TDataStd_Name()
        return attribute.Get().ToExtString() \
            if label.FindAttribute(TDataStd_Name.GetID_s(), attribute) else ''

    def walk(label, parent):
        world = parent.Multiplied(shapes.GetLocation_s(label))
        base = TDF_Label()
        if not (shapes.IsReference_s(label) and shapes.GetReferredShape_s(label, base)):
            base = label
        key = next((r for r in references if name(label).split(':')[0] == r
                    or name(label) == r), None)
        if key is None and name(base).endswith('_PCB'):
            key = 'board'
        if key is not None:
            box = Bnd_Box()
            BRepBndLib.AddOptimal_s(shapes.GetShape_s(base).Moved(world), box, False, False)
            found[key] = list(box.Get())
            return
        parts = TDF_LabelSequence()
        if shapes.GetComponents_s(base, parts):
            for i in range(1, parts.Length() + 1):
                walk(parts.Value(i), world)
    roots = TDF_LabelSequence()
    shapes.GetFreeShapes(roots)
    for i in range(1, roots.Length() + 1):
        walk(roots.Value(i), TopLoc_Location())
    return found


@unittest.skipUnless(os.environ.get('KFR_KICAD_ROOT') and ocp.available(),
                     'set KFR_KICAD_ROOT and fetch ocp_bindings to check the law on the engine')
class EnginePlacementTest(unittest.TestCase):
    def test_predicted_placement_equals_the_engines_step_export(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_step(root / 'box.step', [BOX])
            cases = {
                'U1': ('top', (10, 10), 90, (0.3, -0.2, 0.1), (0, 0, 90)),
                'U2': ('bottom', (25, 12), 30, (0.3, -0.2, 0.1), (0, 0, 90)),
                'U3': ('top', (30, 22), 0, (0, 0, 0), (0, 0, 0)),
                'U4': ('bottom', (8, 22), 0, (0, 0, 0), (0, 0, 0)),
                'U5': ('top', (20, 22), 180, (0, 0, 0.5), (90, 0, 0)),
            }
            board = write_board(root / 'board.kicad_pcb', [
                footprint(reference, side, at, theta, pads=[], outline=None,
                          model=model_node('${KIPRJMOD}/box.step', offset, rotate))
                for reference, (side, at, theta, offset, rotate) in cases.items()])
            out = root / 'assembly.step'
            run = env.run_hidden(
                [str(env.kicad_cli()), 'pcb', 'export', 'step', '--force', '--drill-origin',
                 '-o', str(out), str(board)],
                timeout=300, cwd=str(root), kicad_config_home=root / 'config',
                crash_dialogs_suppressed=True)
            self.assertTrue(out.is_file(), run.stdout + run.stderr)
            engine = assembly_bounds(out, list(cases))
            self.assertEqual(sorted(engine), ['U1', 'U2', 'U3', 'U4', 'U5', 'board'])
            report = model_fit.run(board)
            thickness = report['board']['thickness_mm']
            body = engine['board']
            # Measured on 10.0.6, a 1.6 mm board without a stackup: the exported
            # body is the dielectric alone and each side's seat plane lies
            # SEAT_OUTSIDE_BODY_MM outside it, so the two seats are 0.08 mm
            # further apart than the stated thickness.
            self.assertAlmostEqual(body[5] - body[2] + 2 * SEAT_OUTSIDE_BODY_MM,
                                   thickness + 0.08, delta=0.002)
            self.assertEqual(sorted(p['reference'] for p in report['parts']), sorted(cases))
            for part in report['parts']:
                x0, y0, x1, y1 = part['model']['plan_bounds_board_mm']
                low, high = part['model']['span_above_surface_mm']
                got = engine[part['reference']]
                # STEP is right-handed: the board's downward y is negated
                for ours, theirs in zip((x0, -y1, x1, -y0), (got[0], got[1], got[3], got[4])):
                    self.assertAlmostEqual(ours, theirs, delta=0.002, msg=part['reference'])
                if part['side'] == 'top':
                    seat = body[5] + SEAT_OUTSIDE_BODY_MM
                    want = (seat + low, seat + high)
                else:
                    seat = body[2] - SEAT_OUTSIDE_BODY_MM
                    want = (seat - high, seat - low)
                for ours, theirs in zip(want, (got[2], got[5])):
                    self.assertAlmostEqual(ours, theirs, delta=0.002,
                                           msg='%s z %r engine %r' % (part['reference'], want, got))

if __name__ == '__main__':
    unittest.main()

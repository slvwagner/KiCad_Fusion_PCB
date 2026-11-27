"""The Fab-outline writer (emit/fab_outlines.py) — the portable half.

Pure-tier tests cover everything that needs no OCCT: the fp_poly writer,
the text-span scanner (quoted parens are not structure), pose reading, the
referee's three verdict shapes, and the one-shot/idempotence law.  The
STEP/shadow half runs only when the OCP bindings are in place (fetched from
the toolchain record, or the explicit override) and is skipped otherwise.
"""
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kicad_fusion import ocp
from kicad_fusion.emit import fab_outlines


def board_text(*body, pose_at='(at 57.93 -12.16)'):
    # note the pad line closes net+pad only; the footprint's own close comes
    # after the body, exactly like a real block text — the span scanner and
    # the writer both key on that
    return ('(kicad_pcb (version 20240108) (generator test)\n'
            '(footprint "PKG:C" (layer "F.Cu") %s\n'
            '(property "Reference" "J3")\n'
            '(pad "1" thru_hole circle (at 0 0) (size 1.2 1.2) (drill 0.8)'
            ' (layers "*.Cu" "*.Mask") (net "SIG"))\n'
            % pose_at + ''.join(body) + ')\n)\n')


def family_json(path, anchor='J3', instances=('J3',), side='top', name='X.step'):
    path.write_text(json.dumps({name: {
        'path': 'x/' + name, 'sha256': 'f' * 10, 'anchor_ref': anchor,
        'anchor_side': side, 'instances': list(instances)}}), encoding='utf-8')
    return path


# a fake small solid whose centre maps, under the top law, to a target board
# point: bounds centre (cx, cy) -> local (cx, -cy) -> board = at + local
def pin(cx, cy, dz=1.0, dx=0.25, dy=0.25):
    return {'bounds': (cx - dx, cy - dy, 0.0, cx + dx, cy + dy, dz)}


class FabOutlinePureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='fabout-'))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_fp_poly_writer(self):
        rings = [[(1.0, 2.0), (3.0, 2.0), (2.0, 5.0)]]
        lines = fab_outlines.fp_poly_text(rings, 'F.Fab')
        self.assertEqual(len(lines), 1)
        self.assertIn('(layer "F.Fab")', lines[0])
        self.assertIn('(fill solid)', lines[0])
        self.assertIn('(xy 1.0 2.0) (xy 3.0 2.0) (xy 2.0 5.0)', lines[0])

    def test_span_scan_survives_quotes_and_parens(self):
        text = board_text('(property "Description" "a (nested) \\"thing\\"")\n')
        spans = fab_outlines.footprint_spans(text)
        self.assertEqual(len(spans), 1)
        self.assertEqual(text[spans[0][0]:spans[0][1]].count(')'),
                         text[spans[0][0]:spans[0][1]].count('('))
        # the span closes exactly once: the board's final close is outside
        self.assertEqual(text[spans[0][0]:spans[0][1]].rstrip()[-1], ')')

    def test_board_footprints_pose_and_side(self):
        from kicad_fusion.ir import sexpr
        tree = sexpr.parse(board_text('', pose_at='(at 57.93 -12.16)'))
        fps = fab_outlines.board_footprints(tree)
        self.assertEqual(fps[0]['ref'], 'J3')
        self.assertEqual(fps[0]['at'], (57.93, -12.16))
        self.assertEqual(fps[0]['side'], 'top')

    def test_referee_passes_when_pins_cover_pads(self):
        # pin centre (-2, -0.5) -> local (-2, +0.5) -> board (98, -49.5) == pad
        small = [pin(-2.0, -0.5)]
        law = fab_outlines.LAWS['top']
        anchor = dict(at=(100.0, -50.0),
                      pads=[{'x': 98.0, 'y': -49.5, 'w': 1.0, 'h': 1.0}])
        ok, detail = fab_outlines.referee(anchor, small, law)
        self.assertTrue(ok, detail)
        self.assertIn('1/1 pads covered', detail)

    def test_referee_refuses_pins_off_every_pad(self):
        anchor = dict(at=(100.0, -50.0),
                      pads=[{'x': 98.0, 'y': -49.5, 'w': 1.0, 'h': 1.0}])
        small = [pin(20.0, 20.0)]  # far away pin
        ok, detail = fab_outlines.referee(anchor, small, fab_outlines.LAWS['top'])
        self.assertFalse(ok)
        self.assertIn('land off every pad', detail)

    def test_referee_tolerates_foreign_films_but_pins_never(self):
        # a thin film (dz 0.03) far off the pad is only a count; a pin there
        # is a frame error
        anchor = dict(at=(100.0, -50.0),
                      pads=[{'x': 98.0, 'y': -49.5, 'w': 1.0, 'h': 1.0}])
        law = fab_outlines.LAWS['top']
        films = [pin(20.0, 20.0, dz=0.03)]
        ok, detail = fab_outlines.referee(anchor, films, law)
        self.assertFalse(ok, 'a film alone covers nothing -> coverage binds')
        film_pin = [pin(20.0, 20.0, dz=0.03), pin(20.0, 20.0)]
        ok, detail = fab_outlines.referee(anchor, film_pin, law)
        self.assertFalse(ok)
        self.assertIn('pin solid(s) land off every pad', detail)

    def test_referee_refuses_below_half_coverage(self):
        anchor = dict(at=(100.0, -50.0),
                      pads=[{'x': 90 + i, 'y': -60.0, 'w': 1.0, 'h': 1.0}
                            for i in range(4)])
        law = fab_outlines.LAWS['top']
        # pins cx -10 -> pad x 90; cy +10 -> local y -10 -> board y -60:
        # three pins, but two of them land on the SAME pad -> 1 of 4 covered
        small = [pin(-10.0, 10.0), pin(-10.0, 10.0)]
        ok, detail = fab_outlines.referee(anchor, small, law)
        self.assertFalse(ok)
        self.assertIn('of 4 pads covered', detail)
        # distinct pads now: 3 of 4 >= half -> passes
        small = [pin(-10.0, 10.0), pin(-9.0, 10.0), pin(-8.0, 10.0)]
        ok, detail = fab_outlines.referee(anchor, small, law)
        self.assertTrue(ok, detail)

    def test_coverage_is_the_referee_tolerance_not_the_pad_size(self):
        # a pin 0.06 mm off the pad centre refuses even on a big pad
        anchor = dict(at=(100.0, -50.0),
                      pads=[{'x': 98.0, 'y': -49.5, 'w': 5.0, 'h': 5.0}])
        ok, detail = fab_outlines.referee(
            anchor, [pin(-1.94, -0.5)], fab_outlines.LAWS['top'])
        self.assertFalse(ok)
        self.assertIn('land off every pad', detail)

    def test_idempotence_law_refuses_existing_fab(self):
        models = family_json(self.tmp / 'models.json')
        board = self.tmp / 'b.kicad_pcb'
        board.write_text(
            board_text('(fp_poly (pts (xy 0 0) (xy 1 0) (xy 1 1))'
                       ' (layer "F.Fab"))\n'),
            encoding='utf-8')
        with self.assertRaises(ValueError) as caught:
            fab_outlines.outline_board(board, models)
        self.assertIn('already carries Fab', str(caught.exception))

    def test_plan_only_reports_the_referee(self):
        models = family_json(self.tmp / 'models2.json')
        board = self.tmp / 'b2.kicad_pcb'
        board.write_text(board_text(), encoding='utf-8')
        # the fake pin centre (0, 0) -> local (0, 0) -> board = the pad's own
        # position (pad at 0 0), so the referee passes and nothing is written
        fake_small = [pin(0.0, 0.0)]
        with mock.patch.object(fab_outlines, 'small_solids',
                               return_value=([], fake_small)), \
             mock.patch.object(fab_outlines, 'silhouette',
                               return_value=[[(0.0, 0.0), (4.0, 0.0),
                                              (4.0, 4.0)]]):
            record, exit_or = fab_outlines.outline_board(board, models)
        self.assertEqual(
            record['board_sha256_before'],
            hashlib.sha256(board.read_bytes()).hexdigest())
        fam = record['families']['X.step']
        self.assertIn('referee', fam)
        self.assertEqual(fam['anchor'], 'J3')
        self.assertEqual(fam['instances'], ['J3'])
        self.assertEqual(len(fam['rings']), 1)  # the silhouette was re-framed
        self.assertIsInstance(exit_or, tuple)  # (text, edits): applyable

    def test_apply_writes_and_keeps_copper(self):
        models = family_json(self.tmp / 'models4.json')
        board = self.tmp / 'b4.kicad_pcb'
        board.write_text(board_text(), encoding='utf-8')
        before = board.read_text(encoding='utf-8')
        with mock.patch.object(fab_outlines, 'small_solids',
                               return_value=([], [pin(0.0, 0.0)])), \
             mock.patch.object(fab_outlines, 'silhouette',
                               return_value=[[(0.0, 0.0), (4.0, 0.0),
                                              (4.0, 4.0)]]):
            record, (text, edits) = fab_outlines.outline_board(board, models)
        fab_outlines.write_board(board, text)
        after = board.read_text(encoding='utf-8')
        copper = lambda s: [ln.strip() for ln in s.splitlines()
                            if '(pad ' in ln]
        self.assertEqual(copper(before), copper(after))  # copper untouched
        self.assertEqual(len(edits), 1)
        self.assertIn('fp_poly', after)
        self.assertIn('(layer "F.Fab")', after)
        # and a second run is refused: the one-shot law
        with self.assertRaises(ValueError) as caught:
            fab_outlines.outline_board(board, models)
        self.assertIn('already carries Fab', str(caught.exception))

    def test_exit_law_without_apply(self):
        models = family_json(self.tmp / 'models3.json')
        board = self.tmp / 'b3.kicad_pcb'
        board.write_text(board_text(), encoding='utf-8')
        with mock.patch.object(fab_outlines, 'small_solids',
                               return_value=([], [pin(0.0, 0.0)])), \
             mock.patch.object(fab_outlines, 'silhouette',
                               return_value=[[(0.0, 0.0), (4.0, 0.0),
                                              (4.0, 4.0)]]):
            code = fab_outlines.main(['--board', str(board),
                                      '--models', str(models)])
        self.assertEqual(code, 0)
        self.assertEqual(board.read_text(encoding='utf-8'),
                         board_text())  # plan-only never writes

    def test_exit_5_when_every_family_is_refused(self):
        models = family_json(self.tmp / 'models5.json')
        board = self.tmp / 'b5.kicad_pcb'
        board.write_text(board_text(), encoding='utf-8')
        with mock.patch.object(fab_outlines, 'small_solids',
                               return_value=([], [pin(20.0, 20.0)])):
            code = fab_outlines.main(['--board', str(board),
                                      '--models', str(models), '--apply'])
        self.assertEqual(code, 5)
        self.assertEqual(board.read_text(encoding='utf-8'),
                         board_text())  # a refused run writes nothing

    def test_main_apply_write_board_and_fresh_run_is_one_shot(self):
        models = family_json(self.tmp / 'models6.json')
        board = self.tmp / 'b6.kicad_pcb'
        board.write_text(board_text(), encoding='utf-8')
        out = self.tmp / 'rec.json'
        with mock.patch.object(fab_outlines, 'small_solids',
                               return_value=([], [pin(0.0, 0.0)])), \
             mock.patch.object(fab_outlines, 'silhouette',
                               return_value=[[(0.0, 0.0), (4.0, 0.0),
                                              (4.0, 4.0)]]):
            code = fab_outlines.main(['--board', str(board),
                                      '--models', str(models),
                                      '--apply', '--output', str(out)])
        self.assertEqual(code, 0)
        self.assertIn('fp_poly', board.read_text(encoding='utf-8'))
        self.assertTrue(out.is_file())
        record = json.loads(out.read_text(encoding='utf-8'))
        self.assertIn('board_sha256_after', record)
        self.assertEqual(record['written']['J3']['instances'], ['J3'])
        # a second --apply through main refuses one-shot, exit 2
        with mock.patch.object(fab_outlines, 'small_solids',
                               return_value=([], [pin(0.0, 0.0)])), \
             mock.patch.object(fab_outlines, 'silhouette',
                               return_value=[[(0.0, 0.0), (4.0, 0.0),
                                              (4.0, 4.0)]]):
            code = fab_outlines.main(['--board', str(board),
                                      '--models', str(models), '--apply'])
        self.assertEqual(code, 2)


@unittest.skipUnless(ocp.available(), 'needs the OCP bindings (toolchain fetch ocp_bindings)')
class ShadowEngineTests(unittest.TestCase):
    def test_placed_body_shadow_retains_world_coordinates(self):
        import math
        fab_outlines._ocp()
        from OCP.BRep import BRep_Builder
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.TopoDS import TopoDS_Compound
        from OCP.TopLoc import TopLoc_Location
        from OCP.gp import gp_Pnt,gp_Trsf,gp_Ax1,gp_Dir,gp_Vec
        shape=TopoDS_Compound();builder=BRep_Builder();builder.MakeCompound(shape)
        builder.Add(shape,BRepPrimAPI_MakeBox(3,2,1).Shape())
        builder.Add(shape,BRepPrimAPI_MakeBox(gp_Pnt(4,0,0),.25,.25,1).Shape())
        transform=gp_Trsf();transform.SetRotation(gp_Ax1(gp_Pnt(0,0,0),gp_Dir(0,0,1)),math.pi/2)
        transform.SetTranslationPart(gp_Vec(10,20,3))
        bodies,pins=fab_outlines.classify_solids(shape.Moved(TopLoc_Location(transform)))
        self.assertEqual(len(bodies),1);self.assertEqual(len(pins),1)
        points=[p for ring in fab_outlines.silhouette(bodies) for p in ring]
        self.assertEqual([min(p[0] for p in points),min(p[1] for p in points),max(p[0] for p in points),max(p[1] for p in points)],[8,20,10,23])

    def test_shadow_of_a_prismatic_box_is_its_footprint(self):
        # read a family whose solids are already trusted — an earlier trial's connector file
        step = Path(os.environ.get('KFR_FABOUT_TEST_STEP', 'missing.step'))
        if not step.is_file():
            self.skipTest('set KFR_FABOUT_TEST_STEP to run this')
        bodies, small = fab_outlines.small_solids(step)
        self.assertGreater(len(bodies), 0)
        rings = fab_outlines.silhouette(bodies)
        self.assertEqual(len(rings), 1)


if __name__ == '__main__':
    unittest.main()

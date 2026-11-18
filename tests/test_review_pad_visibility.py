"""Review pad geometry is checked against native bounds, independently of its math."""
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from kicad_fusion import env
from kicad_fusion.ir.sexpr import parse
from kicad_fusion.review.boarddata import board_view_blob


def fixture():
    parts = []
    for i, (face, rotation, pad_rotation) in enumerate([
            ('F', 90, 0), ('B', -90, 180), ('F', 37, 13),
            ('B', -120, None), ('F', 0, 90)]):
        angle = '' if pad_rotation is None else ' ' + str(pad_rotation)
        parts.append(f'''(footprint "Connector" (layer "{face}.Cu") (at {10+i*8} 20 {rotation})
          (property "Reference" "J{i+1}" (at 0 0) (layer "{face}.SilkS"))
          (fp_poly (pts (xy -3 -3) (xy 3 -3) (xy 3 3) (xy -3 3))
                   (stroke (width 0.1) (type solid)) (fill none) (layer "{face}.Fab"))
          (pad "1" smd rect (at 1 2{angle}) (size 1.3 0.3) (layers "{face}.Cu" "{face}.Mask")
            (solder_mask_margin 0.1)))''')
    return '''(kicad_pcb (version 20241229) (generator "test")
      (layers (0 "F.Cu" signal) (31 "B.Cu" signal)
        (37 "F.SilkS" user "f.silkscreen") (36 "B.SilkS" user "b.silkscreen")
        (39 "F.Mask" user) (38 "B.Mask" user) (44 "Edge.Cuts" user)
        (49 "F.Fab" user) (48 "B.Fab" user))
      (gr_rect (start 0 0) (end 60 40) (stroke (width 0.1) (type solid)) (fill none) (layer "Edge.Cuts"))
    ''' + ''.join(parts) + ')'


class PadVisibilityTests(unittest.TestCase):
    def test_assembly_graphics_and_hit_targets_are_on_their_own_face(self):
        data = board_view_blob(parse(fixture()))
        for face, markup in data['faces'].items():
            group = ET.fromstring(markup)
            expected = {c['reference'] for c in data['components'] if c['side'] == face}
            self.assertEqual({h.get('data-ref') for h in group.findall('.//*[@data-ref]')}, expected)
            self.assertEqual({t.text for t in group.findall('.//text[@class="reference"]')}, expected)
            body_points = {p.get('points') for p in group.findall('.//polygon[@class="body"]')}
            expected_points = {' '.join('%.3f,%.3f' % tuple(p) for p in poly)
                               for c in data['components'] if c['side'] == face for poly in c['body']}
            self.assertEqual(body_points, expected_points)
            self.assertEqual({t.text for t in group.findall('.//text[@class="silktext"]')}, expected)

    def test_non_square_pad_angle_is_not_added_to_footprint_rotation(self):
        data = board_view_blob(parse(fixture()))
        part = next(c for c in data['components'] if c['reference'] == 'J2')
        land = part['lands'][0][0]
        self.assertEqual(land[-1], 180)
        self.assertAlmostEqual(part['bounds'][2]-part['bounds'][0], 1.3)
        self.assertAlmostEqual(part['bounds'][3]-part['bounds'][1], 0.3)
        self.assertEqual(part['masks'][0][0][-1], 180)


@unittest.skipUnless(os.environ.get('KFR_KICAD_ROOT'), 'native KiCad opt-in')
class NativePadVisibilityTests(unittest.TestCase):
    def test_rendered_pad_centres_angles_and_bounds_match_native_engine(self):
        with tempfile.TemporaryDirectory() as temp:
            board = Path(temp)/'fixture.kicad_pcb'
            board.write_text(fixture(), encoding='utf-8')
            code = '''import json,sys,pcbnew
b=pcbnew.LoadBoard(sys.argv[1]);rows=[]
for f in b.GetFootprints():
 for p in f.Pads():
  pos=p.GetPosition();box=p.GetBoundingBox()
  rows.append(dict(reference=f.GetReference(),x=pcbnew.ToMM(pos.x),y=pcbnew.ToMM(pos.y),
   angle=p.GetOrientationDegrees(),bounds=[pcbnew.ToMM(box.GetX()),pcbnew.ToMM(box.GetY()),
   pcbnew.ToMM(box.GetRight()),pcbnew.ToMM(box.GetBottom())]))
print(json.dumps(dict(engine=pcbnew.Version(),pads=rows)))'''
            result = env.run_hidden([str(env.kicad_python()), '-c', code, str(board)],
                                    timeout=30, crash_dialogs_suppressed=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            native = json.loads(result.stdout)
            self.assertEqual(native['engine'], '10.0.6')
            parts = {c['reference']: c for c in board_view_blob(board)['components']}
            self.assertEqual(set(parts), {p['reference'] for p in native['pads']})
            for pad in native['pads']:
                with self.subTest(reference=pad['reference']):
                    part = parts[pad['reference']];land = part['lands'][0][0]
                    self.assertAlmostEqual(land[1], pad['x'], places=5)
                    self.assertAlmostEqual(land[2], pad['y'], places=5)
                    self.assertAlmostEqual(land[-1] % 360, pad['angle'] % 360, places=5)
                    for actual, expected in zip(part['bounds'], pad['bounds']):
                        self.assertAlmostEqual(actual, expected, places=5)


if __name__ == '__main__':
    unittest.main()

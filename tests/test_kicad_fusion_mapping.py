"""KiCad -> Fusion format rules added with the KiCad-first conversion (synthetic fixtures only)."""
import io
import json
import math
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kicad_fusion.emit import fusion_board, kicad_to_fusion
from kicad_fusion.emit.fusion_schematic import field_align
from kicad_fusion.ir import sexpr
from kicad_fusion.verify import pour_fill_fixture as fixture
import test_pour_fill_fixture as fixtures


def layer_table(*layers):
    doc = ET.fromstring('<eagle><drawing><layers/></drawing></eagle>')
    for number, name in layers:
        ET.SubElement(doc.find('drawing/layers'), 'layer', number=str(number), name=name, color='7')
    return doc


class UserLayers(unittest.TestCase):
    TREE = sexpr.parse('(kicad_pcb (gr_line (layer "User.2")) (gr_text "x" (layer "User.1")) (gr_line (layer "F.Cu")))')

    def test_user_layers_get_their_preferred_numbers(self):
        doc = layer_table((51, 'tDocu'))
        self.assertEqual(fusion_board.user_layers(doc, self.TREE), {'User.1': '101', 'User.2': '102'})
        names = {l.get('number'): l.get('name') for l in doc.findall('drawing/layers/layer')}
        self.assertEqual((names['101'], names['102']), ('User_1', 'User_2'))

    def test_a_number_the_template_uses_for_something_else_is_not_reused(self):
        doc = layer_table((51, 'tDocu'), (101, 'Patch_Top'))
        mapping = fusion_board.user_layers(doc, self.TREE)
        self.assertNotEqual(mapping['User.1'], '101')
        names = {l.get('number'): l.get('name') for l in doc.findall('drawing/layers/layer')}
        self.assertEqual(names['101'], 'Patch_Top')
        self.assertEqual(names[mapping['User.1']], 'User_1')
        self.assertEqual(len(set(mapping.values())), 2)

    def test_an_existing_user_layer_of_the_same_name_is_reused(self):
        doc = layer_table((51, 'tDocu'), (140, 'User_1'))
        self.assertEqual(fusion_board.user_layers(doc, self.TREE)['User.1'], '140')

    def test_no_free_number_refuses(self):
        doc = layer_table(*[(n, 'L%d' % n) for n in range(100, 256)])
        with self.assertRaises(ValueError):
            fusion_board.user_layers(doc, self.TREE)


class OutlineArcs(unittest.TestCase):
    def setUp(self):
        text = fixture.render(fixture.load_description(fixtures.DESCRIPTION))[0]
        self.text = text.replace('(gr_line (start 150 80) (end 150 110)', '(gr_arc (start 150 80) (mid 155 95) (end 150 110)', 1)
        self.assertNotEqual(self.text, text)
        self.template = ET.fromstring(fixtures._template_board())

    def test_an_arc_is_written_as_a_curved_wire_bulging_the_right_way(self):
        derived, _ = fusion_board.new_board_template(self.template, sexpr.parse(self.text))
        curved = [w for w in derived.findall('drawing/board/plain/wire') if w.get('curve')]
        self.assertEqual(len(curved), 1)
        curve = float(curved[0].get('curve'))
        # top-right corner to bottom-right corner, bulging outward (east): clockwise in Fusion's
        # y-up frame, so a negative sweep; the chord is 30 mm and the bulge 5 mm (about 74 degrees)
        self.assertLess(curve, 0)
        self.assertAlmostEqual(abs(curve), math.degrees(4 * math.atan(5 / 15)), places=3)

    def test_the_sweep_helper_matches_a_quarter_circle(self):
        c, r, t0, sweep = fusion_board.arc_sweep((1, 0), (math.sqrt(.5), math.sqrt(.5)), (0, 1))
        self.assertAlmostEqual(r, 1)
        self.assertAlmostEqual(math.degrees(sweep), 90)
        self.assertAlmostEqual(math.degrees(fusion_board.arc_sweep((0, 1), (math.sqrt(.5), math.sqrt(.5)), (1, 0))[3]), -90)
        with self.assertRaises(ValueError):
            fusion_board.arc_sweep((0, 0), (1, 1), (2, 2))


class Locks(unittest.TestCase):
    def test_a_locked_footprint_is_detected_in_both_kicad_forms(self):
        new = sexpr.parse('(footprint "P" (locked yes) (property "Reference" "X1"))')
        old = sexpr.parse('(footprint "P" locked (property "Reference" "X1"))')
        free = sexpr.parse('(footprint "P" (property "Reference" "X1"))')
        is_locked = lambda fp: 'locked' in fp[1:] or str(sexpr.value(fp, 'locked', 'no')) == 'yes'
        self.assertEqual([is_locked(fp) for fp in (new, old, free)], [True, True, False])

    def test_a_footprint_without_a_reference_gives_a_clear_error(self):
        self.assertEqual(sexpr.footprint_reference(sexpr.parse('(footprint "P" (property "Reference" "X7"))')), 'X7')
        with self.assertRaisesRegex(ValueError, 'no Reference property'):
            sexpr.footprint_reference(sexpr.parse('(footprint "P" (at 1 2))'))


class SchematicText(unittest.TestCase):
    def test_field_alignment_follows_kicad_justify(self):
        f = lambda j: field_align(sexpr.parse('(property "Value" "x" (effects %s))' % j))
        self.assertEqual(f(''), 'center')
        self.assertEqual(f('(justify left)'), 'center-left')
        self.assertEqual(f('(justify right bottom)'), 'bottom-right')
        self.assertEqual(f('(justify top)'), 'top-center')


class ConversionHelpers(unittest.TestCase):
    def test_only_length_prefixed_name_strings_are_renamed(self):
        old, new = 'Old Design', 'New_Design'
        named = struct.pack('<I', len(old)) + old.encode('utf-16-le')
        path = '/F/_'.encode('utf-16-le') + old.encode('utf-16-le')
        out = kicad_to_fusion.replace_stream_name(named + path, old, new)
        self.assertEqual(out, struct.pack('<I', len(new)) + new.encode('utf-16-le') + path)
        with self.assertRaises(ValueError):
            kicad_to_fusion.replace_stream_name(named, old, 'short')

    def test_stream_name_has_the_exact_length(self):
        self.assertEqual(kicad_to_fusion.stream_name('a b-c', 6), 'abc___')
        self.assertEqual(kicad_to_fusion.stream_name('Longer name', 4), 'Long')
        self.assertEqual(kicad_to_fusion.stream_name('--', 3), 'Des')

    def test_blank_png_is_a_valid_image_of_the_size(self):
        png = kicad_to_fusion._blank_png(7, 3)
        self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
        self.assertEqual(struct.unpack('>II', png[16:24]), (7, 3))

    def test_pad_nets_keep_the_full_hierarchical_name(self):
        board = ('(kicad_pcb (footprint "P" (property "Reference" "X1") (pad "1" smd (net 1 "/A/SIG")) '
                 '(pad "2" smd (net 2 "/B/SIG")) (pad "3" smd (net 3 "unconnected-(X1-Pad3)"))))')
        pads, _ = kicad_to_fusion._pad_nets(board)
        self.assertEqual(set(pads), {('X1', '1', '/A/SIG'), ('X1', '2', '/B/SIG')})

    def test_fresh_design_renames_and_drops_the_template_3d_board(self):
        old = 'Tmpl'
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, 'w') as z:
            z.writestr('preview.png', kicad_to_fusion._blank_png(2, 2))
            z.writestr('stream.dat', struct.pack('<I', len(old)) + old.encode('utf-16-le'))
        desc = {'designDescription': {'designGraphs': [{'designObjects': [
            {'id': 'p', 'contentType': 'fprj', 'friendlyName': old, 'relativePath': 'a.fprj', 'metadata': {'rootFileName': old + '.fprj'}},
            {'id': 'b', 'contentType': 'fbrd', 'friendlyName': old, 'relativePath': 'b.fbrd', 'references': [{'ids': ['t']}],
             'metadata': {'ElectronPCB3dBackLink': 1}},
            {'id': 't', 'contentType': 'f3d', 'friendlyName': old, 'relativePath': 'c.f3d'}]}]}}
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / 'x.f3z'
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('DesignDescription.json', json.dumps(desc))
                z.writestr('a.fprj', inner.getvalue()); z.writestr('b.fbrd', inner.getvalue()); z.writestr('c.f3d', b'3d')
            report = kicad_to_fusion.fresh_design(archive, 'Newn')
            with zipfile.ZipFile(archive) as z:
                names = z.namelist()
                graph = json.loads(z.read('DesignDescription.json'))['designDescription']['designGraphs'][0]
                stream = zipfile.ZipFile(io.BytesIO(z.read('a.fprj'))).read('stream.dat')
        self.assertNotIn('c.f3d', names)
        self.assertEqual(report['dropped_3d'], ['c.f3d'])
        self.assertEqual({o['friendlyName'] for o in graph['designObjects']}, {'Newn'})
        board = next(o for o in graph['designObjects'] if o['id'] == 'b')
        self.assertEqual(board['references'], [])
        self.assertNotIn('ElectronPCB3dBackLink', board['metadata'])
        self.assertEqual(stream, struct.pack('<I', 4) + 'Newn'.encode('utf-16-le'))


class BoardEdit(unittest.TestCase):
    def test_bad_requests_are_refused_before_anything_is_read_or_written(self):
        from kicad_fusion.review import board_edit
        with tempfile.TemporaryDirectory() as tmp:
            for kwargs in (dict(lock=()), dict(lock=['X1'], unlock=['X1']), dict(lock=['X1'], reason=' '),
                           dict(lock=['X1'], name='../escape'), dict(lock=['X1'], name='a/b'), dict(lock=['X1'], name='..')):
                args = dict(reason='mechanical fit') | kwargs
                with self.assertRaises(ValueError):
                    board_edit.run(tmp, **args)
            self.assertEqual(list(Path(tmp).iterdir()), [])


class ToolFailuresRefuse(unittest.TestCase):
    def test_a_model_check_that_fails_as_a_tool_refuses_the_publication(self):
        from kicad_fusion.review import schematic_revision
        with tempfile.TemporaryDirectory() as tmp, mock.patch('kicad_fusion.verify.model_fit.main', return_value=2):
            with self.assertRaisesRegex(ValueError, 'failed as a tool'):
                schematic_revision.rebuild_model_check(tmp, {'inputs': {}}, Path(tmp) / 'b.kicad_pcb', 'r1')

    def test_a_board_check_that_fails_as_a_tool_refuses(self):
        from kicad_fusion.review import fusion_readback
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / 'out' / 'project').mkdir(parents=True)
            (root / 'out' / 'project' / 'b.kicad_pcb').write_text('(kicad_pcb)')
            with mock.patch('kicad_fusion.verify.holes.main', return_value=2):
                with self.assertRaisesRegex(ValueError, 'failed as a tool'):
                    fusion_readback.rerun_board_checks(root, {'inputs': {'holes_check': {}}}, root / 'out', 'r1')



class LockReadback(unittest.TestCase):
    def test_locks_set_or_removed_in_fusion_are_found(self):
        from kicad_fusion.review import build as delivery, fusion_readback
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'b.kicad_pcb').write_text('(kicad_pcb (footprint "P" (locked yes) (property "Reference" "X1")) '
                                              '(footprint "P" (property "Reference" "X2")) (footprint "P" (property "Reference" "X3")))')
            cfg = {'inputs': {'board': delivery.record(root, root / 'b.kicad_pcb')}}
            native = {'brd': ET.fromstring('<eagle><drawing><board><elements><element name="X1"/>'
                                           '<element name="X2" locked="yes"/><element name="X3"/></elements></board></drawing></eagle>')}
            self.assertEqual(fusion_readback.lock_changes(root, cfg, native), {'X1': False, 'X2': True})


if __name__ == '__main__':
    unittest.main()

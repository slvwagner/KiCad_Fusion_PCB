"""The design listing: three container shapes, one reading, nothing written.

All on invented designs (``native_fixture.py``).  What is proved:

*The loader* reads the archive, a document container saved on its own and bare
XML to the same documents, decides by content and not by suffix, and keeps the
exactly-one rule.  *The listing* reports parts, nets, notes, elements, pads,
outline, stack, rules and restricts as the file states them.  *The command*
prints JSON bound to the input's sha256, exits 2 on input it cannot read, and
leaves the input's bytes alone.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from kicad_fusion.ir import fusion, inspect_design
from kicad_fusion.ir.fusion import FusionArchive, FusionError

_SPEC = importlib.util.spec_from_file_location(
    'native_fixture', Path(__file__).resolve().parent / 'native_fixture.py')
fixture = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fixture)


class _Files(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def write(self, name, payload):
        path = self.tmp / name
        path.write_bytes(payload)
        return path

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = inspect_design.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()


class LoaderTest(_Files):

    def test_the_three_shapes_hold_the_same_documents(self):
        sch, brd = fixture.schematic(), fixture.board()
        archive = fusion.read_documents(self.write('a.f3z', fixture.archive(sch, brd)))
        self.assertEqual(archive['container'], 'archive')
        self.assertEqual((archive['schematic'], archive['board']), (sch, brd))
        self.assertIn('cccc.fsch!Schematic Document Asset[Active]/electron.BlobParts/',
                      archive['members']['schematic'])

        alone = fusion.read_documents(self.write('s.fsch', fixture.container('schematic', sch)))
        self.assertEqual(alone['container'], 'document')
        self.assertEqual((alone['schematic'], alone['board']), (sch, None))

        board = fusion.read_documents(self.write('b.fbrd', fixture.container('board', brd)))
        self.assertEqual((board['schematic'], board['board']), (None, brd))

        bare = fusion.read_documents(self.write('b.brd', brd))
        self.assertEqual(bare['container'], 'xml')
        self.assertEqual((bare['schematic'], bare['board']), (None, brd))

    def test_the_older_reader_refuses_a_container_saved_alone(self):
        # The reason the loader exists: this is what sent a single schematic to
        # hand-typed code.
        path = self.write('s.fsch', fixture.container('schematic', fixture.schematic()))
        with FusionArchive(path) as archive:
            with self.assertRaises(FusionError):
                archive.schematic_bytes()
        self.assertIsNotNone(fusion.read_documents(path)['schematic'])

    def test_the_shape_is_decided_by_content_not_suffix(self):
        brd = fixture.board()
        misnamed = fusion.read_documents(self.write('board.sch', brd))
        self.assertEqual((misnamed['schematic'], misnamed['board']), (None, brd))
        renamed = fusion.read_documents(
            self.write('archive.bin', fixture.archive(None, brd)))
        self.assertEqual(renamed['container'], 'archive')

    def test_the_hash_is_of_the_file_read(self):
        payload = fixture.archive(fixture.schematic(), fixture.board())
        read = fusion.read_documents(self.write('a.f3z', payload))
        self.assertEqual(read['sha256'], hashlib.sha256(payload).hexdigest())
        self.assertEqual(read['bytes'], len(payload))

    def test_two_candidates_are_refused_not_ranked(self):
        brd = fixture.board()
        two_members = fixture.archive(None, brd, extra=[
            ('eeee.fbrd', fixture.container('board', brd))])
        with self.assertRaisesRegex(FusionError, 'at most one .fbrd'):
            fusion.read_documents(self.write('two.f3z', two_members))
        two_blobs = fixture.container('board', brd, extra=[
            ('PCB Document Asset[Active]/electron.BlobParts/ExtFile.1111.brd', brd)])
        with self.assertRaisesRegex(FusionError, 'at most one .brd'):
            fusion.read_documents(self.write('two.fbrd', two_blobs))

    def test_what_is_not_a_design_is_refused(self):
        cases = {
            'empty.zip': fixture.plain_zip([('readme.txt', b'nothing here')]),
            'noise.bin': b'\x00\x01\x02 not xml, not zip',
            'other.xml': b'<?xml version="1.0"?><notes><note/></notes>',
            'library.lbr': b'<eagle version="9"><drawing><library/></drawing></eagle>',
            'broken.brd': b'<eagle><drawing><board>',
        }
        for name, payload in cases.items():
            with self.subTest(name), self.assertRaises(FusionError):
                fusion.read_documents(self.write(name, payload))
        with self.assertRaises(FusionError):
            fusion.read_documents(self.tmp / 'absent.f3z')

    def test_a_document_that_declares_entities_is_refused(self):
        payload = (b'<?xml version="1.0"?><!DOCTYPE eagle [<!ENTITY a "aaaa">]>'
                   b'<eagle><drawing><board/></drawing></eagle>')
        with self.assertRaisesRegex(FusionError, 'entities'):
            fusion.read_documents(self.write('e.brd', payload))

    def test_an_implausibly_large_member_is_refused_before_it_is_read(self):
        path = self.write('b.fbrd', fixture.container('board', fixture.board()))
        with mock.patch.object(fusion, 'MAX_DOCUMENT_BYTES', 10):
            with self.assertRaisesRegex(FusionError, 'refusing to decompress'):
                fusion.read_documents(path)

    def test_the_archive_reader_still_reads_what_it_read(self):
        sch, brd = fixture.schematic(), fixture.board()
        with FusionArchive(self.write('a.f3z', fixture.archive(sch, brd))) as archive:
            self.assertEqual(archive.schematic_bytes(), sch)
            self.assertEqual(archive.board_bytes(), brd)


class SchematicListingTest(_Files):

    def design(self, **kwargs):
        return inspect_design.load(self.write(
            's.fsch', fixture.container('schematic', fixture.schematic(**kwargs))))

    def test_parts_with_value_device_and_package(self):
        rows = inspect_design.parts(self.design()['schematic'])
        self.assertEqual([(r['name'], r['deviceset'], r['device'], r['value'], r['package'])
                          for r in rows],
                         [('R1', 'R', 'SMALL', '1k', 'CHIP'), ('R2', 'R', 'SMALL', '1k', 'CHIP'),
                          ('R3', 'R', 'SMALL', '1k', 'CHIP')])

    def test_attributes_merge_in_projection_order_and_name_the_empty_ones(self):
        row = inspect_design.parts(self.design()['schematic'])[0]
        # device set says Resistors, the part's technology set overrides it; the
        # set of another technology is not consulted.
        self.assertEqual(row['attributes'], {'CATEGORY': 'Thin film', 'SIZE': '0402'})
        self.assertEqual(row['attributes_empty'], ['DATASHEET'])

    def test_nets_with_pin_references_and_pads(self):
        rows = inspect_design.nets(self.design()['schematic'])
        self.assertEqual([r['name'] for r in rows], ['A', 'B', 'C'])
        self.assertEqual([(p['part'], p['pin'], p['pad'], p['sheet']) for p in rows[1]['pins']],
                         [('R1', '2', '2', 1), ('R3', '1', '1', 1)])

    def test_free_text_and_sheets(self):
        design = self.design(notes=('Sensor', 'Bügel 2'))
        self.assertEqual([t['text'] for t in inspect_design.texts(design)],
                         ['Sensor', 'Bügel 2'])
        self.assertEqual(inspect_design.texts(design)[0]['where'], 'sheet 1')
        sheet = inspect_design.sheets(design['schematic'])[0]
        self.assertEqual((sheet['parts'], sheet['nets'], sheet['texts']), (3, 3, 2))

    def test_summary_groups_parts_by_value(self):
        design = self.design(parts=[('R%d' % n, '5k6') for n in range(1, 9)],
                             nets={'N%d' % n: [('R%d' % n, '1')] for n in range(1, 7)})
        summary = inspect_design.summary(design)['schematic']
        self.assertEqual(summary['parts'], 8)
        self.assertEqual(summary['parts_by_deviceset_and_value'],
                         [{'deviceset': 'R', 'value': '5k6', 'count': 8}])
        self.assertEqual(summary['nets'], 6)

    def test_a_board_question_of_a_schematic_is_an_error(self):
        with self.assertRaisesRegex(inspect_design.DesignError, 'no board'):
            inspect_design.elements(self.design()['board'])


class BoardListingTest(_Files):

    def board(self, **kwargs):
        return inspect_design.load(self.write('b.brd', fixture.board(**kwargs)))['board']

    def test_elements_with_position_rotation_and_mirror(self):
        rows = {r['name']: r for r in inspect_design.elements(self.board())}
        self.assertEqual((rows['J1']['x'], rows['J1']['y'], rows['J1']['rot'],
                          rows['J1']['rotation_deg'], rows['J1']['mirrored']),
                         (10.0, 5.0, 'R0', 0.0, False))
        self.assertEqual((rows['J2']['rot'], rows['J2']['rotation_deg'],
                          rows['J2']['mirrored']), ('MR90', 90.0, True))
        self.assertEqual(rows['J1']['attributes'], {'NOTE': 'keep'})
        self.assertEqual(rows['J1']['attributes_empty'], ['MPN'])

    def test_pad_table_in_package_frame_board_frame_and_with_nets(self):
        tables = inspect_design.pads(self.board(), ['J1', 'J2'])
        first = {p['name']: p for p in tables['J1']['pads']}
        self.assertEqual([p['name'] for p in tables['J1']['pads']],
                         ['1', '2', '3', '4', 'MP1'])
        self.assertEqual((first['1']['x'], first['1']['y'], first['1']['dx'],
                          first['1']['dy'], first['1']['layer'], first['1']['net']),
                         (-1.5, 2.0, 0.6, 1.2, '1', 'N1'))
        self.assertEqual((first['1']['board_x'], first['1']['board_y']), (8.5, 7.0))
        self.assertIsNone(first['MP1']['net'])
        # mirrored and turned a quarter: rotate, then mirror in x
        second = {p['name']: p for p in tables['J2']['pads']}
        self.assertEqual((second['1']['board_x'], second['1']['board_y']), (32.0, 3.5))
        self.assertEqual((second['4']['board_x'], second['4']['board_y']), (32.0, 6.5))
        self.assertTrue(tables['J2']['mirrored'])

    def test_the_placement_is_checked_against_routed_wire_ends(self):
        signals = {'N1': {'contacts': [('J1', '1'), ('J2', '4')],
                          'wires': [(8.5, 7, 20, 7), (20, 7, 32, 6.5)]},
                   'N2': {'contacts': [('J2', '1')], 'wires': [(0, 0, 1, 1)]}}
        pads = {p['name']: p for p in
                inspect_design.pads(self.board(signals=signals), ['J2'])['J2']['pads']}
        self.assertEqual(pads['4']['wire_ends_on_pad'], 1)
        self.assertEqual(pads['1']['wire_ends_on_pad'], 0)    # netted, no wire reaches it
        self.assertIsNone(pads['2']['wire_ends_on_pad'])       # no net: nothing to check

    def test_an_unknown_reference_is_an_error_not_an_empty_table(self):
        with self.assertRaisesRegex(inspect_design.DesignError, "'J9'"):
            inspect_design.pads(self.board(), ['J9'])

    def test_outline_box_follows_arcs(self):
        self.assertEqual(inspect_design.outline(self.board())['box_mm'], [0, 0, 40, 20])
        bulge = ('<wire x1="0" y1="0" x2="10" y2="0" width="0" layer="20" curve="-180"/>'
                 '<wire x1="10" y1="0" x2="0" y2="0" width="0" layer="20"/>')
        report = inspect_design.outline(self.board(plain=bulge))
        self.assertEqual(report['box_mm'], [0, 0, 10, 5])
        self.assertEqual((report['curved_wires'], report['shapes']), (1, {'wire': 2}))
        other_way = bulge.replace('-180', '180')
        self.assertEqual(inspect_design.outline(self.board(plain=other_way))['box_mm'],
                         [0, -5, 10, 0])

    def test_stack_pairs_the_two_numberings_by_position(self):
        report = inspect_design.stack(self.board())
        self.assertEqual(report['layerSetup'], '(1+2*63+64)')
        self.assertEqual(report['setup_stack'], [1, 2, 63, 64])
        self.assertEqual([(r['setup_number'], r['table_number'], r['copper'])
                          for r in report['by_position']],
                         [(1, 1, 'F.Cu'), (2, 2, 'In1.Cu'), (63, 303, 'In2.Cu'),
                          (64, 304, 'B.Cu')])
        # J1 top (5 pads), J2 mirrored (5 pads on the other face); holes have none
        self.assertEqual(report['in_use']['smd_pads_by_face'], {'bottom': 5, 'top': 5})

    def test_a_blind_via_stack_is_read_by_the_one_stack_reader(self):
        report = inspect_design.stack(self.board(setup='[2:1+2*63+64:63]'))
        self.assertEqual(report['setup_stack'], [1, 2, 63, 64])
        refused = inspect_design.stack(self.board(setup='(1+2:63+64)'))
        self.assertIsNone(refused['setup_stack'])
        self.assertIn('not a stack', refused['setup_problem'])

    def test_rules_are_reported_as_written(self):
        report = inspect_design.rules(self.board())
        self.assertEqual(report['name'], 'made up rules')
        self.assertEqual(report['params']['mtCopper'], '0.035mm 0.035mm')
        self.assertEqual(report['params']['mdWireWire'], '6mil')

    def test_restricts_at_package_and_board_level(self):
        plain = (fixture.OUTLINE
                 + '<rectangle x1="1" y1="1" x2="3" y2="4" layer="41" restrictlayers="1,64"/>'
                 + '<wire x1="0" y1="0" x2="5" y2="0" width="0.2" layer="42"/>')
        rows = inspect_design.restricts(self.board(plain=plain))
        level = [(r['owner'], r['form'], r['layer'], r['restrictlayers'], r['kind'],
                  r['copper']) for r in rows]
        self.assertEqual(level, [
            ('board', 'rectangle', '41', '1,64', 'copper', ['F.Cu', 'B.Cu']),
            ('board', 'wire', '42', None, 'copper', ['B.Cu']),
            ('package', 'circle', '41', '1,64', 'copper', ['F.Cu', 'B.Cu']),
            ('package', 'circle', '43', None, 'via', ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu']),
            ('package', 'circle', '41', '1', 'copper', ['F.Cu']),
        ])
        self.assertEqual(rows[0]['box_mm'], [1, 1, 3, 4])
        top_only = rows[4]
        self.assertEqual(top_only['instances'], [
            {'element': 'H1', 'mirrored': False, 'copper': ['F.Cu']},
            {'element': 'H2', 'mirrored': True, 'copper': ['B.Cu']}])

    def test_a_restrict_that_cannot_be_resolved_is_listed_with_the_reason(self):
        plain = ('<circle x="0" y="0" radius="1" width="0" layer="41" restrictlayers="7"/>'
                 '<circle x="0" y="0" radius="1" width="0" layer="43" restrictlayers="1"/>'
                 '<circle x="0" y="0" radius="1" width="0" layer="41" restrictlayers="2"/>')
        rows = inspect_design.restricts(self.board(plain=plain, packages=fixture.connector()))
        self.assertIn('not in the stack', rows[0]['unresolved'])
        self.assertIsNone(rows[0]['copper'])
        self.assertIn('via restrict', rows[1]['unresolved'])
        # an inner layer is a layer: listed, where the importer would refuse it
        self.assertEqual((rows[2]['copper'], rows[2]['unresolved']), (['In1.Cu'], None))
        no_stack = inspect_design.restricts(self.board(plain=plain, setup=''))
        self.assertTrue(all('no layerSetup' in r['unresolved'] for r in no_stack))


class CommandTest(_Files):

    def test_summary_is_json_bound_to_the_input_hash(self):
        payload = fixture.archive(fixture.schematic(), fixture.board())
        path = self.write('a.f3z', payload)
        code, out, _ = self.run_main(path)
        report = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(report['source']['sha256'], hashlib.sha256(payload).hexdigest())
        self.assertEqual(report['summary']['schematic']['parts'], 3)
        self.assertEqual(report['summary']['board']['elements'], 4)
        self.assertEqual(report['summary']['board']['restrict_shapes'], 3)
        self.assertNotIn('parts', report)

    def test_all_lists_every_section_the_file_has(self):
        path = self.write('a.f3z', fixture.archive(fixture.schematic(), fixture.board()))
        code, out, _ = self.run_main(path, '--all', '--pads', 'J1')
        report = json.loads(out)
        self.assertEqual(code, 0)
        for section in ('parts', 'nets', 'sheets', 'text', 'elements', 'outline', 'stack',
                        'rules', 'restricts', 'pads', 'mirror_convention'):
            self.assertIn(section, report)
        only_schematic = self.write('s.fsch', fixture.container('schematic', fixture.schematic()))
        code, out, _ = self.run_main(only_schematic, '--all')
        self.assertEqual(code, 0)
        self.assertNotIn('elements', json.loads(out))

    def test_stdout_is_ascii_and_a_report_file_is_utf8(self):
        path = self.write('s.sch', fixture.schematic(notes=('Größe',)))
        code, out, _ = self.run_main(path, '--text')
        self.assertEqual(code, 0)
        out.encode('ascii')
        self.assertEqual(json.loads(out)['text'][0]['text'], 'Größe')
        target = self.tmp / 'report.json'
        code, out, _ = self.run_main(path, '--text', '--out', target)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {'written': str(target.resolve())})
        self.assertIn('Größe', target.read_bytes().decode('utf-8'))

    def test_bad_input_and_wrong_question_exit_2(self):
        code, out, err = self.run_main(self.write('x.bin', b'\x00garbage'))
        self.assertEqual((code, out), (2, ''))
        self.assertIn('inspect_design:', err)
        schematic = self.write('s.sch', fixture.schematic())
        self.assertEqual(self.run_main(schematic, '--elements')[0], 2)
        board = self.write('b.brd', fixture.board())
        self.assertEqual(self.run_main(board, '--pads', 'NOPE')[0], 2)

    def test_the_input_is_never_written(self):
        payload = fixture.board()
        path = self.write('b.brd', payload)
        code, _, err = self.run_main(path, '--out', path)
        self.assertEqual(code, 2)
        self.assertIn('never written', err)
        self.run_main(path, '--all')
        self.assertEqual(path.read_bytes(), payload)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ['b.brd'])


if __name__ == '__main__':
    unittest.main()

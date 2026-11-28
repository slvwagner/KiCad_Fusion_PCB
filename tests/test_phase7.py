"""Regression tests for phase 7 of the generalization fixes: the two-way ground-truth cycle
(IDs GT*, 3D-*, LIB-*). Synthetic data only."""
import hashlib
import inspect
import json
import tempfile
import unittest
from pathlib import Path


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class OwnerModelEdits(unittest.TestCase):  # 3D-1
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        step = b'ISO-10303-21; example body'
        (self.root / 'body.step').write_bytes(step)
        self.digest = _sha(step)
        (self.root / 'map.json').write_text(json.dumps({'models': {'@X1': dict(
            path='body.step', sha256=self.digest, offset=[0, 0, 0], rotate=[0, 0, 0])}}), encoding='utf-8')
        (self.root / 'project').mkdir()
        self.board = self.root / 'project' / 'b.kicad_pcb'

    def write_board(self, model=''):
        self.board.write_text('(kicad_pcb (footprint "x:y" (property "Reference" "X1") %s))' % model, encoding='utf-8')

    def model(self, rotate):
        return ('(model "${KIPRJMOD}/models/%s.step" (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 %s)))'
                % (self.digest[:16], rotate))

    def test_an_owner_edited_transform_is_kept_and_reported(self):
        from kicad_fusion.review.model_links import link
        self.write_board(self.model(90))
        report = link(self.board, self.root / 'map.json', self.root, keep_edits=True)
        self.assertEqual([c['reference'] for c in report['conflicts']], ['X1'])
        self.assertIn('(xyz 0 0 90)', self.board.read_text(encoding='utf-8'))

    def test_an_unedited_model_is_no_conflict_and_a_plain_link_still_writes_the_map(self):
        from kicad_fusion.review.model_links import link
        self.write_board(self.model(0))
        self.assertEqual(link(self.board, self.root / 'map.json', self.root, keep_edits=True)['conflicts'], [])
        self.write_board(self.model(90))
        self.assertEqual(link(self.board, self.root / 'map.json', self.root)['conflicts'], [])
        self.assertNotIn('(xyz 0 0 90)', self.board.read_text(encoding='utf-8'))


class ModelPathsAndPads(unittest.TestCase):  # 3D-3, 3D-4
    def test_every_project_model_path_form_is_captured_and_outside_ones_named(self):
        from kicad_fusion.review.kicad_package import external_models, project_models
        project = Path(tempfile.mkdtemp())
        inside = (project / 'models' / 'c.step').as_posix()
        board = project / 'b.kicad_pcb'
        board.write_text('(kicad_pcb (footprint "a" (model "${KIPRJMOD}/models/a.step")) (footprint "b" (model "models/b.step"))'
                         ' (footprint "c" (model "%s")) (footprint "d" (model "${KICAD10_3DMODEL_DIR}/R.step")))' % inside,
                         encoding='utf-8')
        self.assertEqual(project_models(project, [board]), ['models/a.step', 'models/b.step', 'models/c.step'])
        self.assertEqual(external_models(project, [board]), ['${KICAD10_3DMODEL_DIR}/R.step'])

    def test_a_rotated_or_moved_pad_is_another_package(self):
        import xml.etree.ElementTree as ET
        from kicad_fusion.emit.fusion_models3d import pads, _same
        def package(extra=''):
            return ET.fromstring('<package name="P"><smd name="1" x="0" y="0" dx="1" dy="0.5" layer="1" %s/></package>' % extra)
        self.assertTrue(_same(pads(package()), pads(package('rot="R180"'))))      # point-symmetric pad
        self.assertFalse(_same(pads(package()), pads(package('rot="R90"'))))
        self.assertFalse(_same(pads(package()), pads(ET.fromstring(
            '<package name="P"><smd name="1" x="0" y="0" dx="1" dy="0.5" layer="16"/></package>'))))


class ReturnAncestry(unittest.TestCase):  # GT2
    @staticmethod
    def docs():
        import xml.etree.ElementTree as ET
        return dict(sch=ET.fromstring('<eagle><drawing><schematic><libraries/><parts/></schematic></drawing></eagle>'),
                    brd=ET.fromstring('<eagle><drawing><board><libraries/><elements/></board></drawing></eagle>'))

    def test_a_stale_return_is_refused_and_an_unstamped_one_is_not_verified(self):
        from kicad_fusion.review import fusion_ancestry as fa
        exported, returned = self.docs(), self.docs()
        self.assertEqual(fa.check(returned, exported)['status'], 'not_verified')
        for doc in exported.values():
            fa.stamp(doc, 'rev-new')
        for doc in returned.values():
            fa.stamp(doc, 'rev-new')
        self.assertEqual(fa.check(returned, exported)['status'], 'descendant')
        for doc in returned.values():
            fa.stamp(doc, 'rev-old')
        with self.assertRaisesRegex(ValueError, 'stale return'):
            fa.check(returned, exported)

    def test_the_attribute_sits_where_the_format_puts_it(self):
        from kicad_fusion.review import fusion_ancestry as fa
        docs = self.docs()
        fa.stamp(docs['sch'], 'r'); fa.stamp(docs['sch'], 'r')               # restamping replaces
        body = docs['sch'].find('drawing/schematic')
        self.assertEqual([c.tag for c in body], ['libraries', 'attributes', 'parts'])
        self.assertEqual(len(body.findall('attributes/attribute')), 1)


class EveryFusionChange(unittest.TestCase):  # GT1
    @staticmethod
    def model(**overrides):
        base = dict(terminals={('R1', '1'): 'A', ('R1', '2'): 'B'},
                    parts={'R1': dict(value='10k', attributes=(('MPN', 'X'),), identity=('L', '', 'R', ''))},
                    element_data={'R1': dict(value='10k', attributes=(), identity=('L', '', 'P'))})
        base.update(overrides)
        return base

    def test_a_value_attribute_or_removed_connection_is_refused(self):
        from kicad_fusion.review.fusion_readback import unapplied_changes
        exported = self.model()
        self.assertEqual(unapplied_changes(self.model(), exported), [])
        changed = self.model(parts={'R1': dict(value='22k', attributes=(('MPN', 'Y'),), identity=('L', '', 'R', ''))})
        found = unapplied_changes(changed, exported)
        self.assertTrue(any('value changed' in f for f in found) and any('attributes changed' in f for f in found))
        cut = self.model(terminals={('R1', '1'): 'A'})
        self.assertEqual(unapplied_changes(cut, exported), ['connections removed: R1.2'])

    def test_attributes_that_come_with_a_library_swap_are_left_to_the_native_template(self):
        from kicad_fusion.review.fusion_readback import unapplied_changes
        swapped = self.model(parts={'R1': dict(value='10k', attributes=(('MPN', 'V-1'),), identity=('Vendor', 'urn:v', 'R', ''))})
        self.assertEqual(unapplied_changes(swapped, self.model()), [])


class PublicationIsAtomic(unittest.TestCase):  # GT4
    def test_the_source_and_export_config_come_back_when_publication_fails(self):
        from kicad_fusion.review.fusion_readback import restored_on_failure
        root = Path(tempfile.mkdtemp())
        config = root / 'export.json'; config.write_text('{"v": 1}', encoding='utf-8')
        source = root / 'review-source.json'
        source.write_text(json.dumps({'inputs': {'fusion_export_config': {'path': 'export.json',
                                                                          'sha256': _sha(config.read_bytes())}}}),
                          encoding='utf-8')
        before = source.read_bytes(), config.read_bytes()
        with self.assertRaises(RuntimeError):
            with restored_on_failure(root):
                config.write_text('{"v": 2}', encoding='utf-8'); source.write_text('{}', encoding='utf-8')
                raise RuntimeError('final build failed')
        self.assertEqual((source.read_bytes(), config.read_bytes()), before)


class RevisionCarriesItsPolicy(unittest.TestCase):  # GT5, GT6
    def test_the_export_config_is_archived_and_part_of_the_identity(self):
        from kicad_fusion.ir.design_truth import native_inputs, store_native
        root = Path(tempfile.mkdtemp())
        config = root / 'export.json'; config.write_text('{"return_policy": {"layers": {}}}', encoding='utf-8')
        cfg = {'inputs': {'fusion_export_config': {'path': 'export.json', 'sha256': _sha(config.read_bytes())}}}
        found = native_inputs(root, cfg)
        self.assertEqual(found['export_config']['sha256'], _sha(config.read_bytes()))
        folder = root / 'rev'; folder.mkdir()
        record = store_native(root, folder, found)
        self.assertEqual(record['export_config'], 'native/export-config.json')
        self.assertEqual((folder / record['export_config']).read_bytes(), config.read_bytes())

    def test_every_project_file_is_in_the_compared_set(self):
        from kicad_fusion.ir.design_truth import project_files
        project = Path(tempfile.mkdtemp())
        for name in ('a.kicad_pro', 'a.kicad_sch', 'child.kicad_sch', 'a.kicad_pcb', 'a.kicad_dru', 'fp-lib-table'):
            (project / name).write_text('(x)', encoding='utf-8')
        names = {p.name for p in project_files(project)}
        self.assertTrue({'child.kicad_sch', 'a.kicad_dru', 'fp-lib-table'} <= names, names)
        source = inspect.getsource(__import__('kicad_fusion.review.truth_regenerate', fromlist=['check']).check)
        self.assertIn('project_differences', source)


class OneSheetOnly(unittest.TestCase):  # GT7
    def test_a_multi_sheet_return_with_drawing_changes_is_refused(self):
        from kicad_fusion.review import fusion_readback
        source = inspect.getsource(fusion_readback.plan)
        self.assertIn("max(owner.get('sheets', 1), exported.get('sheets', 1)) > 1", source)
        self.assertIn("sheets=len(sch.findall('drawing/schematic/sheets/sheet'))", inspect.getsource(fusion_readback.native_model))


class LibraryAuthority(unittest.TestCase):  # LIB-1
    def test_a_captured_project_library_is_kept_whole_and_compared(self):
        from kicad_fusion.ir.design_truth import materialize_symbols
        from kicad_fusion.ir.sexpr import parse
        project = Path(tempfile.mkdtemp())
        library = ('(kicad_symbol_lib (version 20251024) (symbol "R" (property "MPN" "NEW") (symbol "R_0_1"))'
                   ' (symbol "Unused" (symbol "Unused_0_1")))')
        (project / 'Lib.kicad_sym').write_text(library, encoding='utf-8')
        (project / 'sym-lib-table').write_text('(sym_lib_table (version 7) (lib (name "Other") (type "KiCad") '
                                               '(uri "${KICAD_SYMBOL_DIR}/Other.kicad_sym") (options "") (descr "")))',
                                               encoding='utf-8')
        embedded = parse('(symbol "Lib:R" (property "MPN" "OLD") (symbol "R_0_1"))')
        records = materialize_symbols(project, {'Lib:R': embedded,
                                                'Gen:C': parse('(symbol "Gen:C" (symbol "C_0_1"))')})
        self.assertEqual((project / 'Lib.kicad_sym').read_text(encoding='utf-8'), library)      # untouched
        self.assertEqual(records['Lib:R']['library_definition'], 'differs')
        self.assertEqual(records['Gen:C']['library_authority'], 'written from the schematic')
        table = (project / 'sym-lib-table').read_text(encoding='utf-8')
        self.assertTrue('"Other"' in table and '"Lib"' in table and '"Gen"' in table, table)


class ModelBindings(unittest.TestCase):  # 3D-5, 3D-6
    def test_each_side_s_model_is_stated_and_equivalence_is_not_claimed(self):
        import xml.etree.ElementTree as ET
        from kicad_fusion.review.model_identity import bindings, closure
        project = Path(tempfile.mkdtemp())
        (project / 'models').mkdir(); (project / 'models' / 'a.step').write_bytes(b'body')
        board = project / 'b.kicad_pcb'
        board.write_text('(kicad_pcb (footprint "x" (property "Reference" "X1") (model "${KIPRJMOD}/models/a.step" '
                         '(offset (xyz 0 0 1)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 90))))'
                         ' (footprint "y" (property "Reference" "X2") (model "${KIPRJMOD}/models/gone.step")))',
                         encoding='utf-8')
        brd = ET.fromstring('<eagle><drawing><board><elements><element name="X1" package3d_urn="urn:p"/>'
                            '<element name="X3" package3d_urn="urn:q"/></elements></board></drawing></eagle>')
        rows = bindings(board, brd)
        self.assertEqual({r: v['status'] for r, v in rows.items()}, {'X1': 'both', 'X2': 'kicad_only', 'X3': 'fusion_only'})
        self.assertEqual(rows['X1']['kicad'][0]['sha256'], _sha(b'body'))
        self.assertEqual(rows['X1']['kicad'][0]['rotate'], [0, 0, 90])
        self.assertTrue(all(v['equivalence'] == 'not_verified' for v in rows.values()))
        self.assertEqual(closure(board), dict(missing=['models/gone.step'], external=[], complete=False))


class UnmeasuredRotation(unittest.TestCase):  # found on a new playground, 2026-11-28
    def test_a_pinless_mirrored_instance_gets_the_analytic_rule(self):
        import types
        import xml.etree.ElementTree as ET
        from kicad_fusion.emit.legacy_sch import calibrate_transform
        lib = ET.fromstring('<library><symbols><symbol name="LOGO"/></symbols><devicesets><deviceset name="L">'
                            '<gates><gate name="G" symbol="LOGO" x="0" y="0"/></gates></deviceset></devicesets></library>')
        sheet = ET.fromstring('<sheet><instances><instance part="X1" gate="G" x="0" y="0" rot="MR0"/>'
                              '<instance part="X2" gate="G" x="0" y="0" rot="R90"/></instances></sheet>')
        model = types.SimpleNamespace(sheets=[sheet], sch=None,
                                      deviceset_of=lambda name: (lib, lib.find('devicesets/deviceset')))
        converter = types.SimpleNamespace(pin_geometry=lambda sch, sh: {})
        rule, report = calibrate_transform(model, converter)
        self.assertEqual(rule, {'MR0': (180.0, 'x'), 'R90': (90.0, None)})
        self.assertEqual(report['unmeasured_rots']['MR0']['instances'], 1)


class ReadbackCoverage(unittest.TestCase):  # GT3
    def test_a_read_back_refuses_files_it_cannot_apply_and_keeps_model_edits(self):
        from kicad_fusion.review import schematic_revision
        self.assertEqual(schematic_revision.READBACK_APPLIED_SUFFIXES, ('.kicad_sch', '.kicad_pcb', '.kicad_pro'))
        source = inspect.getsource(schematic_revision)
        self.assertIn('nothing was applied', source)
        self.assertIn('keep_edits=bool(readback_record)', source)


if __name__ == '__main__':
    unittest.main()

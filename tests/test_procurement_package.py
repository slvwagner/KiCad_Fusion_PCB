"""The procurement layer (BOM, CPL, order package) over synthetic boards.

Every law through a known good case and its finding case: doubled values
recorded, bare-PCB exclusion computed, reference agreement asserted, the
package's reverse checker, the unknown-is-not-free law, order-ready gates.
"""
import csv
import hashlib
import json
import zipfile
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.procurement import bom, cpl, package

PROFILE = {'currency': 'EUR', 'bom_template': 'jlcpcb'}


def fp(ref, *, value='', package='PKG:P', layer='F.Cu', rot=None, dnp=False,
       pads=True, np_only=False, count=1, mpn=None):
    at = f'(at 50.0 40.0 {rot})' if rot is not None else '(at 50.0 40.0)'
    pad_rows = ''
    if pads and not np_only:
        pad_rows = (f'(pad "1" thru_hole circle (at 0 0) (size 1.2 1.2)'
                    f' (drill 0.8) (layers "*.Cu" "*.Mask") (net "SIG")')
        # close paren of the pad node:
        pad_rows += ')\n'
    elif np_only:
        pad_rows = (f'(pad "9" np_thru_hole circle (at 0 0) (size 2.2 2.2)'
                    f' (drill 2) (layers "*.Mask"))\n')
    mpn_row = f'(property "MPN" "{mpn}")\n' if mpn else ''
    return (f'(footprint "{package}" (layer "{layer}") {at}\n'
            f'(property "Reference" "{ref}")\n'
            f'(property "Value" "{value}")\n'
            + mpn_row +
            f'(attr exclude_from_boms{" dnp" if dnp else ""})\n'
            + pad_rows + ')\n')


def board(*elements):
    return ('(kicad_pcb (version 20240108) (generator test)\n'
            + '\n'.join(elements) + ')\n')


class BomTests(unittest.TestCase):
    def test_rows_populate_dnp_and_bare_pcb(self):
        data = bom.bom_rows(self.write(board(
            fp('J1', value='CONN_4P_EXAMPLE', rot=0),
            fp('U1', value='1.5MM_FID1.5MM_FID', np_only=True),
        )))
        self.assertEqual(len(data), 2)
        by_ref = {r['ref']: r for r in data}
        self.assertEqual(by_ref['J1']['population'], 'POPULATE')
        self.assertEqual(by_ref['U1']['bare_pcb_feature'], True)

    def write(self, text):
        path = Path(tempfile.mkdtemp(prefix='bom-')) / 'b.kicad_pcb'
        path.write_text(text, encoding='utf-8')
        return path

    def test_doubled_value_recorded_and_deduplicated(self):
        data = bom.bom_rows(self.write(board(
            fp('J1', value='B10B-PH-SM4-TBB10B-PH-SM4-TB'))))
        self.assertEqual(data[0]['doubling'], 'B10B-PH-SM4-TB')
        grouped = bom.groups(data)[0]
        self.assertEqual(grouped[0]['comment'], 'B10B-PH-SM4-TB')
        self.assertEqual(grouped[0]['value_deduplicated_refs'], ['J1'])

    def test_undoubled_value_passes_through(self):
        data = bom.bom_rows(self.write(board(fp('J1', value='CONN_4P_EXAMPLE'))))
        self.assertIsNone(data[0]['doubling'])
        self.assertEqual(bom.comment_of(data[0]), 'CONN_4P_EXAMPLE')

    def test_mpn_wins_the_comment(self):
        data = bom.bom_rows(self.write(board(fp('J1', value='X', mpn='M-1'))))
        self.assertEqual(bom.comment_of(data[0]), 'M-1')

    def test_property_value_is_the_second_atom_not_the_last_child(self):
        # measured live: '(property "Value" "5499786-1_TE" (at ...) (effects
        # ...))' — a later-child read pulled the effects node into the Comment
        text = ('(footprint "PKG:P" (layer "F.Cu") (at 50 40)\n'
                '(property "Reference" "J3")\n'
                '(property "Value" "5499786-1_TE_CONNECTIVITY" (at 0 0 90)'
                ' (effects (font (size 1.1684 1.1684) (thickness 0.1016))))\n'
                '(pad "1" thru_hole circle (at 0 0) (size 1.2 1.2)'
                ' (drill 0.8) (layers "*.Cu" "*.Mask") (net "SIG"))\n)\n')
        data = bom.bom_rows(self.write(board(text)))
        self.assertEqual(data[0]['value'], '5499786-1_TE_CONNECTIVITY')

    def test_groups_consolidate_by_comment_footprint_side(self):
        data = bom.bom_rows(self.write(board(
            fp('J1', value='CONN_4P_EXAMPLE'),
            fp('J2', value='CONN_4P_EXAMPLE'),
            fp('J5', value='CONN_4P_EXAMPLE', layer='B.Cu'))))
        grouped, bare, dnp = bom.groups(data)
        self.assertEqual(len(grouped), 2)
        self.assertEqual([g['quantity'] for g in grouped], [1, 2])
        self.assertEqual(grouped[-1]['designators'], 'J1,J2')

    def test_assembly_references(self):
        refs, sides = bom.assembly_references(self.write(board(
            fp('J1', value='A'), fp('U1', value='fid', np_only=True))))
        self.assertEqual(refs, ['J1'])
        self.assertEqual(sides, {'J1': 'top'})


class CplTests(unittest.TestCase):
    def test_rows_with_mm_suffix_rotation_and_face(self):
        rows = cpl.cpl_rows(self.write_b(board(
            fp('J1', value='A'), fp('J5', value='B', layer='B.Cu', rot=90),
            fp('U1', value='fid', np_only=True),
            fp('J9', value='D', dnp=True))))
        # the file's degrees modulo 360, no corrections; DNP excluded
        self.assertEqual([(r['designator'], r['layer'], r['rotation'])
                          for r in rows],
                         [('J5', 'Bottom', 90), ('J1', 'Top', 0)])
        self.assertTrue(rows[0]['mid_x_mm'].endswith('mm'))

    def write_b(self, text):
        path = Path(tempfile.mkdtemp(prefix='cpl-')) / 'c.kicad_pcb'
        path.write_text(text, encoding='utf-8')
        return path

    def test_csv_columns_exact(self):
        rows = cpl.cpl_rows(self.write_b(board(fp('J1', value='A'))))
        text = cpl.cpl_csv(rows)
        self.assertEqual(text.split('\r\n')[0], 'Designator,Mid X,Mid Y,Layer,Rotation')


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='order-'))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build_pkg(self, *elements, **kw):
        board = self.tmp / 'board.kicad_pcb'
        board.write_text(board_text(*elements), encoding='utf-8')
        kw.setdefault('title', 'Trial')
        kw.setdefault('boards', 1)
        kw.setdefault('manufacturer', {'currency': 'EUR', 'bom_template': 'jlcpcb'})
        kw.setdefault('quantity_basis', 'per-board planning baseline')
        return package.build(board, self.tmp / 'pkg',
                             release_id='TEST-Q001', **kw)

    def test_package_round_trip_and_zip(self):
        record = self.build_pkg(fp('J1', value='CONN_4P_EXAMPLE'),
                                fp('J2', value='CONN_4P_EXAMPLE'),
                                fp('U1', value='fid', np_only=True))
        self.assertFalse(record['order_ready'], 'no selections, gates not ready')
        self.assertEqual(record['assembly_references'], 2)
        self.assertEqual(record['bare_pcb_features'], 1)
        out = self.tmp / 'pkg'
        with (out / 'purchase-plan.csv').open(encoding='utf-8', newline='') as fh:
            plan = list(csv.DictReader(fh))
        self.assertEqual(len(plan), 1)  # J1+J2 merged
        self.assertEqual(plan[0]['References'], 'J1,J2')
        self.assertEqual(plan[0]['Required_quantity'], '2')
        self.assertEqual(plan[0]['Order_quantity'], '2')
        self.assertEqual(plan[0]['Unit_price_net'], '')  # unpriced, not zero
        bom_csv = (out / 'JLCPCB-BOM.csv').read_text(encoding='utf-8-sig')
        self.assertTrue(bom_csv.startswith(
            'Comment,Designator,Footprint,JLCPCB Part #（optional）'))
        self.assertEqual((out / 'SHA256SUMS').read_text(encoding='utf-8')
                         .count('  '), 7, 'one row per file')
        with zipfile.ZipFile(out / 'TEST-Q001-order-package.zip') as z:
            names = z.namelist()
            self.assertIn('purchase-plan.csv', names)
            info = z.getinfo('purchase-plan.csv')
            self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0),
                             'the ZIP is deterministic')
        self.assertIn('not manufacturing approval',
                      (out / 'README.md').read_text(encoding='utf-8'))

    def test_selections_make_units_prices_and_order_ready_path(self):
        record = self.build_pkg(fp('J1', value='CONN4'), fp('J2', value='C'),
                                selections={'J1': {'supplier': 'LCSC',
                                                   'sku': 'C1234',
                                                   'unit_price_net': '0.25'},
                                            'J2': {'supplier': 'LCSC',
                                                   'sku': 'C1234',
                                                   'unit_price_net': '0.25'}},
                                engineering_ready=True,
                                open_review_groups=0)
        out = self.tmp / 'pkg'
        plan = list(csv.DictReader((out / 'purchase-plan.csv')
                                   .open(encoding='utf-8', newline='')))
        self.assertEqual([r['Supplier_SKU'] for r in plan],
                         ['C1234', 'C1234'])
        self.assertEqual([r['Unit_price_net'] for r in plan],
                         ['0.25', '0.25'])
        # order_ready stays False only through the gates the caller left
        self.assertEqual(record['build_check']['consistent'], True)

    def test_price_without_selection_is_a_recorded_error(self):
        report = package.validate_purchase([{'References': 'J1',
                                             'Quantity_per_board': 1,
                                             'Required_quantity': 1,
                                             'Order_quantity': 1,
                                             'Unit_price_net': '1.5'}])
        self.assertFalse(report['consistent'])
        self.assertIn('no supplier selection', ' '.join(report['errors']))

    def test_unselected_with_a_priceless_selection_is_refused(self):
        report = package.validate_purchase([{'References': 'J1',
                                             'Quantity_per_board': 1,
                                             'Required_quantity': 1,
                                             'Order_quantity': 1,
                                             'Supplier_SKU': 'C1234',
                                             'Unit_price_net': ''}])
        self.assertFalse(report['consistent'])
        self.assertIn('unknown, never zero', ' '.join(report['errors']))

    def test_pack_rounding_law(self):
        report = package.validate_purchase([{'References': 'J1',
                                             'Quantity_per_board': 7,
                                             'Board_quantity': 10,
                                             'Required_quantity': 70,
                                             'Spare_quantity': 3,
                                             'Pack_multiple': 25,
                                             'Order_quantity': 75}])
        self.assertTrue(report['consistent'])
        wrong = package.validate_purchase([{'References': 'J1',
                                            'Quantity_per_board': 7,
                                            'Required_quantity': 70,
                                            'Order_quantity': 71}])
        self.assertFalse(wrong['consistent'])
        self.assertIn('pack multiple', ' '.join(wrong['errors']))

    def test_identity_must_equal_cad(self):
        rows = bom.bom_rows(self.tmp / 'none') if False else None
        board = self.tmp / 'pk.kicad_pcb'
        board.write_text(board_text(fp('J1', value='CONN4')), encoding='utf-8')
        rows = bom.bom_rows(board)
        bad = [{'References': 'J1', 'Value': 'WRONG', 'Package': '',
                'Quantity_per_board': 1, 'Required_quantity': 1,
                'Order_quantity': 1}]
        report = package.validate_purchase(bad, bom=rows)
        self.assertFalse(report['consistent'])
        self.assertIn('must equal CAD', ' '.join(report['errors']))

    def test_reference_agreement_is_asserted(self):
        board = self.tmp / 'agree.kicad_pcb'
        board.write_text(board_text(fp('J1', value='CONN4'),
                                    fp('U1', value='fid', np_only=True)),
                         encoding='utf-8')
        # a DNP'd pad footprint would leave CPL and plan disagreeing
        board.write_text(board_text(
            fp('J1', value='CONN4'),
            fp('J2', value='CONN4', dnp=True)),
            encoding='utf-8')
        # DNP excluded from both sides: the agreement still holds
        record = package.build(board, self.tmp / 'pkg2', manufacturer=PROFILE,
                               release_id='T-Q2', boards=1, title='T',
                               quantity_basis='basis')
        self.assertEqual(record['assembly_references'], 1)
        self.assertEqual(record['dnp'], 1)

    def test_doubled_values_carried_to_the_verification(self):
        board = self.tmp / 'dbl.kicad_pcb'
        board.write_text(board_text(
            fp('J1', value='B10B-PH-SM4-TBB10B-PH-SM4-TB')), encoding='utf-8')
        package.build(board, self.tmp / 'pkg3', release_id='T-Q3', boards=1, manufacturer=PROFILE,
                      title='T', quantity_basis='b')
        ver = json.loads((self.tmp / 'pkg3' /
                          'supplier-bom-verification.json').read_text(encoding='utf-8'))
        self.assertEqual(ver['value_doubling_records'],
                         {'J1': ['J1']})
        self.assertFalse(ver['supplier_catalog_identity_verified'])
        self.assertFalse(ver['supplier_upload_checked'])


def board_text(*elements):
    return board(*elements)


if __name__ == '__main__':
    unittest.main()
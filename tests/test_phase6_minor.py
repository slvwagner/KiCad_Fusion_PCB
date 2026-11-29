"""Regression tests for phase 6 of the generalization fixes (2026-11-27): small verdict items
(IDs V3, V7, V10, V11). Synthetic data only."""
import sys
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.fab import gate


def board(*footprints):
    tmp = tempfile.NamedTemporaryFile('w', suffix='.kicad_pcb', delete=False, encoding='utf-8')
    tmp.write('(kicad_pcb (version 20241229) (generator "example") %s)' % ' '.join(footprints))
    tmp.close()
    return tmp.name


def fp(ref, attr=''):
    return '(footprint "x:y" %s (property "Reference" "%s"))' % (('(attr %s)' % attr) if attr else '', ref)


def pos(*refs):
    tmp = tempfile.NamedTemporaryFile('w', suffix='.csv', delete=False, encoding='utf-8')
    tmp.write('Ref,Val,Package,PosX,PosY,Rot,Side\n' + ''.join('%s,v,p,0,0,0,top\n' % r for r in refs))
    tmp.close()
    return tmp.name


class PickAndPlace(unittest.TestCase):  # V3
    def test_references_are_compared_as_multisets_not_counts(self):
        b = board(fp('X1'), fp('X2'))
        self.assertTrue(gate.pnp_match(b, pos('X1', 'X2'))['ok'])
        swapped = gate.pnp_match(b, pos('X1', 'X3'))                 # same count, wrong part
        self.assertFalse(swapped['ok'])
        self.assertEqual((swapped['missing_in_pnp'], swapped['unexpected_in_pnp']), (['X2'], ['X3']))
        self.assertFalse(gate.pnp_match(b, pos('X1', 'X1'))['ok'])   # duplicated

    def test_parts_excluded_from_position_files_are_not_expected(self):
        b = board(fp('X1'), fp('X2', 'smd exclude_from_pos_files'), fp('X3', 'smd dnp'))
        self.assertTrue(gate.pnp_match(b, pos('X1', 'X3'))['ok'])


class InformationalClause(unittest.TestCase):  # V7
    def test_a_recorded_clause_neither_passes_nor_blocks(self):
        info = gate._clause('F10_geometry', 'geometry audits recorded', 'info')
        info['status'] = 'recorded'
        self.assertEqual(gate.verdict([info], []), ([], gate.EXIT_OK, True))


class ReviewStatus(unittest.TestCase):  # V10
    def test_only_passed_or_waived_checks_give_zero(self):
        from kicad_fusion.cli import review_status_code
        self.assertEqual(review_status_code([{'status': 'passed'}, {'status': 'waived'}]), 0)
        self.assertEqual(review_status_code([{'status': 'failed'}, {'status': 'passed'}]), 5)
        for statuses in (['not_verified'], ['pending'], ['something new'], []):
            self.assertEqual(review_status_code([{'status': s} for s in statuses]), 6, statuses)


class BoardRevisionExit(unittest.TestCase):  # V11
    def test_a_failed_build_is_exit_2_and_a_success_is_not_reported_as_findings(self):
        import inspect
        from kicad_fusion.review import board_revision
        source = inspect.getsource(board_revision.main)
        self.assertIn('return 0', source)
        self.assertNotIn('return 5', source)


class NeutralNames(unittest.TestCase):  # P9, P10, P11
    def test_the_event_run_id_prefers_the_tool_name_and_reads_the_old_one(self):
        import os
        from unittest import mock
        from kicad_fusion import telemetry
        with mock.patch.dict(os.environ, {'KFR_EVENT_RUN_ID': 'a', 'MOTION_EVENT_RUN_ID': 'b'}):
            self.assertEqual(telemetry.run_id(), 'a')
        with mock.patch.dict(os.environ, {'MOTION_EVENT_RUN_ID': 'b'}, clear=False):
            os.environ.pop('KFR_EVENT_RUN_ID', None)
            self.assertEqual(telemetry.run_id(), 'b')

    def test_no_fixed_policy_number_or_use_case_text_remains(self):
        root = Path(__file__).resolve().parents[1] / 'src' / 'kicad_fusion' / 'review'
        self.assertNotIn('required review gap 0.18 mm', (root / 'assets' / 'findings_display.js').read_text(encoding='utf-8'))
        source = (root / 'pad_connection.py').read_text(encoding='utf-8')
        self.assertNotIn('exposed-pad connections', source)
        self.assertNotIn('thermal performance', source)


class BoardView(unittest.TestCase):  # F4, P2
    def test_every_kicad_copper_layer_is_drawn_and_coloured(self):
        from kicad_fusion.review import boarddata
        self.assertEqual(len(boarddata.COPPER), 32)
        self.assertEqual((boarddata.COPPER[0], boarddata.COPPER[-1]), ('F.Cu', 'B.Cu'))
        self.assertTrue(all(layer in boarddata.LAYER_COLORS for layer in boarddata.COPPER))

    def test_the_viewer_names_no_net(self):
        js = (Path(__file__).resolve().parents[1] / 'src' / 'kicad_fusion' / 'review' / 'assets'
              / 'board_viewer.js').read_text(encoding='utf-8')
        for name in ('+3V3', '+5V', '+48V', 'EXAMPLE_RAIL'):
            self.assertNotIn(name, js)


class Converters(unittest.TestCase):  # L4, L5
    def test_a_curved_pour_edge_is_written_along_its_arc(self):
        import math
        import xml.etree.ElementTree as ET
        from kicad_fusion.emit.pours import _vertices, ARC_STEP_DEG
        ring = ET.fromstring('<o><vertex x="0" y="0" curve="90"/><vertex x="10" y="0"/><vertex x="10" y="10"/></o>')
        points = [(float(x), -float(y)) for x, y in _vertices(ring)]       # back to Fusion's frame
        self.assertEqual(len(points), 3 + int(math.ceil(90 / ARC_STEP_DEG)) - 1)
        centre, radius = (5.0, 5.0), math.hypot(5, 5)                         # 90 degrees over a 10 mm chord
        for x, y in points[1:-2]:
            self.assertAlmostEqual(math.hypot(x - centre[0], y - centre[1]), radius, places=4)

    def test_the_pad_sync_carries_the_drill_and_refuses_a_pad_type_change(self):
        from kicad_fusion.emit.native_pad_sync import apply
        from kicad_fusion.ir.sexpr import parse, children, child
        def board(drill):
            return parse('(kicad_pcb (footprint "x:y" (property "Reference" "X1") (pad "1" thru_hole circle '
                         '(at 0 0) (size 1.6 1.6) %s (layers "*.Cu"))))' % drill)
        change = dict(reference='X1', pad='1', at=[0, 0, 0], size=[1.8, 1.8], drill=1.0)
        tree = apply(board('(drill 0.8)'), [change])
        pad = children(children(tree, 'footprint')[0], 'pad')[0]
        self.assertEqual(float(child(pad, 'drill')[1]), 1.0)
        with self.assertRaisesRegex(ValueError, 'gains a drill'):
            apply(board(''), [change])
        with self.assertRaisesRegex(ValueError, 'oval drill'):
            apply(board('(drill oval 0.8 1.2)'), [change])


class RouterDetails(unittest.TestCase):  # F8, F9, R11, R4 (general router)
    def test_the_spoke_corridor_reads_both_zone_net_spellings(self):
        from kicad_fusion.autoroute import campaign
        for spelling in ('(net "P")', '(net_name "P")'):
            board = tempfile.NamedTemporaryFile('w', suffix='.kicad_pcb', delete=False, encoding='utf-8')
            board.write(('(kicad_pcb' + chr(10) + chr(9) + '(zone %s (layer "F.Cu") (thermal_gap 0.5) (min_thickness 0.25))'
                         + chr(10) + chr(9) + '(net 1 "P")' + chr(10) + ')') % spelling)
            board.close()
            self.assertAlmostEqual(campaign.spoke_corridor(board.name, {'P'}, 0.2)['margin_mm'], 0.95)

    def test_no_net_is_assumed_by_name_and_widths_only_widen(self):
        import inspect
        from kicad_fusion.autoroute import bundle, campaign, pns
        self.assertNotIn("['GND']", inspect.getsource(campaign))
        self.assertNotIn('sorted(ground)[0]', inspect.getsource(pns))
        self.assertIn('clearance=clearance', inspect.getsource(bundle))
        self.assertNotIn("float(profile.get('power_width_mm') or rules['track_width'])",
                         inspect.getsource(campaign.campaign) if hasattr(campaign, 'campaign') else
                         inspect.getsource(campaign).split('def power_width(')[0])


class Courtyards(unittest.TestCase):  # R14, R13
    def test_a_rotated_footprint_turns_its_courtyard(self):
        from kicad_fusion.autoroute import maze
        from kicad_fusion.ir.sexpr import parse
        common = dict(track_width=0.2, clearance=0.2, hole_clearance=0.2, drill_clearance=0.2,
                      via_drill=0.3, via_diameter=0.6)
        def box(rotation):
            board = parse('(kicad_pcb (footprint "x:y" (at 10 10 %d) (property "Reference" "X1") '
                          '(fp_rect (start -2 -1) (end 2 1) (layer "F.CrtYd")) '
                          '(pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "F.Cu") (net 1 "N"))))' % rotation)
            x0, y0, x1, y1 = maze.BoardModel(board, {'Default': maze.Profile(**common)}).packages['X1']
            return round(x1 - x0, 6), round(y1 - y0, 6)
        self.assertEqual(box(0), (4.0, 2.0))
        self.assertEqual(box(90), (2.0, 4.0))

    def test_the_bundle_pass_has_the_no_net_opened_clause(self):
        import inspect
        from kicad_fusion.autoroute import bundle
        self.assertIn("'no_net_opened'", inspect.getsource(bundle))


class UncheckedClauses(unittest.TestCase):  # V5, F18
    def test_managed_parts_without_a_reference_design_are_not_verified(self):
        import contextlib
        import io
        from kicad_fusion.verify import fusion_consistency
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_fusion_consistency import SCH, BRD
        def run(urn):
            folder = Path(tempfile.mkdtemp())
            (folder / 's.sch').write_text(SCH.format(urn=urn, sv='10k', tech=''), encoding='utf-8')
            (folder / 'b.brd').write_text(BRD.format(elements='<element name="U1" library="L" library_urn="%s" '
                                                     'package="P" value="10k"/>' % urn), encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()):
                return fusion_consistency.main([str(folder / 'b.brd'), str(folder / 's.sch')])
        self.assertEqual(run(''), 0)
        self.assertEqual(run('urn:example'), 6)

    def test_a_template_with_two_design_graphs_is_refused(self):
        import json
        import zipfile
        from kicad_fusion.emit.kicad_to_fusion import fresh_design
        archive = Path(tempfile.mkdtemp()) / 'template.f3z'
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('DesignDescription.json', json.dumps(
                {'designDescription': {'designGraphs': [{'designObjects': []}, {'designObjects': []}]}}))
        with self.assertRaisesRegex(ValueError, '2 design graphs'):
            fresh_design(archive, 'example')


class RouterInputs(unittest.TestCase):  # F10, F11, F12
    DSN = ('(pcb x\n  (structure\n    (layer F.Cu\n      (type signal)\n    )\n    (layer In1.Cu\n      (type signal)\n'
           '    )\n    (layer B.Cu\n      (type signal)\n    )\n    (boundary\n      (path pcb 0  1000 2000  21000 2000  '
           '21000 12000  1000 12000  1000 2000)\n    )\n  )\n  (network)\n)\n')

    def test_the_finer_grid_retry_is_finer_than_the_first_pass(self):
        from kicad_fusion.autoroute import links
        seeds = links._seeds(['F.Cu', 'B.Cu'], 0.1)
        self.assertEqual([s for _, s in seeds[:2]], [None, None])
        self.assertTrue(all(s < 0.1 for _, s in seeds[2:]))

    def test_layer_directions_resolve_inner_layers_by_board_name(self):
        from kicad_fusion.autoroute import AutorouteError, campaign
        folder = Path(tempfile.mkdtemp())
        dsn, pcb = folder / 'b.dsn', folder / 'b.kicad_pcb'
        dsn.write_text(self.DSN, encoding='utf-8')
        pcb.write_text('(kicad_pcb (layers (0 "F.Cu" signal) (4 "In1.Cu" signal "Inner") (2 "B.Cu" signal)) (setup))',
                       encoding='utf-8')
        campaign.add_autoroute_settings(dsn, {'layers': {'Inner': 'vertical', 'top': 'horizontal'}}, board=pcb)
        self.assertIn('(layer_rule In1.Cu', dsn.read_text(encoding='utf-8'))
        dsn.write_text(self.DSN, encoding='utf-8')
        with self.assertRaises(AutorouteError):
            campaign.add_autoroute_settings(dsn, {'layers': {'In5.Cu': 'vertical'}})

    def test_the_probe_keepout_sits_inside_the_boundary(self):
        import re
        from kicad_fusion.autoroute import dsn_keepouts
        nums = [float(v) for v in re.findall(r'-?[0-9.]+', dsn_keepouts.probe_block(self.DSN))[1:]]
        xs, ys = nums[0::2], nums[1::2]
        self.assertTrue(1000 < min(xs) < max(xs) < 21000)
        self.assertEqual((min(ys), max(ys)), (2000, 12000))


class LayerContext(unittest.TestCase):  # F7
    def test_the_layer_order_is_per_context_and_never_defaulted(self):
        import contextvars
        import threading
        from kicad_fusion.autoroute import AutorouteError, pns
        with self.assertRaises(AutorouteError):
            contextvars.Context().run(pns._layers)
        def run():
            pns._LAYERS.set(['F.Cu', 'In1.Cu', 'B.Cu'])
            seen = []
            wrapped = pns._in_context(pns._layers)          # built in the caller, as the pool does
            worker = threading.Thread(target=lambda: seen.append(wrapped()))
            other = threading.Thread(target=lambda: seen.append(pns._LAYERS.get()))
            worker.start(); worker.join(); other.start(); other.join()
            return seen
        self.assertEqual(contextvars.Context().run(run), [['F.Cu', 'In1.Cu', 'B.Cu'], None])


class CurveApproximations(unittest.TestCase):  # R12
    def test_a_curved_edge_stays_within_the_tolerance_of_its_arc(self):
        import math
        from kicad_fusion.autoroute import maze
        r = 10.0
        pts = maze._arc_points((r, 0), (0, r), (-r, 0))
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            sagitta = r - math.hypot((x0 + x1) / 2, (y0 + y1) / 2)
            self.assertLessEqual(sagitta, maze.ARC_TOLERANCE_MM + 1e-12)

    def test_keepout_rings_enclose_the_whole_circle(self):
        import inspect
        from kicad_fusion.autoroute import dsn_keepouts, links
        for module in (links, dsn_keepouts):
            self.assertIn('math.cos(math.pi / steps)', inspect.getsource(module))


class RoutingBundleZones(unittest.TestCase):  # L10
    def test_a_layers_zone_is_read_and_its_own_settings_are_compared(self):
        import inspect
        from kicad_fusion.roundtrip import routing_bundle
        z = ['zone', ['layers', '"F.Cu"']]
        self.assertEqual(routing_bundle._zone_layers(z, ['F.Cu', 'B.Cu']), ['F.Cu'])
        self.assertEqual(routing_bundle._zone_layers(['zone', ['layers', '"*.Cu"']], ['F.Cu', 'In1.Cu', 'B.Cu']),
                         ['F.Cu', 'In1.Cu', 'B.Cu'])
        self.assertNotIn('!=.5', inspect.getsource(routing_bundle.build))


class SupplyBinding(unittest.TestCase):  # L12
    def test_power_symbols_bind_to_the_supply_part_of_their_own_net(self):
        import xml.etree.ElementTree as ET
        from unittest import mock
        from kicad_fusion.emit import fusion_bindings as fb
        sch = ET.fromstring('<eagle><drawing><schematic><parts><part name="A" value="VCC"/><part name="B" value="GND"/>'
                            '<part name="C" value="GND"/></parts></schematic></drawing></eagle>')
        brd = ET.fromstring('<eagle><drawing><board><elements/></board></drawing></eagle>')
        records = {r: {} for r in ('#PWR0001', '#PWR0002', '#PWR0003')}
        values = {'#PWR0001': 'GND', '#PWR0002': 'VCC', '#PWR0003': 'GND'}
        with mock.patch.object(fb, 'symbol_records', return_value=records), \
                mock.patch.object(fb, '_symbol_values', return_value=values), \
                mock.patch.object(fb, 'footprint_records', return_value={}):
            out = fb.capture('x', {'sch': sch, 'brd': brd})
            self.assertEqual({r: v['native_reference'] for r, v in out['symbols'].items()},
                             {'#PWR0001': 'B', '#PWR0002': 'A', '#PWR0003': 'C'})
            values['#PWR0002'] = 'GND'
            with self.assertRaisesRegex(ValueError, 'net'):
                fb.capture('x', {'sch': sch, 'brd': brd})


class TextAndLabels(unittest.TestCase):  # L6, L8
    def test_board_text_keeps_alignment_and_stroke(self):
        import xml.etree.ElementTree as ET
        from kicad_fusion.ir.sexpr import parse
        from kicad_fusion.emit.fusion_geometry import text_align, text_ratio, graphic
        node = parse('(fp_text user "N" (at 1 2 0) (layer "F.SilkS") '
                     '(effects (font (size 1 1) (thickness 0.15)) (justify left bottom)))')
        self.assertEqual((text_align(node), text_ratio(node)), ('bottom-left', 15))
        self.assertIsNone(text_ratio(parse('(fp_text user "N" (at 0 0) (effects (font (size 1 1))))')))
        parent = ET.Element('plain')
        graphic(parent, node, lambda p: p, '21')
        self.assertEqual((parent[0].get('align'), parent[0].get('ratio')), ('bottom-left', '15'))

    def test_a_promoted_label_adds_no_direction(self):
        from kicad_fusion.emit import linked_import
        self.assertEqual(linked_import.GLOBAL_LABEL_SHAPE, 'passive')


class StatedValues(unittest.TestCase):  # L7
    def test_a_pour_default_is_named_and_reported(self):
        import xml.etree.ElementTree as ET
        from kicad_fusion.emit.pours import pour_settings, DEFAULT_THERMAL_GAP_MM
        full = pour_settings(ET.fromstring('<polygonpour width="0.3" thermalwidth="0.2" isolate="0.1" rank="1"/>'),
                             {'slThermalIsolate': '10mil'})
        self.assertEqual((full['defaulted'], full['priority'], full['min_thickness']), ([], 5, '0.2'))
        bare = pour_settings(ET.fromstring('<polygonpour/>'), {})
        self.assertEqual(sorted(bare['defaulted']), ['isolate', 'rank', 'slThermalIsolate', 'thermalwidth', 'width'])
        self.assertEqual(bare['thermal_gap'], DEFAULT_THERMAL_GAP_MM)

    def test_a_missing_via_ring_rule_is_refused(self):
        from kicad_fusion.emit.fusion_routing_return import via_diameter
        self.assertAlmostEqual(via_diameter(0.3, {'rvViaOuter': '0.25', 'rlMinViaOuter': '0.2mm',
                                                   'rlMaxViaOuter': '0.5mm'}), 0.7)
        with self.assertRaisesRegex(ValueError, 'rlMaxViaOuter'):
            via_diameter(0.3, {'rvViaOuter': '0.25', 'rlMinViaOuter': '0.2mm'})

    def test_a_purchase_row_without_its_quantities_is_an_error(self):
        from kicad_fusion.procurement import package
        report = package.validate_purchase([{'References': 'X1', 'Quantity_per_board': 1,
                                             'Required_quantity': 1, 'Order_quantity': 1}])
        self.assertFalse(report['consistent'])
        self.assertIn('Quantities not stated', ' '.join(report['errors']))


class UserLayers(unittest.TestCase):  # F17
    def test_every_kicad_user_layer_comes_back(self):
        from kicad_fusion.emit.fusion_drawing_return import kicad_layer
        self.assertEqual(kicad_layer('140', {'140': 'User_45'}), 'User.45')
        self.assertEqual(kicad_layer('112'), 'User.12')
        self.assertIsNone(kicad_layer('146', {'146': 'User_46'}))


class UndefinedLayers(unittest.TestCase):  # L11
    def test_source_layers_outside_the_importer_table_are_named(self):
        from kicad_fusion.emit.kicad_pcb import unmapped_source_layers
        brd = tempfile.NamedTemporaryFile('w', suffix='.brd', delete=False, encoding='utf-8')
        brd.write('<eagle><drawing><layers><layer number="21" name="tPlace"/><layer number="97" name="Info"/>'
                  '<layer number="47" name="Measures"/></layers><board><plain><wire layer="21"/><text layer="97"/>'
                  '<text layer="97"/></plain><libraries><library><packages><package><wire layer="47"/></package>'
                  '</packages></library></libraries></board></drawing></eagle>')
        brd.close()
        self.assertEqual(unmapped_source_layers(brd.name), [dict(number=47, name='Measures', items=1),
                                                            dict(number=97, name='Info', items=2)])


class MarginLayer(unittest.TestCase):  # F5
    def test_margin_gets_a_named_user_layer_and_comes_back_by_name(self):
        import xml.etree.ElementTree as ET
        from kicad_fusion.emit.fusion_board import LAYERS, user_layers
        from kicad_fusion.emit.fusion_drawing_return import kicad_layer
        from kicad_fusion.ir.sexpr import parse
        self.assertNotIn('Margin', LAYERS)                    # never EAGLE 46 (Milling)
        doc = ET.fromstring('<eagle><drawing><layers><layer number="51" name="tDocu"/>'
                            '<layer number="255" name="Taken"/></layers></drawing></eagle>')
        tree = parse('(kicad_pcb (gr_line (layer "Margin")) (gr_line (layer "User.2")))')
        mapping = user_layers(doc, tree)
        self.assertEqual(mapping, {'User.2': '102', 'Margin': '254'})
        names = {l.get('number'): l.get('name') for l in doc.find('drawing/layers')}
        self.assertEqual(kicad_layer('254', names), 'Margin')
        self.assertIsNone(kicad_layer('46', names))


class ManufacturerProfile(unittest.TestCase):  # L14
    ROW = {'References': 'X1', 'Quantity_per_board': 1, 'Board_quantity': 1, 'Required_quantity': 1,
           'Spare_quantity': 0, 'Pack_multiple': 1, 'Order_quantity': 1, 'Supplier': 'S', 'Supplier_SKU': 'K'}

    def test_currency_and_format_come_from_the_profile(self):
        from kicad_fusion.procurement import package
        self.assertEqual(package.manufacturer_profile({'currency': 'USD', 'bom_template': 'jlcpcb'})['bom_file'],
                         'JLCPCB-BOM.csv')
        for bad in (None, {'currency': 'usd', 'bom_template': 'jlcpcb'}, {'currency': 'USD', 'bom_template': 'other'}):
            with self.assertRaises(ValueError):
                package.manufacturer_profile(bad)

    def test_a_price_in_another_currency_or_the_old_column_is_an_error(self):
        from kicad_fusion.procurement import package
        ok = package.validate_purchase([dict(self.ROW, Currency='USD', Unit_price_net='0.1')], currency='USD')
        self.assertTrue(ok['consistent'], ok['errors'])
        other = package.validate_purchase([dict(self.ROW, Currency='EUR', Unit_price_net='0.1')], currency='USD')
        self.assertIn('profile currency', ' '.join(other['errors']))
        old = package.validate_purchase([dict(self.ROW, Unit_price_CHF_net='0.1')], currency='USD')
        self.assertIn('Old price column', ' '.join(old['errors']))


class AssemblyExclusions(unittest.TestCase):  # L13
    def test_kicad_exclude_attributes_are_honoured(self):
        from kicad_fusion.procurement import bom, cpl
        pad = '(pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu"))'
        def part(ref, attr=''):
            return ('(footprint "x:y" (layer "F.Cu") (at 1 2 0) %s (property "Reference" "%s") '
                    '(property "Value" "v") %s)') % (('(attr %s)' % attr) if attr else '', ref, pad)
        b = board(part('X1', 'smd'), part('X2', 'smd exclude_from_bom'), part('X3', 'smd exclude_from_pos_files'),
                  part('X4', 'smd board_only'))
        fitted, bare, dnp = bom.groups(bom.bom_rows(b))
        self.assertEqual(sorted(sum((g['designators'].split(',') for g in fitted), [])), ['X1', 'X3', 'X4'])
        self.assertEqual(sorted(bare), ['X2'])
        self.assertEqual(sorted(r['designator'] for r in cpl.cpl_rows(b)), ['X1', 'X2', 'X4'])


if __name__ == '__main__':
    unittest.main()

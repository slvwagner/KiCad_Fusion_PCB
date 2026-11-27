"""Regression cases for pad-sync preservation, pour parsing, and revision verdicts."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from kicad_fusion.autoroute import campaign, stack
from kicad_fusion.emit import native_pad_sync
from kicad_fusion.ir.sexpr import parse, dumps, children, child
from kicad_fusion.review import board_revision


class PadSyncSafety(unittest.TestCase):
    def board(self, second='(drill oval .8 1.2)'):
        return parse('''(kicad_pcb (footprint "P" (property "Reference" "J1")
          (pad "1" thru_hole circle (at 0 0) (size 2 2) (drill .8 (offset .2 .1)))
          (pad "2" thru_hole circle (at 3 0) (size 2 2) %s)))''' % second)

    def change(self, pad='1', **overrides):
        return dict(dict(reference='J1', pad=pad, at=[1, 2, 90], size=[3, 3], drill=1), **overrides)

    def test_diameter_update_retains_drill_offset(self):
        tree = self.board()
        native_pad_sync.apply(tree, [self.change()])
        drill = child(children(children(tree, 'footprint')[0], 'pad')[0], 'drill')
        self.assertEqual(float(drill[1]), 1)
        self.assertEqual([float(v) for v in child(drill, 'offset')[1:]], [.2, .1])

    def test_late_rejection_preserves_the_entire_tree(self):
        for second, change in (('(drill oval .8 1.2)', self.change('2')),
                               ('', self.change('2')),
                               ('(drill .8)', self.change('2', drill=None)),
                               ('(drill .8)', self.change('2', size=[float('nan'), 2]))):
            with self.subTest(second=second, change=change):
                tree = self.board(second)
                before = dumps(tree)
                with self.assertRaises(ValueError):
                    native_pad_sync.apply(tree, [self.change(), change])
                self.assertEqual(dumps(tree), before)


class PourParsing(unittest.TestCase):
    def test_whitespace_and_net_spellings_do_not_change_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'board.kicad_pcb'
            for spelling in ('(net "RETURN")', '(net 1) (net_name "RETURN")', '(net 1)'):
                tree = parse('''(kicad_pcb (net 1 "RETURN") (zone %s (layer "F.Cu")
                     (min_thickness 2.5e-1) (fill yes (thermal_gap 5e-1))))''' % spelling)
                for text in (dumps(tree), dumps(tree).replace('\n', ' ').replace('\t', ' ')):
                    path.write_text(text)
                    self.assertEqual(stack.ground_nets({}, path), ['RETURN'])
                    corridor = campaign.spoke_corridor(path, ['RETURN'], .2)
                    self.assertEqual((corridor['pours'], corridor['margin_mm']), (1, .95))

    def test_keepouts_and_non_copper_do_not_supply_a_corridor(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'board.kicad_pcb'
            for qualifier in ('(layer "F.Cu") (keepout (tracks not_allowed))', '(layer "F.SilkS")'):
                path.write_text('(kicad_pcb (zone (net "RETURN") %s (min_thickness .25) '
                                '(fill (thermal_gap .5))))' % qualifier)
                self.assertEqual(stack.poured_nets(path), [])
                self.assertEqual(campaign.spoke_corridor(path, ['RETURN'], .2)['pours'], 0)


class RevisionExit(unittest.TestCase):
    def test_cli_keeps_each_verdict_distinct(self):
        clean = dict(unconnected=0, project_rules_unchanged=True,
                     drc={'ok': True, 'counts_reliable': True}, routing=None)
        cases = [(clean, 0), (dict(clean, unconnected=2), 5),
                 (dict(clean, routing={'findings': 1}), 5),
                 (dict(clean, drc={'ok': False, 'counts_reliable': True}), 5),
                 (dict(clean, drc=None), 6), ({}, 6)]
        for report, expected in cases:
            with self.subTest(report=report), patch.object(board_revision, 'build', return_value=report), \
                 patch.object(sys, 'argv', ['board_revision', '--root', 'root', '--revision', 'rev',
                                           '--plan', 'plan', '--out', 'out']), redirect_stdout(io.StringIO()):
                self.assertEqual(board_revision.main(), expected)


class ManagedLibraryEvidence(unittest.TestCase):
    def test_reference_coverage_and_json_claim_follow_the_exit_code(self):
        from tests.test_fusion_consistency import docs
        from kicad_fusion.verify import fusion_consistency as fc
        import xml.etree.ElementTree as ET
        sch, board = docs(urn='urn:example')
        other_package = ET.fromstring(ET.tostring(board))
        other_package.find('drawing/board/elements/element').set('package', 'Other')
        missing_attribute = ET.fromstring(ET.tostring(board))
        ET.SubElement(missing_attribute.find('drawing/board/elements/element'), 'attribute', name='VENDOR', value='example')
        references = [None, ET.fromstring('<eagle><drawing><board><elements/></board></drawing></eagle>'),
                      docs(urn='urn:other')[1], other_package, missing_attribute, board]
        with tempfile.TemporaryDirectory() as tmp:
            brd, schematic = Path(tmp)/'board.brd', Path(tmp)/'sheet.sch'
            brd.write_text(ET.tostring(board, encoding='unicode'))
            schematic.write_text(ET.tostring(sch, encoding='unicode'))
            for reference, expected in zip(references, (6, 6, 6, 6, 5, 0)):
                out = io.StringIO()
                args = [str(brd), str(schematic)] + (['--reference', 'owner.f3z'] if reference is not None else [])
                with patch.object(fc, '_documents', return_value=(sch, reference)), redirect_stdout(out):
                    self.assertEqual(fc.main(args), expected)
                report = json.loads(out.getvalue())
                self.assertEqual(report['consistent'], expected == 0)
                self.assertEqual(bool(report['not_verified']), expected == 6)


class BoardOnlyAssembly(unittest.TestCase):
    def make_board(self, path):
        from kicad_fusion.emit.kicad_pcb import render_board
        model = dict(project='example', nets=[], footprints=[], tracks=[], vias=[],
                     outline=dict(x0=0, y0=0, x1=10, y1=10))
        tree = parse(render_board(model))
        tree.append(parse('''(footprint "P" (layer "F.Cu") (at 5 5)
                (attr smd board_only) (property "Reference" "J1")
                (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu")))'''))
        path.write_text(dumps(tree))

    def test_schematic_membership_does_not_remove_a_physical_part(self):
        from kicad_fusion.procurement import bom, cpl
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp)/'board.kicad_pcb'
            self.make_board(board)
            self.assertEqual(bom.assembly_references(board)[0], ['J1'])
            self.assertEqual([r['designator'] for r in cpl.cpl_rows(board)], ['J1'])

    @unittest.skipUnless(os.environ.get('KFR_KICAD_ROOT'), 'native KiCad opt-in')
    def test_board_only_placement_agrees_with_native_export(self):
        import csv
        from kicad_fusion import env
        from kicad_fusion.procurement import cpl
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            board, output = root/'board.kicad_pcb', root/'positions.csv'
            self.make_board(board)
            result = env.run_hidden([str(env.kicad_cli()), 'pcb', 'export', 'pos', '--format', 'csv',
                                     '--units', 'mm', '-o', str(output), str(board)],
                                    kicad_config_home=root/'config', crash_dialogs_suppressed=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            native = [row['Ref'] for row in csv.DictReader(io.StringIO(output.read_text()))]
            self.assertEqual(native, ['J1'])
            self.assertEqual([row['designator'] for row in cpl.cpl_rows(board)], native)

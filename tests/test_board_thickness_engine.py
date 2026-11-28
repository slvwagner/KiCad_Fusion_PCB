"""What the engine itself does with a board thickness -- measured, not assumed.

Every figure the KiCad-free half of the suite relies on is re-measured here
through KiCad's own importer and its own 3D export: the default an import writes,
the default a silent board gets, which of two disagreeing values the export
follows, and where the faces and the parts end up.  Skipped unless
``KFR_KICAD_ROOT`` is set.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import board_thickness as bt
from kicad_fusion.review import thickness3d

from tests import thickness_boards as boards


def _available():
    if not os.environ.get('KFR_KICAD_ROOT'):
        return False
    try:
        from kicad_fusion import env
        env.kicad_root()
    except Exception:
        return False
    return True


def _source(rules='', table=''):
    """An invented two-layer board in the source format, one part on each face."""
    return f'''<?xml version="1.0" encoding="utf-8"?>
<eagle version="9.7.0"><drawing>
<layers>
<layer number="1" name="Top" color="4" fill="1" visible="yes" active="yes"/>
<layer number="16" name="Bottom" color="1" fill="1" visible="yes" active="yes"/>
<layer number="20" name="Dimension" color="24" fill="1" visible="yes" active="yes"/>
<layer number="21" name="tPlace" color="7" fill="1" visible="yes" active="yes"/>
</layers>
<board>
<plain>
<wire x1="0" y1="0" x2="40" y2="0" width="0" layer="20"/>
<wire x1="40" y1="0" x2="40" y2="20" width="0" layer="20"/>
<wire x1="40" y1="20" x2="0" y2="20" width="0" layer="20"/>
<wire x1="0" y1="20" x2="0" y2="0" width="0" layer="20"/>
</plain>
<libraries><library name="L"><packages><package name="P">
<smd name="1" x="0" y="0" dx="1" dy="1" layer="1"/>
</package></packages></library></libraries>
<designrules name="d">{rules}{table}</designrules>
<elements>
<element name="A1" library="L" package="P" value="" x="10" y="10"/>
<element name="B1" library="L" package="P" value="" x="30" y="10" rot="MR180"/>
</elements>
<signals/>
</board></drawing></eagle>'''.encode()


TABLE = ('<layerstackup name="invented">'
         '<layerdef type="Solder Mask" name="tm"><material name="m" thickness="0.02mm"/></layerdef>'
         '<layerdef type="Signal" layer="1" name="top"><material name="m" thickness="0.035mm"/></layerdef>'
         '<layerdef type="Core" name="core"><material name="m" thickness="0.7mm"/></layerdef>'
         '<layerdef type="Signal" layer="16" name="bottom"><material name="m" thickness="0.035mm"/></layerdef>'
         '<layerdef type="Solder Mask" name="bm"><material name="m" thickness="0.02mm"/></layerdef>'
         '</layerstackup>')
LEGACY = ('<param name="layerSetup" value="(1*16)"/>'
          '<param name="mtCopper" value="%s"/><param name="mtIsolate" value="%s"/>'
          % (' '.join(['0.018mm'] * 16), ' '.join(['0.5mm'] * 15)))


class _Engine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.work = Path(cls._tmp.name)

    @classmethod
    def board(cls, name, text):
        path = cls.work / (name + '.kicad_pcb')
        path.write_text(text, encoding='utf-8')
        return path

    @classmethod
    def measure(cls, name, text):
        return thickness3d.measure(cls.board(name, text), cls.work / (name + '-3d'))


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to import through the engine')
class ImporterDefaultTest(_Engine):
    """The importer writes one thickness whatever the source says."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from kicad_fusion.emit.kicad_pcb import import_board
        cls.reports = {}
        for name, source in (('silent', _source()), ('legacy', _source(LEGACY)),
                             ('table', _source(LEGACY, TABLE))):
            path = cls.work / (name + '.brd')
            path.write_bytes(source)
            cls.reports[name] = import_board(path, cls.work / name / 'board.kicad_pcb')

    def _written(self, name):
        return bt.read(self.work / name / 'board.kicad_pcb')

    def test_a_source_that_states_nothing_gets_the_engine_default(self):
        declared = self._written('silent')
        self.assertEqual(declared['general_mm'], bt.ENGINE_DEFAULT_MM)
        statement = self.reports['silent']['board_thickness']
        self.assertEqual(statement['status'], 'not stated by source: engine default')
        self.assertEqual(statement['board_carries'], 'engine default')
        self.assertEqual(statement['written_by_importer_mm'], bt.ENGINE_DEFAULT_MM)
        self.assertIs(statement['verified'], False)

    def test_the_legacy_parameters_alone_are_not_applied(self):
        # 0.536 mm by the legacy parameters: the board keeps the engine default, and the report
        # says which sum the source gives. Only a per-layer stack table is carried over.
        self.assertEqual(self._written('legacy')['general_mm'], bt.ENGINE_DEFAULT_MM)
        statement = self.reports['legacy']['board_thickness']
        self.assertEqual(statement['status'], 'source stack sum 0.536 mm')
        self.assertEqual(statement['source_sum_basis'], 'legacy design-rule parameters')
        self.assertEqual(statement['board_carries'], 'engine default')
        self.assertIs(statement['source_sum_applied_to_board'], False)
        self.assertIs(statement['verified'], False)

    def test_a_source_layer_stack_table_is_carried_over(self):
        # The owner's rule (2026-11-28): the source's layer stack is the design's. The table
        # (0.77 mm copper + dielectric) lands in the board layer for layer, and the board
        # thickness is that stack's sum by the engine's rule (with solder mask).
        declared = self._written('table')
        self.assertIsNotNone(declared['stackup'])
        self.assertTrue(declared['consistent'])
        by_kind = declared['stackup']['by_kind_mm']
        self.assertAlmostEqual(by_kind['copper'] + by_kind['dielectric'], 0.77, places=6)
        statement = self.reports['table']['board_thickness']
        self.assertEqual(statement['board_carries'], 'the source layer stack, layer for layer')
        self.assertIs(statement['source_sum_applied_to_board'], True)
        self.assertIs(statement['verified'], False)
        self.assertIs(statement['source_statements_agree'], False)

    def test_no_detailed_stack_without_a_source_table(self):
        for name in ('silent', 'legacy'):
            self.assertIsNone(self._written(name)['stackup'], name)

    def test_the_statement_is_written_beside_the_board_and_bound_to_the_source(self):
        from kicad_fusion import evidence
        for name, report in self.reports.items():
            path = self.work / name / 'board.import-thickness.json'
            on_disk = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(on_disk, report['board_thickness'], name)
            self.assertEqual(on_disk['source_sha256'],
                             evidence.digest(self.work / (name + '.brd')))


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to export through the engine')
class ExportFollowsTheBoardFileTest(_Engine):
    """The 3D export takes its heights from the board file, and from nothing else."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        model = boards.STOCK_MODEL
        cls.default = cls.measure('default', boards.board(1.6, model=model))
        cls.thin = cls.measure('thin', boards.board(1.0, model=model))

    def _origins(self, measurement):
        return {p['reference']: p['origin_up_mm'] for p in measurement['placements']}

    def test_the_body_is_the_declared_thickness_less_the_outer_copper_and_mask(self):
        self.assertEqual(self.default['status'], 'passed')
        self.assertEqual(self.thin['status'], 'passed')
        self.assertAlmostEqual(self.default['body']['thickness_mm'], 1.51, places=3)
        self.assertAlmostEqual(self.thin['body']['thickness_mm'], 0.91, places=3)

    def test_the_bottom_face_is_the_origin_and_the_top_face_moves(self):
        # The export hangs the board upward from its bottom dielectric face, so
        # a thinner board keeps its bottom-side heights and lowers its top.
        for measurement in (self.default, self.thin):
            self.assertAlmostEqual(measurement['body']['bottom_up_mm'], 0.0, places=3)
        comparison = thickness3d.compare(self.default, self.thin)
        self.assertAlmostEqual(comparison['delta']['body_top_up_mm'], -0.6, places=3)
        self.assertAlmostEqual(comparison['delta']['body_bottom_up_mm'], 0.0, places=3)
        self.assertAlmostEqual(comparison['delta']['outermost_bottom_up_mm'], 0.0, places=3)

    def test_each_part_sits_on_its_own_face(self):
        thick, thin = self._origins(self.default), self._origins(self.thin)
        self.assertAlmostEqual(thick['R1'], 1.595, places=3)
        self.assertAlmostEqual(thin['R1'], 0.995, places=3)
        self.assertAlmostEqual(thick['R2'], -0.085, places=3)
        self.assertAlmostEqual(thin['R2'], -0.085, places=3)
        # the two faces are one board thickness apart, whatever that thickness is
        self.assertAlmostEqual(thick['R1'] - thick['R2'], 1.6 + 0.08, places=3)
        self.assertAlmostEqual(thin['R1'] - thin['R2'], 1.0 + 0.08, places=3)
        for measurement in (self.default, self.thin):
            for placement in measurement['placements']:
                low, high = placement['body_up_mm']
                if placement['side'] == 'bottom':
                    self.assertAlmostEqual(high, placement['origin_up_mm'], places=3)
                    self.assertLess(low, measurement['body']['bottom_up_mm'])
                else:
                    self.assertAlmostEqual(low, placement['origin_up_mm'], places=3)
                    self.assertGreater(high, measurement['body']['top_up_mm'])

    def test_a_recorded_thickness_change_moves_the_export_with_it(self):
        source = self.board('before', boards.board(1.6, model=boards.STOCK_MODEL))
        target = self.work / 'after.kicad_pcb'
        bt.set_thickness(source, 1.0, target, 'a named person', '2026-01-02')
        self.assertEqual(bt.check(target)[0], 0)
        after = thickness3d.measure(target, self.work / 'after-3d')
        # measuring exports a copy: the board is still the bytes its record binds
        self.assertEqual(bt.check(target)[0], 0)
        self.assertEqual(after['status'], 'passed')
        self.assertAlmostEqual(after['body']['thickness_mm'], 0.91, places=3)
        comparison = thickness3d.compare(self.default, after)
        moved = {row['reference']: row['origin_delta_mm'] for row in comparison['placements']}
        self.assertAlmostEqual(moved['R1'], -0.6, places=3)
        self.assertAlmostEqual(moved['R2'], 0.0, places=3)

    def test_a_board_that_states_no_thickness_is_exported_at_the_engine_default(self):
        silent = self.measure('silent', boards.board(None, model=boards.STOCK_MODEL))
        self.assertEqual(silent['status'], 'not_verified')
        self.assertAlmostEqual(silent['body']['thickness_mm'],
                               bt.ENGINE_DEFAULT_MM - bt._DEFAULT_OUTER_MM, places=3)

    def test_a_detailed_stack_wins_over_the_general_thickness(self):
        # Which is why ``set`` refuses to leave the two disagreeing.
        two = self.measure('two-things', boards.board(1.6, boards.stack(0.91),
                                                      model=boards.STOCK_MODEL))
        self.assertAlmostEqual(two['body']['thickness_mm'], 0.91, places=3)
        self.assertEqual(two['declared']['general_mm'], 1.6)
        # The export follows the stack -- and that is a finding, not a pass: the
        # board states 1.6 mm where a reader looks and is built 1.0 mm thick.
        # Judging the body only against the stack it follows made this pass.
        self.assertEqual(two['status'], 'findings')
        finding, = two['findings']
        self.assertEqual(finding['kind'], 'declaration_inconsistent')
        self.assertEqual((finding['general_mm'], finding['stack_sum_mm']), (1.6, 1.0))
        self.assertEqual(finding['body_follows'], 'stack')
        self.assertAlmostEqual(finding['body_mm'], 0.91, places=3)
        self.assertAlmostEqual(finding['body_if_general_mm'], 1.51, places=3)
        # positive control, same stack: with the general value agreeing, it passes
        one = self.measure('one-thing', boards.board(1.0, boards.stack(0.91),
                                                     model=boards.STOCK_MODEL))
        self.assertEqual((one['status'], one['findings']), ('passed', []))
        self.assertAlmostEqual(one['body']['thickness_mm'], 0.91, places=3)

    def test_the_command_exits_5_on_a_board_that_states_two_thicknesses(self):
        import contextlib
        import io
        two = self.board('cli-two', boards.board(1.6, boards.stack(0.91),
                                                 model=boards.STOCK_MODEL))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = thickness3d.main([str(two), '--out', str(self.work / 'cli-two-out')])
        self.assertEqual(code, 5)
        printed = json.loads(out.getvalue())
        self.assertEqual(printed['status'], ['findings'])
        self.assertEqual((printed['declared_thickness_mm'], printed['effective_thickness_mm']),
                         (1.6, 1.0))
        written = json.loads((self.work / 'cli-two-out' / 'thickness3d.json')
                             .read_text(encoding='utf-8'))
        finding, = written['first']['findings']
        self.assertEqual((finding['general_mm'], finding['stack_sum_mm']), (1.6, 1.0))
        # compared with a consistent board, the finding still decides the exit code
        thin = self.board('cli-two-thin', boards.board(1.0, model=boards.STOCK_MODEL))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(thickness3d.main([str(thin), '--out',
                                               str(self.work / 'cli-two-mixed'),
                                               '--compare', str(two)]), 5)

    def test_outer_copper_is_outside_the_body_and_inner_copper_inside(self):
        heavy_outer = self.measure('heavy-outer', boards.board(
            1.0, boards.stack(0.84, copper_mm=0.07), model=boards.STOCK_MODEL))
        self.assertAlmostEqual(heavy_outer['body']['thickness_mm'], 0.84, places=3)
        self.assertEqual(heavy_outer['status'], 'passed')
        heavy_inner = self.measure('heavy-inner', boards.board(
            1.0, boards.stack(0.43, inner=(0.17, 0.07)), model=boards.STOCK_MODEL,
            copper_layers=4))
        self.assertAlmostEqual(heavy_inner['body']['thickness_mm'], 0.91, places=3)
        self.assertEqual(heavy_inner['status'], 'passed')

    def test_a_thin_board_is_still_measured_as_a_board(self):
        thin = self.measure('very-thin', boards.board(0.4, model=boards.STOCK_MODEL))
        self.assertEqual(thin['status'], 'passed')
        self.assertAlmostEqual(thin['body']['thickness_mm'], 0.31, places=3)

    def test_the_command_reports_the_change_and_keeps_the_exit_contract(self):
        import contextlib
        import io
        first = self.board('cli-first', boards.board(1.6, model=boards.STOCK_MODEL))
        second = self.board('cli-second', boards.board(1.0, model=boards.STOCK_MODEL))
        silent = self.board('cli-silent', boards.board(None, model=boards.STOCK_MODEL))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = thickness3d.main([str(first), '--out', str(self.work / 'cli-out'),
                                     '--compare', str(second)])
        self.assertEqual(code, 0)
        printed = json.loads(out.getvalue())
        self.assertAlmostEqual(printed['delta']['body_thickness_mm'], -0.6, places=3)
        written = json.loads((self.work / 'cli-out' / 'thickness3d.json')
                             .read_text(encoding='utf-8'))
        self.assertEqual(written['first']['declared']['general_mm'], 1.6)
        self.assertEqual(written['second']['declared']['general_mm'], 1.0)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(thickness3d.main([str(silent), '--out',
                                               str(self.work / 'cli-silent-out')]), 6)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(thickness3d.main([str(first), '--out',
                                               str(self.work / 'cli-out')]), 2)


if __name__ == '__main__':
    unittest.main()

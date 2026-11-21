"""Board thickness is stated, read, reported and set -- never assumed.

The KiCad-free half: what a spec may declare, what the writer does with it, what a
board file and a source document say, the recorded ``set`` and its ``check``, the
gate clause, and the height instrument's arithmetic.  The claims about the engine
itself (its default, which value its export follows) are in
``test_board_thickness_engine.py``.
"""

import hashlib
import inspect
import io
import json
import re
import struct
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from kicad_fusion import board_thickness as bt
from kicad_fusion.emit import kicad_pcb, repair_geometry
from kicad_fusion.fab import gate, stackup
from kicad_fusion.ir import sexpr
from kicad_fusion.ir import spec as spec_module
from kicad_fusion.review import thickness3d
from kicad_fusion.review.derived3d import _write_glb
from kicad_fusion.synth import board as board_module

from tests import thickness_boards as boards

SPEC = ('project: demo\n'
        '%s'
        'components:\n'
        '  - ref: R1\n'
        '    value: 1k\n'
        '    symbol: Device:R\n'
        'nets:\n'
        '  - name: A\n'
        '    terminals: [R1.1]\n')


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _model(**extra):
    model = {'project': 'demo', 'clearance': 0.2, 'track_width': 0.25,
             'via_diameter': 0.8, 'via_drill': 0.4, 'footprints': [], 'nets': [],
             'tracks': [], 'vias': [],
             'outline': {'x0': 0, 'y0': 0, 'x1': 10, 'y1': 10}}
    model.update(extra)
    return model


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = bt.main(argv)
    return code, out.getvalue(), err.getvalue()


class _Workspace(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = Path(self._tmp.name)

    def write(self, name, text, bom=False):
        path = self.work / name
        path.write_bytes((b'\xef\xbb\xbf' if bom else b'') + text.encode('utf-8'))
        return path


# --- the spec ----------------------------------------------------------------

class SpecDeclaresTheThicknessTest(unittest.TestCase):

    def test_a_stated_thickness_is_kept_as_stated(self):
        self.assertEqual(
            spec_module.parse_spec(SPEC % 'board_thickness_mm: 1.0\n')['board_thickness_mm'], 1.0)
        self.assertEqual(
            spec_module.parse_spec(SPEC % 'board_thickness_mm: 2\n')['board_thickness_mm'], 2)

    def test_a_spec_that_states_none_is_given_none(self):
        # No setdefault: the absence has to reach the writer, or the default
        # would be indistinguishable from a decision one step later.
        parsed = spec_module.parse_spec(SPEC % '')
        self.assertNotIn('board_thickness_mm', parsed)
        self.assertIsNone(spec_module.spec_summary(parsed)['board_thickness_mm'])

    def test_the_summary_carries_the_stated_value(self):
        parsed = spec_module.parse_spec(SPEC % 'board_thickness_mm: 0.8\n')
        self.assertEqual(spec_module.spec_summary(parsed)['board_thickness_mm'], 0.8)

    def test_anything_but_a_positive_plain_number_is_refused(self):
        for value in ('0', '-1.0', '0.0', '"1.0"', '1.0mm', '1e0', 'true', '[1.0]', 'thin'):
            with self.subTest(value=value):
                with self.assertRaises(spec_module.SpecError) as raised:
                    spec_module.parse_spec(SPEC % ('board_thickness_mm: %s\n' % value))
                self.assertIn('board_thickness_mm', str(raised.exception))

    def test_the_board_model_carries_the_spec_value_and_its_absence(self):
        source = inspect.getsource(board_module.build_board)
        self.assertIn("spec.get('board_thickness_mm')", source)

    def test_a_value_outside_the_accepted_range_is_refused_with_the_range(self):
        for value in ('100', '16.5', '0.01', '0.09'):
            with self.subTest(value=value):
                with self.assertRaises(spec_module.SpecError) as raised:
                    spec_module.parse_spec(SPEC % ('board_thickness_mm: %s\n' % value))
                self.assertIn('outside the accepted range of 0.1 to 10 mm',
                              str(raised.exception))
                # the refusal names the way through, in the spec's own terms
                self.assertIn('board_thickness_range_mm: [low, high]', str(raised.exception))
                self.assertNotIn('plain decimal', str(raised.exception))
        # positive control: the bounds themselves are inside the range
        for value, parsed in (('0.1', 0.1), ('10', 10), ('10.0', 10.0)):
            self.assertEqual(spec_module.parse_spec(
                SPEC % ('board_thickness_mm: %s\n' % value))['board_thickness_mm'], parsed)

    def test_the_accepted_range_is_an_input_not_a_rule(self):
        wide = 'board_thickness_range_mm: [0.05, 20]\n'
        self.assertEqual(spec_module.parse_spec(
            SPEC % ('board_thickness_mm: 16.5\n' + wide))['board_thickness_mm'], 16.5)
        self.assertEqual(spec_module.parse_spec(
            SPEC % ('board_thickness_mm: 0.07\n' + wide))['board_thickness_mm'], 0.07)
        # ...and a stated range still refuses what lies outside it
        with self.assertRaises(spec_module.SpecError) as raised:
            spec_module.parse_spec(SPEC % ('board_thickness_mm: 25\n' + wide))
        self.assertIn('0.05 to 20 mm', str(raised.exception))
        for bounds in ('[2, 1]', '[1, 1]', '[0, 5]', '[-1, 5]', '[1]', '[1, 2, 3]', '5',
                       '["1", "2"]', '[true, 2]', '[1e0, 2]'):
            with self.subTest(bounds=bounds):
                with self.assertRaises(spec_module.SpecError) as raised:
                    spec_module.parse_spec(SPEC % ('board_thickness_mm: 1.0\n'
                                                   'board_thickness_range_mm: %s\n' % bounds))
                self.assertIn('board_thickness_range_mm', str(raised.exception))
        with self.assertRaises(spec_module.SpecError):       # a range with nothing to bound
            spec_module.parse_spec(SPEC % wide)


class OneReaderForATypedThicknessTest(unittest.TestCase):
    """The spec key and the command line read a thickness the same way.

    ``float()`` reads ``1_0`` as ten and ``1e1`` as ten.  Neither spelling is a
    thickness to the person who typed it, the spec grammar refuses both, and the
    command line used to accept both and write them into a decision record.
    """

    ACCEPTED = (('1.0', 1.0), ('1', 1.0), ('0.8', 0.8), ('1.037', 1.037), ('2', 2.0),
                ('0.1', 0.1), ('10', 10.0), ('01.0', 1.0))
    REFUSED = ('1_0', '1_000', '1e0', '1E1', '1e-1', '+1.0', '-1.0', ' 1.0', '1.0 ',
               '1.', '.5', '1,0', '1.0.0', '0x1', 'inf', 'nan', 'Infinity', '1.0mm',
               '1 mm', '', 'thin', '0', '0.0', '１.０', '١.٠',
               '100', '0.01')

    def _spec(self, text):
        return spec_module.parse_spec(SPEC % ('board_thickness_mm: %s\n' % text))

    def test_the_command_line_text_is_a_plain_decimal_or_refused(self):
        for text, value in self.ACCEPTED:
            self.assertEqual(bt.thickness_mm(text, typed=True), value, text)
        for text in self.REFUSED:
            with self.subTest(text=text):
                with self.assertRaises(bt.BoardThicknessError):
                    bt.thickness_mm(text, typed=True)

    def test_what_float_would_have_read_is_exactly_what_is_refused(self):
        # The instrument for this test: each of these IS a number to float(),
        # so a reader built on it accepts them.  They must all be refused.
        slips = {'1_0': 10.0, '1e0': 1.0, '1E1': 10.0, ' 1.0': 1.0, '+1.0': 1.0,
                 '1.': 1.0, '.5': 0.5, '１.０': 1.0}
        for text, read_by_float in slips.items():
            self.assertEqual(float(text), read_by_float, text)
            with self.assertRaises(bt.BoardThicknessError, msg=text):
                bt.thickness_mm(text, typed=True)

    def test_the_spec_key_and_the_command_line_agree_on_every_spelling(self):
        for text, value in self.ACCEPTED:
            with self.subTest(text=text):
                self.assertEqual(float(self._spec(text)['board_thickness_mm']), value)
        for text in self.REFUSED:
            if text.strip() != text or not text:
                continue        # the spec grammar strips a value and needs one
            with self.subTest(text=text):
                with self.assertRaises(spec_module.SpecError) as raised:
                    self._spec(text)
                self.assertIn('board_thickness_mm', str(raised.exception))

    def test_text_is_only_read_where_text_is_what_arrives(self):
        # A quoted number in a spec, or a string in a JSON plan, is not a number.
        with self.assertRaises(bt.BoardThicknessError):
            bt.thickness_mm('1.0')
        self.assertEqual(bt.thickness_mm(1.0), 1.0)
        self.assertEqual(bt.thickness_mm(2), 2.0)
        for bad in (True, None, [1.0], float('nan'), float('inf'), 0, -1.0):
            with self.assertRaises(bt.BoardThicknessError):
                bt.thickness_mm(bad)

    def test_the_range_is_stated_and_can_be_restated(self):
        self.assertEqual((bt.THICKNESS_MIN_MM, bt.THICKNESS_MAX_MM), (0.1, 10.0))
        self.assertEqual(bt.accepted_range_mm(), (0.1, 10.0))
        for value in (0.0999, 10.001, 16, 100):
            with self.assertRaises(bt.BoardThicknessError) as raised:
                bt.thickness_mm(value)
            self.assertIn('outside the accepted range of 0.1 to 10 mm', str(raised.exception))
        self.assertEqual(bt.thickness_mm(16, maximum_mm=20), 16.0)
        self.assertEqual(bt.thickness_mm('0.05', minimum_mm='0.01', typed=True), 0.05)
        with self.assertRaises(bt.BoardThicknessError):          # still bounded
            bt.thickness_mm(25, maximum_mm=20)
        for low, high in ((2, 1), (1, 1), (0, 5), ('1_0', None), (None, '2e1'),
                          (None, 'wide'), (True, 5)):
            with self.subTest(low=low, high=high):
                with self.assertRaises(bt.BoardThicknessError):
                    bt.thickness_mm('1.0', minimum_mm=low, maximum_mm=high, typed=True)

    def test_a_date_is_a_real_calendar_date_in_iso_form(self):
        for good in ('2026-01-02', '2024-02-29', '1999-12-31'):
            self.assertEqual(bt.iso_date(good), good)
        for bad in ('2026-02-30', '2025-02-29', '2026-13-01', '2026-00-10', '2026-01-00',
                    '2026-04-31', '0000-01-01', '20260102', '2026-W01-1', '2026-1-2',
                    '02.01.2026', '2026/01/02', '2026-01-02T00:00', ' 2026-01-02',
                    '2026-01-02\n', '٢٠٢٦-٠١-٠٢',
                    '', None, 20260102):
            with self.subTest(date=bad):
                with self.assertRaises(bt.BoardThicknessError):
                    bt.iso_date(bad)


# --- the writer ---------------------------------------------------------------

class WriterUsesTheDeclaredThicknessTest(_Workspace):

    def _general(self, text):
        return bt.read(text)['general_mm']

    def test_the_board_is_written_with_the_stated_thickness(self):
        for stated, spelled in ((1.0, '(thickness 1)'), (0.8, '(thickness 0.8)'),
                                (1.037, '(thickness 1.037)'), (2, '(thickness 2)')):
            with self.subTest(stated=stated):
                text = kicad_pcb.render_board(_model(board_thickness_mm=stated))
                self.assertIn(spelled, text)
                self.assertEqual(self._general(text), float(stated))

    def test_two_specs_that_differ_only_in_thickness_give_two_boards(self):
        thin = kicad_pcb.render_board(_model(board_thickness_mm=1.0))
        thick = kicad_pcb.render_board(_model(board_thickness_mm=1.6))
        self.assertNotEqual(thin, thick)
        self.assertEqual(thin.replace('(thickness 1)', '(thickness 1.6)'), thick)

    def test_an_unstated_thickness_is_written_as_the_engine_default_and_labelled(self):
        for model in (_model(), _model(board_thickness_mm=None)):
            self.assertEqual(self._general(kicad_pcb.render_board(model)),
                             bt.ENGINE_DEFAULT_MM)
            declared = kicad_pcb.thickness_declaration(model)
            self.assertEqual(declared['status'], 'not_verified')
            self.assertEqual(declared['origin'], 'engine_default')

    def test_the_writer_holds_no_thickness_of_its_own(self):
        # The defect this closes: a literal in the writer.  The one named default
        # lives in board_thickness, where falling back to it has to be said.
        for function in (kicad_pcb.render_board, kicad_pcb._write_board_facts,
                         kicad_pcb.write_board, kicad_pcb.thickness_declaration):
            source = inspect.getsource(function)
            self.assertNotRegex(source, r'\d\.\d+\s*mm', function.__name__)
            self.assertNotIn("'thickness', '", source, function.__name__)

    def test_the_facts_file_prints_the_value_the_board_carries(self):
        written = kicad_pcb.write_board(_model(board_thickness_mm=1.0), self.work / 'thin')
        facts = (self.work / 'thin' / 'board-facts.md').read_text(encoding='utf-8')
        self.assertIn('- board thickness: 1 mm (stated by the spec)', facts)
        self.assertNotIn('1.6', facts)
        self.assertNotIn('not_verified', facts)
        self.assertEqual(written['board_thickness']['status'], 'stated')
        self.assertEqual(bt.read(written['board'])['general_mm'], 1.0)

    def test_the_facts_file_says_when_nobody_stated_it(self):
        written = kicad_pcb.write_board(_model(), self.work / 'silent')
        facts = (self.work / 'silent' / 'board-facts.md').read_text(encoding='utf-8')
        line = next(row for row in facts.splitlines() if 'board thickness' in row)
        self.assertIn('1.6 mm', line)
        self.assertIn('not stated by the spec: engine default', line)
        self.assertIn('not_verified', line)
        self.assertEqual(written['board_thickness']['status'], 'not_verified')

    def test_a_declaration_never_turns_a_default_into_a_statement(self):
        self.assertEqual(bt.declaration(None)['status'], 'not_verified')
        self.assertEqual(bt.declaration(1.6)['status'], 'stated')
        self.assertEqual(bt.declaration(1.6)['origin'], 'spec')
        for bad in (0, -1, True, 'x', float('nan'), float('inf')):
            with self.assertRaises(bt.BoardThicknessError):
                bt.declaration(bad)


# --- reading a board ----------------------------------------------------------

class ReadWhatABoardDeclaresTest(_Workspace):

    def test_general_thickness_alone(self):
        declared = bt.read(boards.board(1.2))
        self.assertEqual(declared['general_mm'], 1.2)
        self.assertIsNone(declared['stackup'])
        self.assertIsNone(declared['consistent'])
        self.assertEqual(declared['effective_mm'], 1.2)

    def test_a_board_that_states_nothing(self):
        declared = bt.read(boards.board(None))
        self.assertIsNone(declared['general_mm'])
        self.assertIsNone(declared['effective_mm'])
        self.assertTrue(declared['has_general'])
        self.assertFalse(bt.read(boards.board(None, general=False))['has_general'])

    def test_a_stack_is_summed_as_copper_dielectric_and_mask(self):
        declared = bt.read(boards.board(1.6, boards.stack(1.51)))
        self.assertEqual(declared['stackup']['sum_mm'], 1.6)
        self.assertEqual(declared['stackup']['by_kind_mm'],
                         {'copper': 0.07, 'dielectric': 1.51, 'solder_mask': 0.02})
        self.assertTrue(declared['consistent'])
        kinds = [layer['kind'] for layer in declared['stackup']['layers']]
        self.assertEqual(kinds, ['other', 'other', 'solder_mask', 'copper', 'dielectric',
                                 'copper', 'solder_mask', 'other', 'other'])

    def test_sublayers_and_inner_layers_are_all_counted(self):
        split = bt.read(boards.board(1.0, boards.stack(None, sublayers=[0.5, 0.41])))
        self.assertEqual(split['stackup']['sum_mm'], 1.0)
        four = bt.read(boards.board(1.0, boards.stack(0.43, inner=(0.17, 0.07)),
                                    copper_layers=4))
        self.assertEqual(four['stackup']['sum_mm'], 1.0)
        self.assertEqual(four['stackup']['by_kind_mm']['copper'], 0.21)

    def test_a_board_that_says_two_things_is_reported_as_inconsistent(self):
        declared = bt.read(boards.board(1.6, boards.stack(0.91)))
        self.assertFalse(declared['consistent'])
        self.assertEqual(declared['general_mm'], 1.6)
        # The engine works from the stack (measured, see the engine tests).
        self.assertEqual(declared['effective_mm'], 1.0)

    def test_a_text_thickness_inside_a_footprint_is_not_the_board_thickness(self):
        # Every footprint text carries (thickness 0.15); only (general ...) counts.
        text = boards.board(None)
        self.assertIn('(thickness 0.15)', text)
        self.assertIsNone(bt.read(text)['general_mm'])

    def test_path_text_and_bom_all_read_the_same(self):
        text = boards.board(0.8)
        path = self.write('board.kicad_pcb', text, bom=True)
        self.assertEqual(bt.read(path), bt.read(text))
        self.assertEqual(bt.read(str(path)), bt.read(text))

    def test_something_that_is_not_a_board_is_refused(self):
        for text in ('(kicad_sch (version 1))', '', '(kicad_pcb (general (thickness 1.6))'):
            with self.assertRaises(bt.BoardThicknessError):
                bt.read(text if text else ' ()')

    def test_the_stackup_report_says_whether_the_two_agree(self):
        agree = stackup.read_stackup(boards.board(1.6, boards.stack(1.51)))
        self.assertEqual((agree['stack_sum_mm'], agree['thickness_consistent']), (1.6, True))
        self.assertTrue(agree['equals_engine_default'])
        differ = stackup.read_stackup(boards.board(1.6, boards.stack(0.91)))
        self.assertEqual((differ['stack_sum_mm'], differ['thickness_consistent']), (1.0, False))
        plain = stackup.read_stackup(boards.board(1.0))
        self.assertEqual((plain['stack_sum_mm'], plain['thickness_consistent']), (None, None))
        self.assertFalse(plain['equals_engine_default'])
        self.assertFalse(plain['verified'])


# --- what a source document says ---------------------------------------------

def _source(rules='', table=''):
    return ('<?xml version="1.0" encoding="utf-8"?>\n<eagle version="9.7.0"><drawing>'
            '<board><designrules name="d">%s%s</designrules></board></drawing></eagle>'
            % (rules, table)).encode()


def _params(setup, copper, isolate):
    return ('<param name="layerSetup" value="%s"/><param name="mtCopper" value="%s"/>'
            '<param name="mtIsolate" value="%s"/>' % (setup, copper, isolate))


def _table(rows):
    body = ''
    for kind, name, thickness in rows:
        material = '<material name="m"%s/>' % (
            '' if thickness is None else ' thickness="%s"' % thickness)
        body += '<layerdef type="%s" name="%s">%s</layerdef>' % (kind, name, material)
    return '<layerstackup name="invented">%s</layerstackup>' % body


SIXTEEN = ' '.join(['0.035mm'] * 16)
FIFTEEN = '1.5mm ' + ' '.join(['0.15mm', '0.2mm'] * 7)


class SourceStackTest(unittest.TestCase):

    def test_legacy_parameters_are_summed_by_layer_number(self):
        report = bt.source_stack(_source(_params('(1*16)', SIXTEEN, FIFTEEN)))
        legacy = report['legacy_parameters']
        self.assertEqual(legacy['status'], 'computed')
        self.assertEqual(legacy['layers_in_use'], [1, 16])
        self.assertEqual(legacy['sum_mm'], 1.57)        # 0.035 + 1.5 + 0.035
        self.assertEqual(report['layer_stack_table']['status'], 'not_stated')

    def test_units_are_converted_not_assumed(self):
        report = bt.source_stack(_source(_params('(1*16)', '1.4mil ' * 16, '59mil ' * 15)))
        self.assertAlmostEqual(report['legacy_parameters']['sum_mm'],
                               (1.4 + 59 + 1.4) * 0.0254, places=6)

    def test_four_layers_take_the_isolation_under_each_named_layer(self):
        legacy = bt.source_stack(_source(_params('(1*2+15*16)', SIXTEEN, FIFTEEN)))[
            'legacy_parameters']
        self.assertEqual(legacy['layers_in_use'], [1, 2, 15, 16])
        self.assertEqual([row['isolation_below_mm'] for row in legacy['rows']],
                         [1.5, 0.15, 0.2, None])
        self.assertEqual(legacy['sum_mm'], round(4 * 0.035 + 1.5 + 0.15 + 0.2, 6))

    def test_a_blind_via_notation_is_not_read_as_extra_layers(self):
        legacy = bt.source_stack(_source(_params('[2:1+2*15+16:15]', SIXTEEN, FIFTEEN)))[
            'legacy_parameters']
        self.assertEqual(legacy['layers_in_use'], [1, 2, 15, 16])

    def test_layer_numbers_past_the_parameter_lists_are_not_resolved_by_guessing(self):
        legacy = bt.source_stack(_source(_params('(1+2*63+64)', SIXTEEN, FIFTEEN)))[
            'legacy_parameters']
        self.assertEqual(legacy['status'], 'not_resolvable')
        self.assertNotIn('sum_mm', legacy)
        self.assertIn('layer 63', legacy['reason'])
        # The positional reading is offered, labelled, and is not the statement.
        self.assertEqual(legacy['by_position_sum_mm'], round(4 * 0.035 + 1.5 + 0.15 + 0.2, 6))
        self.assertIn('a reading, not a statement', legacy['by_position_note'])

    def test_a_stack_table_is_summed_by_layer_kind(self):
        table = _table([('Silk Screen', 'ts', None), ('Solder Mask', 'tm', '0.02mm'),
                        ('Surface Finish', 'tf', '0.01mm'), ('Signal', 'top', '0.035mm'),
                        ('Prepreg', 'p1', '0.1mm'), ('Signal', 'in1', '0.018mm'),
                        ('Core', 'c', '0.4mm'), ('Signal', 'in2', '0.018mm'),
                        ('Prepreg', 'p2', '0.1mm'), ('Signal', 'bottom', '0.035mm'),
                        ('Surface Finish', 'bf', '0.01mm'), ('Solder Mask', 'bm', '0.02mm'),
                        ('Silk Screen', 'bs', None)])
        report = bt.source_stack(_source(_params('(1+2*63+64)', SIXTEEN, FIFTEEN), table))
        stack = report['layer_stack_table']
        self.assertEqual(stack['status'], 'computed')
        self.assertEqual(stack['by_kind_mm'], {'copper': 0.106, 'dielectric': 0.6,
                                               'solder_mask': 0.04, 'surface_finish': 0.02})
        self.assertEqual(stack['sum_mm'], 0.706)
        self.assertEqual(stack['all_layers_mm'], 0.766)
        self.assertIn('copper + dielectric', stack['sum_basis'])
        self.assertIsNone(report['statements_agree'])   # the legacy one did not resolve

    def test_two_resolvable_statements_are_compared_not_merged(self):
        table = _table([('Signal', 'top', '0.035mm'), ('Core', 'c', '0.7mm'),
                        ('Signal', 'bottom', '0.035mm')])
        report = bt.source_stack(_source(_params('(1*16)', SIXTEEN, FIFTEEN), table))
        self.assertEqual(report['legacy_parameters']['sum_mm'], 1.57)
        self.assertEqual(report['layer_stack_table']['sum_mm'], 0.77)
        self.assertIs(report['statements_agree'], False)

    def test_a_table_with_a_copper_layer_of_no_thickness_is_not_summed(self):
        table = _table([('Signal', 'top', None), ('Core', 'c', '0.7mm'),
                        ('Signal', 'bottom', '0.035mm')])
        stack = bt.source_stack(_source('', table))['layer_stack_table']
        self.assertEqual(stack['status'], 'not_resolvable')
        self.assertNotIn('sum_mm', stack)
        self.assertIn('top', stack['reason'])

    def test_an_unknown_layer_type_is_not_silently_dropped(self):
        table = _table([('Signal', 'top', '0.035mm'), ('Adhesive', 'glue', '0.05mm'),
                        ('Signal', 'bottom', '0.035mm')])
        stack = bt.source_stack(_source('', table))['layer_stack_table']
        self.assertEqual(stack['status'], 'not_resolvable')
        self.assertIn('Adhesive', stack['reason'])

    def test_a_source_that_states_nothing(self):
        report = bt.source_stack(_source())
        self.assertEqual(report['legacy_parameters']['status'], 'not_stated')
        self.assertEqual(report['layer_stack_table']['status'], 'not_stated')
        bare = bt.source_stack(b'<eagle><drawing><board/></drawing></eagle>')
        self.assertEqual(bare['legacy_parameters']['status'], 'not_stated')

    def test_a_document_that_is_not_xml_is_a_tooling_failure(self):
        with self.assertRaises(bt.BoardThicknessError):
            bt.source_stack(b'\x00\x01 not xml')


class ImportStatementTest(unittest.TestCase):
    """The default the importer writes is never reported as the design's value."""

    def test_no_source_statement_and_the_engine_default(self):
        statement = bt.import_statement(1.6, bt.source_stack(_source()))
        self.assertEqual(statement['status'], 'not stated by source: engine default')
        self.assertEqual(statement['board_carries'], 'engine default')
        self.assertIsNone(statement['source_sum_mm'])
        self.assertIs(statement['verified'], False)

    def test_a_source_sum_is_reported_beside_the_default_and_not_applied(self):
        table = _table([('Signal', 'top', '0.035mm'), ('Core', 'c', '0.7mm'),
                        ('Signal', 'bottom', '0.035mm')])
        statement = bt.import_statement(1.6, bt.source_stack(_source('', table)))
        self.assertEqual(statement['status'], 'source stack sum 0.77 mm')
        self.assertEqual(statement['source_sum_basis'], 'layer stack table')
        self.assertEqual(statement['written_by_importer_mm'], 1.6)
        self.assertEqual(statement['board_carries'], 'engine default')
        self.assertIs(statement['source_sum_applied_to_board'], False)
        self.assertIs(statement['verified'], False)

    def test_the_legacy_sum_is_used_when_there_is_no_table(self):
        statement = bt.import_statement(
            1.6, bt.source_stack(_source(_params('(1*16)', SIXTEEN, FIFTEEN))))
        self.assertEqual(statement['status'], 'source stack sum 1.57 mm')
        self.assertEqual(statement['source_sum_basis'], 'legacy design-rule parameters')

    def test_an_unresolvable_source_is_not_given_a_sum(self):
        statement = bt.import_statement(
            1.6, bt.source_stack(_source(_params('(1+2*63+64)', SIXTEEN, FIFTEEN))))
        self.assertEqual(statement['status'], 'not stated by source: engine default')
        self.assertIsNone(statement['source_sum_mm'])
        # ...and the positional reading stays where it was labelled.
        self.assertEqual(statement['source']['legacy_parameters']['by_position_sum_mm'], 1.99)

    def test_a_board_that_does_carry_the_source_sum_says_so(self):
        table = _table([('Signal', 'top', '0.035mm'), ('Core', 'c', '0.7mm'),
                        ('Signal', 'bottom', '0.035mm')])
        statement = bt.import_statement(0.77, bt.source_stack(_source('', table)))
        self.assertEqual(statement['board_carries'], 'the source stack sum')
        self.assertIs(statement['source_sum_applied_to_board'], True)
        self.assertIs(statement['verified'], False)

    def test_an_importer_value_that_is_neither_is_named_as_such(self):
        statement = bt.import_statement(1.2, bt.source_stack(_source()))
        self.assertEqual(statement['status'], 'not stated by source: importer wrote 1.2 mm')
        self.assertIn('neither', statement['board_carries'])


# --- setting it, with a record ------------------------------------------------

class SetThicknessTest(_Workspace):

    WHO, WHEN = 'a named person', '2026-01-02'

    def _set(self, board, value, name='new.kicad_pcb', **extra):
        return bt.set_thickness(board, value, self.work / name, self.WHO, self.WHEN, **extra)

    def test_a_new_board_is_written_and_the_input_is_not_touched(self):
        board = self.write('board.kicad_pcb', boards.board(1.6))
        before = _sha(board)
        record = self._set(board, 1.0)
        self.assertEqual(_sha(board), before)
        new = self.work / 'new.kicad_pcb'
        self.assertEqual(bt.read(new)['general_mm'], 1.0)
        self.assertEqual(record['input'], {'path': str(board), 'sha256': before})
        self.assertEqual(record['output'], {'path': 'new.kicad_pcb', 'sha256': _sha(new)})
        self.assertEqual((record['old']['general_mm'], record['new']['general_mm']), (1.6, 1.0))
        self.assertTrue(record['old']['equals_engine_default'])
        self.assertEqual((record['authorized_by'], record['date']), (self.WHO, self.WHEN))
        self.assertIs(record['fabricator_confirmed'], False)
        on_disk = json.loads((self.work / 'new.board-thickness.json').read_text(encoding='utf-8'))
        self.assertEqual(on_disk, record)

    def test_only_the_thickness_token_changes(self):
        text = boards.board(1.6)
        board = self.write('board.kicad_pcb', text, bom=True)
        self._set(board, 1.0)
        written = (self.work / 'new.kicad_pcb').read_bytes()
        self.assertTrue(written.startswith(b'\xef\xbb\xbf'))
        self.assertEqual(written.decode('utf-8-sig'),
                         text.replace('\t\t(thickness 1.6)\n', '\t\t(thickness 1)\n'))
        # every footprint text keeps its own (thickness 0.15)
        self.assertEqual(written.count(b'(thickness 0.15)'), text.count('(thickness 0.15)'))

    def test_a_board_that_stated_no_thickness_gains_the_token(self):
        board = self.write('board.kicad_pcb', boards.board(None))
        record = self._set(board, 0.8)
        self.assertIsNone(record['old']['general_mm'])
        self.assertFalse(record['old']['equals_engine_default'])
        self.assertEqual(bt.read(self.work / 'new.kicad_pcb')['general_mm'], 0.8)
        tree = sexpr.parse((self.work / 'new.kicad_pcb').read_text(encoding='utf-8'))
        self.assertEqual(str(sexpr.child(tree, 'general')[1][0]), 'thickness')

    def test_it_is_a_persons_decision_or_it_does_not_happen(self):
        board = self.write('board.kicad_pcb', boards.board(1.6))
        for who, when in ((None, self.WHEN), ('', self.WHEN), ('  ', self.WHEN),
                          (self.WHO, None), (self.WHO, '02.01.2026'), (self.WHO, '2026-1-2')):
            with self.subTest(who=who, when=when):
                with self.assertRaises(bt.BoardThicknessError):
                    bt.set_thickness(board, 1.0, self.work / 'new.kicad_pcb', who, when)
                self.assertFalse((self.work / 'new.kicad_pcb').exists())

    def test_the_input_is_never_the_output_and_nothing_is_replaced(self):
        board = self.write('board.kicad_pcb', boards.board(1.6))
        with self.assertRaises(bt.BoardThicknessError):
            bt.set_thickness(board, 1.0, board, self.WHO, self.WHEN)
        other = self.write('other.kicad_pcb', boards.board(1.2))
        with self.assertRaises(bt.BoardThicknessError):
            bt.set_thickness(board, 1.0, other, self.WHO, self.WHEN)
        self.assertEqual(bt.read(other)['general_mm'], 1.2)
        self.write('taken.board-thickness.json', '{}')
        with self.assertRaises(bt.BoardThicknessError):
            self._set(board, 1.0, name='taken.kicad_pcb')
        self.assertFalse((self.work / 'taken.kicad_pcb').exists())
        with self.assertRaises(bt.BoardThicknessError):
            self._set(board, 1.0, name='new.txt')

    def test_a_thickness_that_is_not_a_positive_length_is_refused(self):
        board = self.write('board.kicad_pcb', boards.board(1.6))
        for value in (0, -1, 'thin', None, True, float('inf')):
            with self.subTest(value=value):
                with self.assertRaises(bt.BoardThicknessError):
                    self._set(board, value)

    def _nothing_written(self):
        self.assertEqual(sorted(path.name for path in self.work.iterdir()),
                         ['board.kicad_pcb'])

    def test_a_mistyped_thickness_never_reaches_a_record(self):
        # Each of these was read as a number and written into the record.
        board = self.write('board.kicad_pcb', boards.board(1.6))
        for value in ('1_0', '1e0', '1E1', '+1.0', ' 1.0', '1.0 ', '1.', '.5', '1,0',
                      '1.0mm', 'nan', 'inf', '１.０', ''):
            with self.subTest(value=value):
                with self.assertRaises(bt.BoardThicknessError):
                    self._set(board, value)
                self._nothing_written()
        # positive control: the plain spelling of the same request is carried out
        record = self._set(board, '1.0')
        self.assertEqual(record['new']['general_mm'], 1.0)
        self.assertEqual(bt.read(self.work / 'new.kicad_pcb')['general_mm'], 1.0)

    def test_a_thickness_outside_the_accepted_range_is_refused_until_the_range_is_stated(self):
        board = self.write('board.kicad_pcb', boards.board(1.6))
        for value in ('16', '100', '0.01', 16, 0.01):
            with self.subTest(value=value):
                with self.assertRaises(bt.BoardThicknessError) as raised:
                    self._set(board, value)
                self.assertIn('outside the accepted range of 0.1 to 10 mm',
                              str(raised.exception))
                self._nothing_written()
        record = self._set(board, '1.0')
        self.assertEqual(record['accepted_range_mm'], [0.1, 10.0])
        self.assertIs(record['range_is_default'], True)
        wide = self._set(board, '16', name='thick.kicad_pcb', maximum_mm='20')
        self.assertEqual(wide['new']['general_mm'], 16.0)
        self.assertEqual(wide['accepted_range_mm'], [0.1, 20.0])
        self.assertIs(wide['range_is_default'], False)
        for low, high in (('2', '1'), ('1_0', None), (None, '2e1'), ('0', None)):
            with self.subTest(low=low, high=high):
                with self.assertRaises(bt.BoardThicknessError):
                    self._set(board, '1.0', name='other.kicad_pcb', minimum_mm=low,
                              maximum_mm=high)
                self.assertFalse((self.work / 'other.kicad_pcb').exists())

    def test_an_impossible_date_never_reaches_a_record(self):
        board = self.write('board.kicad_pcb', boards.board(1.6))
        for when in ('2026-02-30', '2025-02-29', '2026-13-01', '2026-00-10', '2026-04-31',
                     '0000-01-01', '20260102', '2026-W01-1', '9999-99-99',
                     '٢٠٢٦-٠١-٠٢', 20260102):
            with self.subTest(when=when):
                with self.assertRaises(bt.BoardThicknessError) as raised:
                    bt.set_thickness(board, 1.0, self.work / 'new.kicad_pcb', self.WHO, when)
                self.assertIn('real calendar date', str(raised.exception))
                self._nothing_written()
        # positive control: a leap day is a real date
        record = bt.set_thickness(board, 1.0, self.work / 'new.kicad_pcb', self.WHO,
                                  '2024-02-29')
        self.assertEqual(record['date'], '2024-02-29')

    def test_a_plan_states_numbers_not_text(self):
        board = self.write('board.kicad_pcb', boards.board(1.6, boards.stack(1.51)))
        for plan in ({'dielectric 1': '0.91'}, {'dielectric 1': '0_91'},
                     {'dielectric 1': True}, {'dielectric 1': [None]}):
            with self.subTest(plan=plan):
                with self.assertRaises(bt.BoardThicknessError):
                    self._set(board, 1.0, dielectric_plan=plan)
                self._nothing_written()

    def test_a_stack_that_sums_to_another_total_is_refused_with_its_layers(self):
        board = self.write('board.kicad_pcb', boards.board(1.6, boards.stack(1.51)))
        with self.assertRaises(bt.ThicknessFinding) as raised:
            self._set(board, 1.0)
        report = raised.exception.report
        self.assertEqual(report['verdict'], 'stack_disagrees')
        self.assertEqual((report['stack_sum_mm'], report['requested_mm']), (1.6, 1.0))
        self.assertEqual(report['difference_mm'], 0.6)
        self.assertEqual([layer['name'] for layer in report['layers']],
                         ['F.Mask', 'F.Cu', 'dielectric 1', 'B.Cu', 'B.Mask'])
        self.assertEqual(report['dielectric_layers'], ['dielectric 1'])
        self.assertIn('--dielectric-plan', report['how_to_proceed'])
        self.assertFalse((self.work / 'new.kicad_pcb').exists())
        self.assertFalse((self.work / 'new.board-thickness.json').exists())

    def test_nothing_is_scaled_silently(self):
        # The refusal above must not be bypassed by a stack that "nearly" fits.
        board = self.write('board.kicad_pcb', boards.board(1.6, boards.stack(1.51)))
        with self.assertRaises(bt.ThicknessFinding):
            self._set(board, 1.59)

    def test_a_stack_that_already_sums_to_the_new_thickness_only_needs_the_general_value(self):
        board = self.write('board.kicad_pcb', boards.board(1.6, boards.stack(0.91)))
        record = self._set(board, 1.0)
        self.assertEqual(record['old']['stack_sum_mm'], 1.0)
        self.assertIsNone(record['dielectric_plan'])
        self.assertTrue(bt.read(self.work / 'new.kicad_pcb')['consistent'])

    def test_a_dielectric_plan_says_how_and_is_recorded(self):
        board = self.write('board.kicad_pcb', boards.board(1.6, boards.stack(1.51)))
        record = self._set(board, 1.0, dielectric_plan={'dielectric 1': 0.91})
        declared = bt.read(self.work / 'new.kicad_pcb')
        self.assertEqual((declared['general_mm'], declared['stackup']['sum_mm']), (1.0, 1.0))
        self.assertTrue(declared['consistent'])
        self.assertEqual(record['dielectric_plan'],
                         [{'name': 'dielectric 1', 'before_mm': [1.51], 'after_mm': [0.91]}])
        self.assertEqual(record['tokens_changed'], 2)
        # copper and mask are as they were
        self.assertEqual(declared['stackup']['by_kind_mm']['copper'], 0.07)
        self.assertEqual(declared['stackup']['by_kind_mm']['solder_mask'], 0.02)

    def test_a_plan_file_and_sublayers(self):
        board = self.write('board.kicad_pcb',
                           boards.board(1.6, boards.stack(None, sublayers=[1.0, 0.51])))
        plan = self.write('plan.json', json.dumps({'dielectric 1': [0.5, 0.41]}))
        record = self._set(board, 1.0, dielectric_plan=plan)
        self.assertEqual(record['dielectric_plan'][0]['after_mm'], [0.5, 0.41])
        self.assertEqual(bt.read(self.work / 'new.kicad_pcb')['stackup']['sum_mm'], 1.0)

    def test_a_plan_that_does_not_reach_the_total_is_a_finding(self):
        board = self.write('board.kicad_pcb', boards.board(1.6, boards.stack(1.51)))
        with self.assertRaises(bt.ThicknessFinding) as raised:
            self._set(board, 1.0, dielectric_plan={'dielectric 1': 0.8})
        self.assertTrue(raised.exception.report['plan_given'])
        self.assertEqual(raised.exception.report['stack_sum_mm'], 0.89)
        self.assertFalse((self.work / 'new.kicad_pcb').exists())

    def test_a_plan_may_only_name_dielectric_layers_of_this_stack(self):
        board = self.write('board.kicad_pcb', boards.board(1.6, boards.stack(1.51)))
        for plan in ({'F.Cu': 0.018}, {'F.Mask': 0.005}, {'nowhere': 0.9},
                     {'dielectric 1': [0.5, 0.41]}, {'dielectric 1': -0.9}, {}, [0.91]):
            with self.subTest(plan=plan):
                with self.assertRaises(bt.BoardThicknessError):
                    self._set(board, 1.0, dielectric_plan=plan)
                self.assertFalse((self.work / 'new.kicad_pcb').exists())

    def test_a_plan_for_a_board_with_no_stack_is_refused(self):
        board = self.write('board.kicad_pcb', boards.board(1.6))
        with self.assertRaises(bt.BoardThicknessError):
            self._set(board, 1.0, dielectric_plan={'dielectric 1': 0.91})

    def test_a_board_without_a_general_section_cannot_carry_one(self):
        board = self.write('board.kicad_pcb', boards.board(None, general=False))
        with self.assertRaises(bt.BoardThicknessError):
            self._set(board, 1.0)


class CheckAgainstTheRecordTest(_Workspace):

    def _decided(self, value=1.0, stackup=None, plan=None):
        board = self.write('board.kicad_pcb', boards.board(1.6, stackup))
        bt.set_thickness(board, value, self.work / 'new.kicad_pcb', 'a named person',
                         '2026-01-02', dielectric_plan=plan)
        return self.work / 'new.kicad_pcb'

    def test_a_board_with_no_recorded_decision_is_not_verified(self):
        board = self.write('board.kicad_pcb', boards.board(1.6))
        code, report = bt.check(board)
        self.assertEqual(code, 6)
        self.assertEqual(report['verdict'], 'not_verified')
        self.assertTrue(report['equals_engine_default'])
        self.assertIn('engine default', report['reason'])

    def test_a_board_carrying_its_recorded_decision_matches(self):
        code, report = bt.check(self._decided())
        self.assertEqual(code, 0)
        self.assertEqual(report['verdict'], 'match')
        self.assertEqual((report['recorded_mm'], report['replaced_mm']), (1.0, 1.6))
        self.assertEqual(report['authorized_by'], 'a named person')
        self.assertIs(report['fabricator_confirmed'], False)
        self.assertFalse(report['board_changed_since_record'])

    def _record(self, name='new'):
        return self.work / (name + '.board-thickness.json')

    def _edit_record(self, change, name='new'):
        path = self._record(name)
        record = json.loads(path.read_text(encoding='utf-8'))
        change(record)
        path.write_text(json.dumps(record), encoding='utf-8')

    def _move_a_part(self, board):
        text = board.read_text(encoding='utf-8')
        self.assertIn('(at 5 5)', text)
        board.write_text(text.replace('(at 5 5)', '(at 6 5)'), encoding='utf-8')

    def test_later_work_on_the_board_is_a_finding_until_the_record_is_bound_to_it(self):
        # The record is about bytes.  A board that moved on is not those bytes,
        # and reporting that without acting on it let any later file pass.
        new = self._decided()
        bound_to = _sha(new)
        self._move_a_part(new)
        code, report = bt.check(new)
        self.assertEqual(code, 5)
        self.assertEqual(report['verdict'], 'mismatch')
        self.assertTrue(report['board_changed_since_record'])
        self.assertIs(report['thickness_unchanged'], True)
        self.assertEqual(len(report['problems']), 1)
        self.assertIn('not the bytes its record is bound to', report['problems'][0])
        self.assertIn(_sha(new), report['problems'][0])          # both hashes, by value
        self.assertIn(bound_to, report['problems'][0])
        self.assertIn('bind', report['how_to_proceed'])

        code, bound = bt.bind(new, 'a named person', '2026-03-04')
        self.assertEqual(code, 0)
        self.assertIs(bound['bound'], True)
        self.assertEqual(bound['bound_sha256'], [bound_to, _sha(new)])
        record = json.loads(self._record().read_text(encoding='utf-8'))
        self.assertEqual(record['bindings'], [{
            'board_sha256': _sha(new), 'authorized_by': 'a named person',
            'date': '2026-03-04', 'general_mm': 1.0, 'stack_sum_mm': None,
            'note': 'the board changed after the decision and still carries it'}])
        # the decision itself is as it was
        self.assertEqual((record['authorized_by'], record['date'], record['new']['general_mm'],
                          record['output']['sha256']),
                         ('a named person', '2026-01-02', 1.0, bound_to))
        code, report = bt.check(new)
        self.assertEqual((code, report['verdict']), (0, 'match'))
        self.assertTrue(report['board_changed_since_record'])    # still said, now bound
        # and the next change is a finding again
        new.write_text(new.read_text(encoding='utf-8').replace('(at 6 5)', '(at 7 5)'),
                       encoding='utf-8')
        self.assertEqual(bt.check(new)[0], 5)

    def test_the_board_as_it_was_written_stays_bound_after_a_later_binding(self):
        new = self._decided()
        original = new.read_bytes()
        self._move_a_part(new)
        self.assertEqual(bt.bind(new, 'a named person', '2026-03-04')[0], 0)
        new.write_bytes(original)
        self.assertEqual(bt.check(new)[0], 0)

    def test_binding_confirms_and_never_repairs(self):
        new = self._decided()
        new.write_text(new.read_text(encoding='utf-8').replace('(thickness 1)\n',
                                                               '(thickness 1.6)\n'),
                       encoding='utf-8')
        before = self._record().read_bytes()
        code, report = bt.bind(new, 'a named person', '2026-03-04')
        self.assertEqual(code, 5)
        self.assertIs(report['bound'], False)
        self.assertIn('the board carries 1.6 mm, the record says 1 mm', report['problems'][0])
        self.assertEqual(self._record().read_bytes(), before)
        self.assertEqual(bt.check(new)[0], 5)
        # a stack edited away from the decision cannot be bound either
        stacked = self.write('stacked.kicad_pcb', boards.board(1.6, boards.stack(1.51)))
        bt.set_thickness(stacked, 1.0, self.work / 'thin.kicad_pcb', 'a named person',
                         '2026-01-02', dielectric_plan={'dielectric 1': 0.91})
        thin = self.work / 'thin.kicad_pcb'
        thin.write_text(thin.read_text(encoding='utf-8').replace('(thickness 0.91)',
                                                                 '(thickness 1.51)'),
                        encoding='utf-8')
        before = self._record('thin').read_bytes()
        self.assertEqual(bt.bind(thin, 'a named person', '2026-03-04')[0], 5)
        self.assertEqual(self._record('thin').read_bytes(), before)

    def test_binding_is_a_persons_act_on_a_real_date(self):
        new = self._decided()
        self._move_a_part(new)
        before = self._record().read_bytes()
        for who, when in ((None, '2026-03-04'), ('  ', '2026-03-04'),
                          ('a named person', None), ('a named person', '2026-02-30'),
                          ('a named person', '04.03.2026')):
            with self.subTest(who=who, when=when):
                with self.assertRaises(bt.BoardThicknessError):
                    bt.bind(new, who, when)
                self.assertEqual(self._record().read_bytes(), before)
        self.assertEqual(bt.check(new)[0], 5)

    def test_binding_an_unchanged_board_or_an_undecided_one_changes_nothing(self):
        new = self._decided()
        before = self._record().read_bytes()
        code, report = bt.bind(new, 'a named person', '2026-03-04')
        self.assertEqual((code, report['bound']), (0, False))
        self.assertEqual(self._record().read_bytes(), before)
        undecided = self.write('undecided.kicad_pcb', boards.board(1.6))
        code, report = bt.bind(undecided, 'a named person', '2026-03-04')
        self.assertEqual((code, report['verdict'], report['bound']), (6, 'not_verified', False))
        self.assertFalse(self._record('undecided').exists())

    def test_a_record_without_a_person_or_a_date_is_not_a_decision(self):
        def drop(key):
            return lambda record: record.pop(key)

        def put(key, value):
            return lambda record: record.__setitem__(key, value)

        cases = (('authorized_by', drop('authorized_by')), ('authorized_by', put('authorized_by', '')),
                 ('authorized_by', put('authorized_by', '   ')),
                 ('authorized_by', put('authorized_by', None)),
                 ('authorized_by', put('authorized_by', 7)),
                 ('date', drop('date')), ('date', put('date', '')),
                 ('date', put('date', '2026-02-30')), ('date', put('date', '02.01.2026')),
                 ('date', put('date', 20260102)),
                 ('kind', put('kind', 'something else')), ('kind', drop('kind')))
        for word, change in cases:
            with self.subTest(word=word):
                new = self._decided()
                self.assertEqual(bt.check(new)[0], 0)        # positive control
                self._edit_record(change)
                code, report = bt.check(new)
                self.assertEqual(code, 6)
                self.assertEqual(report['verdict'], 'not_verified')
                self.assertIn(word, report['reason'])
                # nobody is reported as having decided it, and nothing is compared
                self.assertNotIn('authorized_by', report)
                self.assertNotIn('problems', report)
                for path in list(self.work.iterdir()):
                    path.unlink()

    def test_a_record_bound_to_no_board_bytes_is_not_verified(self):
        for change in (lambda record: record.pop('output'),
                       lambda record: record['output'].pop('sha256'),
                       lambda record: record['output'].__setitem__('sha256', 'abc'),
                       lambda record: record['output'].__setitem__('sha256', None)):
            new = self._decided()
            self._edit_record(change)
            code, report = bt.check(new)
            self.assertEqual((code, report['verdict']), (6, 'not_verified'))
            self.assertIn('bound to no board bytes', report['reason'])
            for path in list(self.work.iterdir()):
                path.unlink()

    def test_a_default_never_passes_as_a_decision(self):
        # The defect: any record whose number equals the board's was a match --
        # and the engine default equals itself.  Three ways to try it.
        board = self.write('board.kicad_pcb', boards.board(bt.ENGINE_DEFAULT_MM))
        number_only = {'new': {'general_mm': bt.ENGINE_DEFAULT_MM}}
        self._record('board').write_text(json.dumps(number_only), encoding='utf-8')
        code, report = bt.check(board)
        self.assertEqual((code, report['verdict']), (6, 'not_verified'))
        self.assertTrue(report['equals_engine_default'])
        self.assertEqual(len(report['not_verified']), 4)     # kind, person, date, bytes

        # ...with blanks where the person and the date should be
        blanks = dict(number_only, kind='board_thickness_decision', authorized_by='',
                      date='', output={'path': 'board.kicad_pcb', 'sha256': _sha(board)},
                      old={'general_mm': None})
        self._record('board').write_text(json.dumps(blanks), encoding='utf-8')
        self.assertEqual(bt.check(board)[0], 6)

        # ...and a real decision, made about another board, laid beside this one
        other = self.write('other.kicad_pcb', boards.board(1.0, model=boards.STOCK_MODEL))
        bt.set_thickness(other, bt.ENGINE_DEFAULT_MM, self.work / 'decided.kicad_pcb',
                         'a named person', '2026-01-02')
        self.assertEqual(bt.check(self.work / 'decided.kicad_pcb')[0], 0)   # control
        self.assertNotEqual(_sha(self.work / 'decided.kicad_pcb'), _sha(board))
        self._record('board').write_bytes(self._record('decided').read_bytes())
        code, report = bt.check(board)
        self.assertEqual((code, report['verdict']), (5, 'mismatch'))
        self.assertIn('not the bytes its record is bound to', report['problems'][0])
        self.assertIs(report['thickness_unchanged'], True)

    def test_a_binding_without_a_person_a_date_or_a_hash_spoils_the_record(self):
        for change in (lambda b: b.pop('authorized_by'), lambda b: b.pop('date'),
                       lambda b: b.__setitem__('date', '2026-02-30'),
                       lambda b: b.__setitem__('board_sha256', 'abc')):
            new = self._decided()
            self._move_a_part(new)
            self.assertEqual(bt.bind(new, 'a named person', '2026-03-04')[0], 0)
            self.assertEqual(bt.check(new)[0], 0)            # positive control
            self._edit_record(lambda record: change(record['bindings'][0]))
            code, report = bt.check(new)
            self.assertEqual((code, report['verdict']), (6, 'not_verified'))
            self.assertIn('binding 1', report['reason'])
            for path in list(self.work.iterdir()):
                path.unlink()
        new = self._decided()
        self._edit_record(lambda record: record.__setitem__('bindings', 'none'))
        self.assertEqual(bt.check(new)[0], 6)

    def test_a_board_that_says_two_things_is_a_finding_with_or_without_a_record(self):
        board = self.write('two.kicad_pcb', boards.board(1.6, boards.stack(0.91)))
        code, report = bt.check(board)
        self.assertEqual((code, report['verdict']), (5, 'mismatch'))
        self.assertIn('stack sums to 1 mm, its general thickness is 1.6 mm',
                      report['problems'][0])
        # the missing decision is still said, beside the finding
        self.assertIn('no thickness decision is recorded', report['not_verified'][0])

    def test_a_record_that_states_its_number_as_text_is_unreadable(self):
        for value in ('1.0', '1_0', True, None, 0, -1.0):
            new = self._decided()
            self._edit_record(lambda record: record['new'].__setitem__('general_mm', value))
            with self.assertRaises(bt.BoardThicknessError, msg=repr(value)):
                bt.check(new)
            for path in list(self.work.iterdir()):
                path.unlink()
        new = self._decided()
        self._record().write_text('[1.0]', encoding='utf-8')
        with self.assertRaises(bt.BoardThicknessError):
            bt.check(new)

    def test_a_silent_edit_of_the_thickness_is_a_finding(self):
        new = self._decided()
        new.write_text(new.read_text(encoding='utf-8').replace('(thickness 1)\n',
                                                               '(thickness 1.6)\n'),
                       encoding='utf-8')
        code, report = bt.check(new)
        self.assertEqual(code, 5)
        self.assertEqual(report['verdict'], 'mismatch')
        self.assertIn('1.6 mm', report['problems'][0])

    def test_a_stack_edited_away_from_the_decision_is_a_finding(self):
        new = self._decided(stackup=boards.stack(1.51), plan={'dielectric 1': 0.91})
        self.assertEqual(bt.check(new)[0], 0)
        new.write_text(new.read_text(encoding='utf-8').replace('(thickness 0.91)',
                                                               '(thickness 1.51)'),
                       encoding='utf-8')
        code, report = bt.check(new)
        self.assertEqual(code, 5)
        self.assertIn('stack sums to 1.6 mm', report['problems'][0])

    def test_an_unreadable_record_is_a_tooling_failure_not_a_verdict(self):
        new = self._decided()
        (self.work / 'new.board-thickness.json').write_text('{"new": {}}', encoding='utf-8')
        with self.assertRaises(bt.BoardThicknessError):
            bt.check(new)


class CommandLineTest(_Workspace):

    def test_exit_codes_follow_the_contract(self):
        board = self.write('board.kicad_pcb', boards.board(1.6))
        stacked = self.write('stacked.kicad_pcb', boards.board(1.6, boards.stack(1.51)))
        new = self.work / 'new.kicad_pcb'
        decided = ['--authorized-by', 'a named person', '--date', '2026-01-02']

        self.assertEqual(_run(['check', str(board)])[0], 6)
        # no person, no date, no output: tooling refusals, and nothing written
        self.assertEqual(_run(['set', str(board), '1.0', '--out', str(new)])[0], 2)
        self.assertEqual(_run(['set', str(board), '1.0', '--out', str(new),
                               '--authorized-by', 'a named person'])[0], 2)
        code, _, err = _run(['set', str(board), '1.0'] + decided)
        self.assertEqual(code, 2)
        self.assertIn('never written', err)
        self.assertFalse(new.exists())

        code, out, _ = _run(['set', str(board), '1.0', '--out', str(new)] + decided)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['new']['general_mm'], 1.0)
        self.assertEqual(_run(['check', str(new)])[0], 0)
        self.assertEqual(json.loads(_run(['show', str(new)])[1])['general_mm'], 1.0)

        code, out, _ = _run(['set', str(stacked), '1.0', '--out',
                             str(self.work / 'thin.kicad_pcb')] + decided)
        self.assertEqual(code, 5)
        self.assertEqual(json.loads(out)['verdict'], 'stack_disagrees')
        plan = self.write('plan.json', json.dumps({'dielectric 1': 0.91}))
        self.assertEqual(_run(['set', str(stacked), '1.0', '--out',
                               str(self.work / 'thin.kicad_pcb'), '--dielectric-plan',
                               str(plan)] + decided)[0], 0)
        self.assertEqual(_run(['check', str(self.work / 'thin.kicad_pcb')])[0], 0)
        self.assertEqual(_run(['check', str(self.work / 'absent.kicad_pcb')])[0], 2)

    def test_a_mistyped_request_is_exit_2_and_writes_nothing(self):
        board = self.write('board.kicad_pcb', boards.board(1.6))
        new = self.work / 'new.kicad_pcb'
        decided = ['--authorized-by', 'a named person', '--date', '2026-01-02']

        def attempt(thickness, *options):
            code, out, err = _run(['set', str(board), thickness, '--out', str(new)]
                                  + list(options))
            self.assertEqual(out, '', thickness)
            self.assertEqual(sorted(path.name for path in self.work.iterdir()),
                             ['board.kicad_pcb'], thickness)
            return code, json.loads(err)['error']

        for thickness in ('1_0', '1e0', '1E1', '+1.0', ' 1.0', '1.', '.5', '1,0', '1.0mm'):
            code, error = attempt(thickness, *decided)
            self.assertEqual(code, 2, thickness)
            self.assertIn('plain decimal', error)
        for thickness in ('16', '0.01'):
            code, error = attempt(thickness, *decided)
            self.assertEqual(code, 2, thickness)
            self.assertIn('outside the accepted range', error)
            self.assertIn('--min-mm / --max-mm', error)
        for when in ('2026-02-30', '2026-13-01', '20260102'):
            code, error = attempt('1.0', '--authorized-by', 'a named person', '--date', when)
            self.assertEqual(code, 2, when)
            self.assertIn('real calendar date', error)
        for bounds in (['--max-mm', '2e1'], ['--min-mm', '1_0'], ['--min-mm', '5']):
            self.assertEqual(attempt('1.0', *(decided + bounds))[0], 2, bounds)

        # positive controls: the same command with the request typed plainly
        code, out, _ = _run(['set', str(board), '1.0', '--out', str(new)] + decided)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['accepted_range_mm'], [0.1, 10.0])
        code, out, _ = _run(['set', str(board), '16', '--out', str(self.work / 'thick.kicad_pcb'),
                             '--max-mm', '20'] + decided)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['new']['general_mm'], 16.0)

    def test_check_and_bind_keep_the_exit_contract(self):
        board = self.write('board.kicad_pcb', boards.board(1.6))
        new = self.work / 'new.kicad_pcb'
        record = self.work / 'new.board-thickness.json'
        person = ['--authorized-by', 'a named person']
        self.assertEqual(_run(['set', str(board), '1.0', '--out', str(new)] + person
                              + ['--date', '2026-01-02'])[0], 0)
        self.assertEqual(_run(['check', str(new)])[0], 0)

        new.write_text(new.read_text(encoding='utf-8').replace('(at 5 5)', '(at 6 5)'),
                       encoding='utf-8')
        code, out, _ = _run(['check', str(new)])
        self.assertEqual(code, 5)
        self.assertIn('not the bytes its record is bound to', json.loads(out)['problems'][0])
        # binding needs a person and a real date, like the decision did
        self.assertEqual(_run(['bind', str(new)])[0], 2)
        self.assertEqual(_run(['bind', str(new)] + person)[0], 2)
        self.assertEqual(_run(['bind', str(new)] + person + ['--date', '2026-02-30'])[0], 2)
        self.assertEqual(_run(['check', str(new)])[0], 5)
        code, out, _ = _run(['bind', str(new)] + person + ['--date', '2026-03-04'])
        self.assertEqual(code, 0)
        self.assertIs(json.loads(out)['bound'], True)
        self.assertEqual(_run(['check', str(new)])[0], 0)

        # a record that loses its person is not verified: 6, not 0 and not 2
        stripped = json.loads(record.read_text(encoding='utf-8'))
        stripped['authorized_by'] = ''
        record.write_text(json.dumps(stripped), encoding='utf-8')
        code, out, _ = _run(['check', str(new)])
        self.assertEqual(code, 6)
        self.assertEqual(json.loads(out)['verdict'], 'not_verified')
        self.assertEqual(_run(['bind', str(new)] + person + ['--date', '2026-03-05'])[0], 6)
        # a silent edit of the thickness cannot be bound
        stripped['authorized_by'] = 'a named person'
        record.write_text(json.dumps(stripped), encoding='utf-8')
        self.assertEqual(_run(['check', str(new)])[0], 0)
        new.write_text(new.read_text(encoding='utf-8').replace('(thickness 1)\n',
                                                               '(thickness 1.6)\n'),
                       encoding='utf-8')
        self.assertEqual(_run(['bind', str(new)] + person + ['--date', '2026-03-05'])[0], 5)
        self.assertEqual(_run(['check', str(new)])[0], 5)
        record.write_text('not json', encoding='utf-8')
        self.assertEqual(_run(['check', str(new)])[0], 2)

    def test_the_source_command_reads_a_source_document(self):
        source = self.write('source.brd', _source(_params('(1*16)', SIXTEEN, FIFTEEN)).decode())
        code, out, _ = _run(['source', str(source)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['legacy_parameters']['sum_mm'], 1.57)
        self.assertEqual(_run(['source', str(self.write('junk.brd', 'not xml'))])[0], 2)


# --- the gate clause ----------------------------------------------------------

class GateClauseTest(_Workspace):

    def _clause(self, text, stated):
        return gate.board_thickness_clause(self.write('board.kicad_pcb', text), stated)

    def test_a_stated_thickness_the_board_carries_passes(self):
        clause = self._clause(boards.board(1.0), 1.0)
        self.assertEqual((clause['id'], clause['kind'], clause['status']),
                         ('F11_board_thickness', 'hard', 'pass'))
        self.assertEqual(clause['detail']['origin'], 'spec')

    def test_an_unstated_thickness_is_not_verified_never_a_pass(self):
        clause = self._clause(boards.board(1.6), None)
        self.assertEqual(clause['status'], 'not_verified')
        self.assertIn('engine default', clause['reason'])
        self.assertIn('nobody decided', clause['reason'])
        self.assertEqual(clause['detail']['origin'], 'engine_default')

    def test_a_board_that_carries_another_value_than_the_spec_fails(self):
        clause = self._clause(boards.board(1.6), 1.0)
        self.assertEqual(clause['status'], 'fail')
        self.assertIn('the spec states 1.0 mm, the board carries 1.6 mm',
                      clause['detail']['reason'])

    def test_a_board_whose_stack_contradicts_its_thickness_fails_either_way(self):
        for stated in (1.6, None):
            clause = self._clause(boards.board(1.6, boards.stack(0.91)), stated)
            self.assertEqual(clause['status'], 'fail', stated)
            self.assertIn('stack sums to 1.0 mm', clause['detail']['reason'])

    def test_the_clause_is_registered_and_cannot_be_waived(self):
        self.assertIn(('F11_board_thickness', 'board thickness stated'), gate._BOARD_CLAUSES)
        self.assertEqual(gate._FAILURE_TYPE['F11_board_thickness'], 'board_thickness_mismatch')
        self.assertIn('board_thickness_mismatch', gate.DETECTORS)
        waivers = self.write('waivers.yaml',
                             'waivers:\n  - clause: F11_board_thickness\n    reason: "x"\n'
                             '    authorized_by: "y"\n    date: "2026-01-02"\n')
        with self.assertRaises(gate.GateError):
            gate.load_waivers(waivers)

    def test_the_registry_names_the_failure_mode(self):
        registry = Path(__file__).resolve().parents[1] / 'checks' / 'registry.yaml'
        entries = gate.load_registry(registry)
        self.assertEqual(gate.validate_registry(entries), [])
        self.assertIn(('F11_board_thickness', 'board_thickness_mismatch'),
                      {(entry['clause'], entry['match']) for entry in entries})


class ImportRepairTest(unittest.TestCase):

    def test_a_thickness_repair_is_refused_when_the_stack_says_otherwise(self):
        tree = sexpr.parse(boards.board(1.6, boards.stack(1.51)))
        with self.assertRaises(ValueError) as raised:
            repair_geometry.repair(tree, thickness_mm=1.0)
        self.assertIn('stack sums to 1.6 mm', str(raised.exception))
        self.assertEqual(bt.read(sexpr.dumps(tree))['general_mm'], 1.6)

    def test_a_thickness_repair_still_applies_where_nothing_contradicts_it(self):
        tree = sexpr.parse(boards.board(1.6))
        changes = repair_geometry.repair(tree, thickness_mm=1.0)
        self.assertEqual(changes, [dict(kind='source_board_thickness', before_mm=1.6,
                                        after_mm=1.0)])
        agreeing = sexpr.parse(boards.board(1.6, boards.stack(0.91)))
        repair_geometry.repair(agreeing, thickness_mm=1.0)
        self.assertTrue(bt.read(sexpr.dumps(agreeing))['consistent'])

    def test_a_thickness_repair_takes_a_number_and_nothing_else(self):
        for value in (True, '1.0', '1_0', [1.0], 0, -1.0, float('nan'), float('inf')):
            tree = sexpr.parse(boards.board(1.6))
            with self.subTest(value=value):
                with self.assertRaises(ValueError) as raised:
                    repair_geometry.repair(tree, thickness_mm=value)
                self.assertIn('Positive board thickness required', str(raised.exception))
                self.assertEqual(bt.read(sexpr.dumps(tree))['general_mm'], 1.6)


# --- the height instrument ----------------------------------------------------

def _glb(path, nodes, meshes):
    """A minimal GLB: ``meshes`` is a list of ``(vertices, metallic)``."""
    binary, views, accessors, materials, mesh_docs = bytearray(), [], [], [], []
    for vertices, metallic in meshes:
        raw = b''.join(struct.pack('<fff', *vertex) for vertex in vertices)
        views.append({'buffer': 0, 'byteOffset': len(binary), 'byteLength': len(raw)})
        binary.extend(raw)
        # min/max deliberately wrong: the instrument must read the vertices.
        accessors.append({'bufferView': len(views) - 1, 'componentType': 5126,
                          'count': len(vertices), 'type': 'VEC3',
                          'min': [9, 9, 9], 'max': [9, 9, 9]})
        materials.append({'pbrMetallicRoughness': {'metallicFactor': metallic}})
        mesh_docs.append({'primitives': [{'attributes': {'POSITION': len(accessors) - 1},
                                          'material': len(materials) - 1}]})
    doc = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}],
           'nodes': nodes, 'meshes': mesh_docs, 'accessors': accessors,
           'bufferViews': views, 'materials': materials,
           'buffers': [{'byteLength': len(binary)}]}
    _write_glb(path, doc, binary)


class HeightInstrumentTest(_Workspace):

    def test_heights_come_from_the_vertices_through_every_transform(self):
        slab = [(0, 0, 0), (0.02, 0, 0.01), (0.02, 0.00091, 0.01), (0, 0.00091, 0)]
        part = [(0, 0, 0), (0.001, 0.00045, 0.001)]
        half_turn_about_x = [1.0, 0.0, 0.0, 0.0]            # quaternion x, y, z, w
        nodes = [
            {'name': 'root', 'children': [1, 2, 3]},
            {'name': 'body', 'mesh': 0},
            {'name': 'R1', 'translation': [0.005, 0.000995, 0.005], 'children': [4]},
            {'name': 'R2', 'translation': [0.015, -0.000085, 0.005],
             'rotation': half_turn_about_x, 'children': [5]},
            {'name': 'R1 shape', 'mesh': 1},
            {'name': 'R2 shape', 'mesh': 1},
        ]
        path = self.work / 'model.glb'
        _glb(path, nodes, [(slab, 0.0), (part, 0.0)])
        rows = {row['name']: row for row in thickness3d.node_heights(path)}
        self.assertEqual(rows['body']['up_mm'], [0.0, 0.91])
        self.assertEqual(rows['R1']['origin_up_mm'], 0.995)
        self.assertEqual(rows['R1']['up_mm'], [0.995, 1.445])
        # mounted on the bottom face: turned over, so it hangs below its origin
        self.assertEqual(rows['R2']['origin_up_mm'], -0.085)
        self.assertEqual(rows['R2']['up_mm'], [-0.535, -0.085])

    def test_a_matrix_spelling_gives_the_same_heights(self):
        part = [(0, 0, 0), (0.001, 0.00045, 0.001)]
        turned = [1, 0, 0, 0, 0, -1, 0, 0, 0, 0, -1, 0, 0.015, -0.000085, 0.005, 1]
        path = self.work / 'model.glb'
        _glb(path, [{'name': 'root', 'children': [1]},
                    {'name': 'R2', 'matrix': turned, 'mesh': 0}], [(part, 0.0)])
        row = thickness3d.node_heights(path)[0]
        self.assertEqual((row['origin_up_mm'], row['up_mm']), (-0.085, [-0.535, -0.085]))

    def test_a_comparison_names_what_moved_and_by_how_much(self):
        def measurement(thickness, top):
            return {'board_sha256': 'x', 'declared': {'general_mm': thickness},
                    'body': {'bottom_up_mm': 0.0, 'top_up_mm': top, 'thickness_mm': top},
                    'outermost': {'bottom_up_mm': -0.075, 'top_up_mm': top + 0.075},
                    'placements': [
                        {'reference': 'R1', 'side': 'top', 'origin_up_mm': top + 0.085,
                         'body_up_mm': [top + 0.085, top + 0.535]},
                        {'reference': 'R2', 'side': 'bottom', 'origin_up_mm': -0.085,
                         'body_up_mm': [-0.535, -0.085]}]}
        result = thickness3d.compare(measurement(1.6, 1.51), measurement(1.0, 0.91))
        self.assertEqual(result['delta']['declared_thickness_mm'], -0.6)
        self.assertEqual(result['delta']['body_thickness_mm'], -0.6)
        self.assertEqual(result['delta']['body_bottom_up_mm'], 0.0)
        self.assertEqual(result['delta']['body_top_up_mm'], -0.6)
        moved = {row['reference']: row['origin_delta_mm'] for row in result['placements']}
        self.assertEqual(moved, {'R1': -0.6, 'R2': 0.0})
        self.assertEqual(result['second']['bottom_model_origins_up_mm'], [-0.085])

    def test_the_allowance_is_the_outer_copper_and_mask_only(self):
        plain = bt.read(boards.board(1.0))
        self.assertEqual(bt.engine_outer_allowance_mm(plain), 0.09)
        heavy_outer = bt.read(boards.board(1.0, boards.stack(0.84, copper_mm=0.07)))
        self.assertEqual(bt.engine_outer_allowance_mm(heavy_outer), 0.16)
        # inner copper is inside the exported body, so it is not part of it
        heavy_inner = bt.read(boards.board(1.0, boards.stack(0.43, inner=(0.17, 0.07)),
                                           copper_layers=4))
        self.assertEqual(bt.engine_outer_allowance_mm(heavy_inner), 0.09)
        self.assertIsNone(bt.engine_outer_allowance_mm(bt.read(boards.board(None))))


class HeightInstrumentCanFailTest(_Workspace):
    """The instrument produces ``findings`` and exit 5, not only ``passed``.

    Its expected body used to be derived from the very stack sum the engine
    follows, so a board that states two thicknesses passed, and no test ever saw
    the instrument fail.  Here the engine is replaced by an exporter that writes
    a slab of a chosen thickness, so both judgements can be driven to a finding;
    ``test_board_thickness_engine.py`` shows the same verdicts on real exports.
    """

    def _exporter(self, body_mm):
        """A stand-in for the engine's export: a slab ``body_mm`` tall, a part a face."""
        def export(_board, out_path):
            top = body_mm / 1000.0
            slab = [(0, 0, 0), (0.02, 0, 0.01), (0.02, top, 0.01), (0, top, 0)]
            part = [(0, 0, 0), (0.001, 0.00045, 0.001)]
            nodes = [{'name': 'root', 'children': [1, 2, 3]},
                     {'name': 'body', 'mesh': 0},
                     {'name': 'R1', 'translation': [0.005, top + 0.000085, 0.005],
                      'children': [4]},
                     {'name': 'R2', 'translation': [0.015, -0.000085, 0.005],
                      'rotation': [1.0, 0.0, 0.0, 0.0], 'children': [5]},
                     {'name': 'R1 shape', 'mesh': 1}, {'name': 'R2 shape', 'mesh': 1}]
            _glb(out_path, nodes, [(slab, 0.0), (part, 0.0)])
        return export

    def _measure(self, name, text, body_mm):
        board = self.write(name + '.kicad_pcb', text)
        with mock.patch.object(thickness3d.board3d, 'export_model', self._exporter(body_mm)):
            return thickness3d.measure(board, self.work / (name + '-3d'))

    def _main(self, name, text, body_mm, compare=None):
        argv = [str(self.write(name + '.kicad_pcb', text)), '--out',
                str(self.work / (name + '-out'))]
        if compare is not None:
            argv += ['--compare', str(self.write(name + '-other.kicad_pcb', compare))]
        out = io.StringIO()
        with mock.patch.object(thickness3d.board3d, 'export_model', self._exporter(body_mm)), \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = thickness3d.main(argv)
        written = json.loads((self.work / (name + '-out') / 'thickness3d.json')
                             .read_text(encoding='utf-8'))
        return code, json.loads(out.getvalue()), written

    def test_a_body_that_follows_the_one_declared_thickness_passes(self):
        # positive control for everything below: same exporter, consistent boards
        plain = self._measure('plain', boards.board(1.0), 0.91)
        self.assertEqual((plain['status'], plain['findings']), ('passed', []))
        self.assertEqual(plain['body']['expected_thickness_mm'], 0.91)
        stacked = self._measure('stacked', boards.board(1.0, boards.stack(0.91)), 0.91)
        self.assertEqual((stacked['status'], stacked['findings']), ('passed', []))
        self.assertEqual(self._main('ok', boards.board(1.0), 0.91)[0], 0)
        # bottom-side parts hang below the bottom face, top-side parts stand on the top
        sides = {p['reference']: (p['side'], p['origin_up_mm']) for p in plain['placements']}
        self.assertEqual(sides, {'R1': ('top', 0.995), 'R2': ('bottom', -0.085)})

    def test_a_board_that_states_two_thicknesses_is_a_finding_with_both_numbers(self):
        # General 1.6 mm beside a stack summing to 1.0 mm; the export follows the
        # stack (0.91 mm body), which is exactly what used to make this pass.
        text = boards.board(1.6, boards.stack(0.91))
        result = self._measure('two', text, 0.91)
        self.assertEqual(result['status'], 'findings')
        self.assertEqual(len(result['findings']), 1)
        finding = result['findings'][0]
        self.assertEqual(finding['kind'], 'declaration_inconsistent')
        self.assertEqual((finding['general_mm'], finding['stack_sum_mm']), (1.6, 1.0))
        self.assertEqual(finding['difference_mm'], 0.6)
        self.assertEqual((finding['body_mm'], finding['body_if_general_mm'],
                          finding['body_if_stack_mm']), (0.91, 1.51, 0.91))
        self.assertEqual(finding['body_follows'], 'stack')
        self.assertIn('general thickness of 1.6 mm', finding['message'])
        self.assertIn('sums to 1 mm', finding['message'])

        code, printed, written = self._main('two-cli', text, 0.91)
        self.assertEqual(code, 5)
        self.assertEqual(printed['status'], ['findings'])
        self.assertEqual((printed['declared_thickness_mm'], printed['effective_thickness_mm']),
                         (1.6, 1.0))
        self.assertEqual(printed['findings'][0][0]['kind'], 'declaration_inconsistent')
        self.assertEqual(written['first']['status'], 'findings')
        self.assertEqual(written['first']['findings'][0]['stack_sum_mm'], 1.0)

    def test_which_declaration_the_body_follows_is_measured_not_assumed(self):
        text = boards.board(1.6, boards.stack(0.91))
        by_general = self._measure('general', text, 1.51)['findings']
        self.assertEqual([f['kind'] for f in by_general],
                         ['declaration_inconsistent', 'body_not_as_declared'])
        self.assertEqual(by_general[0]['body_follows'], 'general')
        neither = self._measure('neither', text, 1.2)['findings']
        self.assertEqual(neither[0]['body_follows'], 'neither')
        self.assertEqual(len(neither), 2)

    def test_a_body_that_does_not_follow_the_declared_thickness_is_a_finding(self):
        # A board declared 1.0 mm whose export is the default's body.
        result = self._measure('stale', boards.board(1.0), 1.51)
        self.assertEqual(result['status'], 'findings')
        finding, = result['findings']
        self.assertEqual(finding['kind'], 'body_not_as_declared')
        self.assertEqual((finding['declared_mm'], finding['expected_body_mm'],
                          finding['body_mm'], finding['difference_mm']),
                         (1.0, 0.91, 1.51, 0.6))
        code, printed, written = self._main('stale-cli', boards.board(1.0), 1.51)
        self.assertEqual(code, 5)
        self.assertEqual(written['first']['findings'][0]['kind'], 'body_not_as_declared')
        # the same holds with a detailed stack that agrees with the general value
        stacked = self._measure('stale-stack', boards.board(1.0, boards.stack(0.91)), 0.8)
        self.assertEqual([f['kind'] for f in stacked['findings']], ['body_not_as_declared'])

    def test_the_tolerance_is_float_noise_and_no_more(self):
        self.assertEqual(self._measure('near', boards.board(1.0), 0.911)['status'], 'passed')
        self.assertEqual(self._measure('off', boards.board(1.0), 0.915)['status'], 'findings')
        self.assertEqual(self._measure('under', boards.board(1.0), 0.905)['status'], 'findings')

    def test_a_finding_is_never_outranked_by_not_verified_or_a_pass(self):
        silent = boards.board(None)
        self.assertEqual(self._measure('silent', silent, 1.51)['status'], 'not_verified')
        self.assertEqual(self._main('silent-cli', silent, 1.51)[0], 6)
        two = boards.board(1.6, boards.stack(0.91))
        # one board passes or is unverified, the other has a finding: 5 either way
        code, printed, _ = self._main('mixed', boards.board(1.0), 0.91, compare=two)
        self.assertEqual((code, printed['status']), (5, ['passed', 'findings']))
        code, printed, _ = self._main('mixed-silent', silent, 0.91, compare=two)
        self.assertEqual((code, printed['status']), (5, ['not_verified', 'findings']))

    def test_the_judgement_is_plain_arithmetic(self):
        consistent = bt.read(boards.board(1.0, boards.stack(0.91)))
        self.assertEqual(thickness3d.judge(consistent, 0.91),
                         {'expected_thickness_mm': 0.91, 'outer_allowance_mm': 0.09,
                          'findings': [], 'status': 'passed'})
        heavy = bt.read(boards.board(1.6, boards.stack(0.84, copper_mm=0.07)))
        verdict = thickness3d.judge(heavy, 0.84)
        self.assertEqual(verdict['status'], 'findings')
        self.assertEqual((verdict['findings'][0]['general_mm'],
                          verdict['findings'][0]['stack_sum_mm'],
                          verdict['findings'][0]['body_if_general_mm']), (1.6, 1.0, 1.44))
        self.assertEqual(thickness3d.judge(bt.read(boards.board(None)), 1.51)['status'],
                         'not_verified')


class NoHeightOfItsOwnTest(unittest.TestCase):
    """Nothing that builds or draws the 3D model may hold a board height.

    The heights come out of the engine's export of the board file.  The figures
    below are what that export gives on the default stack -- the default
    thickness, its body, and the two model-origin planes -- so any of them
    written into a producer or the viewer is a height that would not follow the
    board.  A scan, because a constant like that is invisible in a rendering.
    """

    REVIEW = Path(thickness3d.__file__).resolve().parent
    MODULES = ('board3d.py', 'derived3d.py', 'glb_features.py', 'glb_optimize.py',
               'step3d.py', 'assembly_models.py', 'thickness3d.py')
    ASSETS = ('viewer3d.js', 'controls.js', 'loader.js', 'rotations.js')
    # The bottom plane is matched with its sign: unsigned, the same digits are a
    # colour component in two of these files.
    HEIGHT = re.compile(r'(?:(?<![\d.])(?:1\.6|1\.51|1\.595|0\.0016)|-\s*0?\.085)(?!\d)')

    def _lines(self):
        paths = [self.REVIEW / name for name in self.MODULES]
        paths += [self.REVIEW / 'assets' / 'viewer3d' / name for name in self.ASSETS]
        for path in paths:
            text = path.read_text(encoding='utf-8')
            self.assertGreater(len(text), 200, path.name)
            for number, line in enumerate(text.splitlines(), 1):
                yield path.name, number, line

    def test_no_default_stack_height_is_written_down(self):
        found = [(name, number, line.strip()[:80]) for name, number, line in self._lines()
                 if self.HEIGHT.search(line)]
        self.assertEqual(found, [])

    def test_the_scan_can_fail(self):
        for sample in ('y = 1.595', 'offset=-0.085', 'thickness = 1.6', 'top=1.51;',
                       'z = - .085'):
            self.assertTrue(self.HEIGHT.search(sample), sample)
        for sample in ('row 11.6', '-0.0850', 'x = 21.51', '1.60', '[.033,.165,.085]'):
            self.assertFalse(self.HEIGHT.search(sample), sample)


if __name__ == '__main__':
    unittest.main()

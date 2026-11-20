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

    def test_later_work_on_the_board_does_not_break_the_match(self):
        new = self._decided()
        new.write_text(new.read_text(encoding='utf-8').replace('(at 5 5)', '(at 6 5)'),
                       encoding='utf-8')
        code, report = bt.check(new)
        self.assertEqual(code, 0)
        self.assertTrue(report['board_changed_since_record'])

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

"""The model-status reader of the workbench page, on a synthetic map and report.

What is defended: the page shows the check tool's own statuses and values and
computes none; a result made for another board or another map is refused; a
summary that disagrees with its parts is refused; a part without a model is
"no model", a part without a check is "not checked", and neither is a pass.
"""
import copy
import json
import unittest

from kicad_fusion.review import model_status

BOARD_SHA = 'b' * 12
MAP_SHA = 'm' * 12

MAP = {'schema_version': 1, 'note': 'Models taken from the supplied assembly.',
       'missing_models': ['H2', 'H1'],
       'models': {'@J1': {'path': 'models/aa.step', 'sha256': 'f' * 12, 'footprint': 'CONN_6'},
                  'RES_0402': {'path': 'models\\bb.step', 'sha256': 'e' * 12}}}


def check(status, **values):
    return dict(values, status=status)


def report():
    return {
        'schema_version': 1, 'tool': 'the.fit.tool',
        'board': {'path': 'ignored', 'sha256': BOARD_SHA, 'thickness_mm': 1.6},
        'model_map': {'path': 'ignored', 'sha256': MAP_SHA},
        'frame': 'heights are measured from the seat plane',
        'board_checks': {
            'coverage': check('pass', footprints=4, modelled=2),
            'thickness': dict(check('mismatch', board_thickness_mm=1.6, tolerance_mm=0.01,
                                    stated=[{'label': 'owner', 'thickness_mm': 1.0,
                                             'board_minus_stated_mm': 0.6, 'agrees': False}]),
                              note='the thickness moves the bottom face')},
        'parts': [
            {'reference': 'J1', 'footprint': 'CONN_6', 'side': 'top', 'source': 'model map entry @J1',
             'status': 'mismatch',
             'model': {'declared_path': 'models/aa.step', 'sha256': 'f' * 12},
             'checks': {
                 'file': check('pass', sha256='f' * 12, recorded_sha256='f' * 12),
                 'scale': check('pass', ratio=1.1045, assigned_scale=[1.0, 1.0, 1.0]),
                 'pads': check('pass', copper_pads=8, reached=8, not_reached=[]),
                 'orientation': check('not checked: no orientation feature',
                                      pads_reached_by_turn_deg={'0': 8, '180': 8}),
                 'seat': dict(check('mismatch', seat_mm=-0.7096, max_sink_mm=0.02),
                              detail='sunk 0.7096 mm into the board'),
                 'height': check('not checked: no height limit supplied', height_above_surface_mm=3.69,
                                 limit_mm=None)}},
            {'reference': 'R1', 'footprint': 'RES_0402', 'side': 'bottom',
             'source': 'model map entry for footprint RES_0402', 'status': 'pass',
             'model': {'declared_path': 'models/bb.step', 'sha256': 'e' * 12},
             'checks': {'file': check('pass', sha256='e' * 12), 'seat': check('pass', seat_mm=0.0)}}],
        'unmodelled': [{'reference': 'H1', 'footprint': 'HOLE', 'side': 'top',
                        'status': 'declared without a model (missing_models)'}],
        'summary': {'exit_code': 5, 'scope': 'fit screen only',
                    'mismatches': [{'reference': '(board)', 'check': 'thickness'},
                                   {'reference': 'J1', 'check': 'seat', 'detail': 'sunk'}]}}


class MapTest(unittest.TestCase):

    def setUp(self):
        self.map = model_status.read_map(json.dumps(MAP), source='map.json')

    def test_entries_note_and_declared_missing_references(self):
        self.assertEqual(self.map['note'], 'Models taken from the supplied assembly.')
        self.assertEqual(self.map['missing'], ['H1', 'H2'])
        self.assertEqual(self.map['entries']['@J1'], {'file': 'aa.step', 'sha256': 'f' * 12,
                                                      'footprint': 'CONN_6'})
        self.assertEqual(self.map['entries']['RES_0402']['file'], 'bb.step')

    def test_the_source_of_a_reference_is_its_own_entry_then_its_footprint(self):
        own = model_status.map_source(self.map, 'J1', 'CONN_6')
        self.assertEqual((own['state'], own['text'], own['file']),
                         ('modelled', 'model map entry @J1', 'aa.step'))
        family = model_status.map_source(self.map, 'R7', 'RES_0402')
        self.assertEqual((family['state'], family['text']),
                         ('modelled', 'model map entry for footprint RES_0402'))

    def test_a_declared_missing_reference_has_no_model_and_says_why(self):
        missing = model_status.map_source(self.map, 'H1', 'HOLE')
        self.assertEqual(missing['state'], 'no_model')
        self.assertIn('missing_models', missing['text'])
        unknown = model_status.map_source(self.map, 'X9', 'OTHER')
        self.assertEqual(unknown['state'], 'unknown')

    def test_a_map_of_another_shape_is_refused(self):
        for text in ('[]', '{"schema_version": 2, "models": {}}', '{"schema_version": 1}',
                     '{"schema_version": 1, "models": {"@A": 3}}',
                     '{"schema_version": 1, "models": {}, "missing_models": "A"}', 'not json'):
            with self.assertRaises(ValueError, msg=text):
                model_status.read_map(text, source='map.json')


class CheckTest(unittest.TestCase):

    def read(self, document=None, **binding):
        return model_status.read_check(json.dumps(document or report()), source='fit.json', **binding)

    def test_statuses_values_and_reasons_are_the_reports_own(self):
        result = self.read(board_sha256=BOARD_SHA, map_sha256=MAP_SHA)
        part = result['parts']['J1']
        self.assertEqual((part['state'], part['status'], part['side'], part['source'], part['file']),
                         ('mismatch', 'mismatch', 'top', 'model map entry @J1', 'aa.step'))
        checks = {c['name']: c for c in part['checks']}
        self.assertEqual(list(checks), ['file', 'scale', 'pads', 'orientation', 'seat', 'height'])
        self.assertEqual((checks['seat']['state'], checks['seat']['detail'], checks['seat']['measured']),
                         ('mismatch', 'sunk 0.7096 mm into the board',
                          'lowest point above the surface: -0.7096 mm'))
        self.assertEqual((checks['orientation']['state'], checks['orientation']['reason']),
                         ('not_checked', 'no orientation feature'))
        self.assertEqual(checks['height']['reason'], 'no height limit supplied')
        self.assertEqual(checks['pads']['measured'], 'copper pads reached: 8 of 8')
        self.assertEqual(checks['scale']['measured'], 'model extent / footprint extent: 1.1045')
        # every recorded value is listed, none dropped, none invented
        self.assertEqual(checks['seat']['values'], [['seat mm', '-0.7096'], ['max sink mm', '0.02']])
        self.assertEqual(checks['height']['values'],
                         [['height above surface mm', '3.69'], ['limit mm', 'none']])
        self.assertEqual(checks['scale']['values'][1], ['assigned scale', '1.0, 1.0, 1.0'])

    def test_the_plain_summary_counts_what_the_checks_say(self):
        result = self.read()
        self.assertEqual(result['parts']['J1']['summary'],
                         'Does not fit: seat (sunk 0.7096 mm into the board). '
                         '3 pass, 1 mismatch, 2 not checked of 6.')
        self.assertEqual(result['parts']['R1']['summary'],
                         'Fits: all 2 checks pass. 2 pass, 0 mismatch, 0 not checked of 2.')
        self.assertEqual(result['counts'], {'pass': 1, 'mismatch': 1, 'not_checked': 0, 'parts': 2,
                                            'unmodelled': 1})
        self.assertEqual(result['unmodelled'], {'H1': {
            'footprint': 'HOLE', 'side': 'top', 'status': 'declared without a model (missing_models)'}})
        self.assertEqual((result['scope'], result['exit_code'], result['tool']),
                         ('fit screen only', 5, 'the.fit.tool'))

    def test_a_part_that_only_lacks_checks_is_not_checked_never_a_pass(self):
        document = report()
        part = document['parts'][0]
        part['checks']['seat'] = check('pass', seat_mm=0.0)
        part['status'] = 'not checked'
        document['summary']['mismatches'] = [{'reference': '(board)', 'check': 'thickness'}]
        result = self.read(document)
        self.assertEqual(result['parts']['J1']['state'], 'not_checked')
        self.assertTrue(result['parts']['J1']['summary'].startswith(
            'No mismatch found, but 2 of 6 checks could not be run.'))

    def test_mismatches_are_listed_per_part_and_for_the_board(self):
        result = self.read()
        self.assertEqual(result['mismatches'], [
            {'reference': 'J1', 'scope': 'part', 'check': 'seat',
             'detail': 'sunk 0.7096 mm into the board', 'side': 'top'},
            {'reference': '', 'scope': 'board', 'check': 'thickness', 'side': '',
             'detail': 'board file 1.6 mm; stated by owner: 1.0 mm (board file differs by 0.6 mm)'}])
        board = {c['name']: c for c in result['board_checks']}
        self.assertEqual((board['coverage']['state'], board['thickness']['state']), ('pass', 'mismatch'))
        self.assertEqual(board['thickness']['note'], 'the thickness moves the bottom face')

    def test_a_result_for_another_board_or_another_map_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'made for another board'):
            self.read(board_sha256='c' * 12)
        with self.assertRaisesRegex(ValueError, 'made with another model map'):
            self.read(board_sha256=BOARD_SHA, map_sha256='n' * 12)
        document = report()
        del document['board']
        with self.assertRaisesRegex(ValueError, 'made for another board'):
            self.read(document, board_sha256=BOARD_SHA)

    def test_a_summary_that_disagrees_with_its_parts_is_refused(self):
        for mismatches in ([{'reference': 'J1', 'check': 'seat'}],
                           [{'reference': '(board)', 'check': 'thickness'},
                            {'reference': 'J1', 'check': 'seat'}, {'reference': 'J1', 'check': 'seat'}],
                           [{'reference': '(board)', 'check': 'thickness'},
                            {'reference': 'R1', 'check': 'seat'}]):
            document = report()
            document['summary']['mismatches'] = mismatches
            with self.assertRaisesRegex(ValueError, 'does not list the mismatches of its parts'):
                self.read(document)

    def test_an_unknown_status_and_a_part_status_that_contradicts_its_checks_are_refused(self):
        document = report()
        document['parts'][1]['checks']['seat']['status'] = 'ok'
        with self.assertRaisesRegex(ValueError, "R1 / seat has a status this page cannot show: 'ok'"):
            self.read(document)
        document = report()
        document['parts'][0]['status'] = 'pass'
        with self.assertRaisesRegex(ValueError, 'J1 is reported pass but its checks say mismatch'):
            self.read(document)

    def test_malformed_reports_are_refused(self):
        base = report()
        variants = []
        for change in (lambda d: d.update(schema_version=2), lambda d: d.pop('parts'),
                       lambda d: d['parts'].append(copy.deepcopy(d['parts'][0])),
                       lambda d: d['parts'][0].pop('checks'),
                       lambda d: d['parts'][0]['checks'].update(seat='mismatch')):
            document = copy.deepcopy(base)
            change(document)
            variants.append(document)
        for document in variants:
            with self.assertRaises(ValueError):
                self.read(document)
        with self.assertRaises(ValueError):
            model_status.read_check('{', source='fit.json')

    def test_value_text_keeps_every_shape_readable(self):
        self.assertEqual(model_status.value_text({'a': [1, 2.5], 'b': None, 'c': True}),
                         'a: 1, 2.5, b: none, c: yes')
        self.assertEqual(model_status.value_text(1.0), '1.0')
        self.assertEqual(model_status.value_text(-0.00001), '0.0')
        self.assertEqual(model_status.value_text([]), 'none')


if __name__ == '__main__':
    unittest.main()

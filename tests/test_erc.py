"""verify/erc.py: reading KiCad's ERC report, including when there isn't one.

The report's shape is not guessed -- it was read off a real run of the pinned
``kicad-cli sch erc --format json``, whose violations live under ``sheets[]`` rather
than at the top level.  The distinction the tests care about most is the one the
module exists for: an absent report is *unverified*, and unverified is neither
"passed" nor "failed".
"""

import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.verify import erc


def read(payload):
    """parse_erc_report takes a path, bytes or text, as parity.parse_netlist does."""
    return erc.parse_erc_report(json.dumps(payload))

EMPTY = {'$schema': 'https://schemas.kicad.org/erc.v1.json',
         'coordinate_units': 'mm', 'kicad_version': '10.0.6',
         'source': 'blink.kicad_sch', 'sheets': []}

DIRTY = {
    'coordinate_units': 'mm', 'kicad_version': '10.0.6',
    'source': 'blink.kicad_sch',
    'sheets': [{'path': '/', 'violations': [
        {'type': 'power_pin_not_driven', 'severity': 'error',
         'description': 'Input Power pin not driven by any Output Power pins',
         'items': [{'description': 'Symbol U1 Pin 1 [VI, Power input, Line]',
                    'pos': {'x': 0.9398, 'y': 0.254}, 'uuid': 'aaaa'}]},
        {'type': 'pin_not_connected', 'severity': 'warning',
         'description': 'Pin not connected',
         'items': [{'description': 'Symbol R1 Pin 2', 'pos': {'x': 1.0, 'y': 2.0},
                    'uuid': 'bbbb'},
                   {'description': 'Symbol R2 Pin 2', 'pos': {'x': 3.0, 'y': 4.0},
                    'uuid': 'cccc'}]},
    ]}],
}


class ParseTest(unittest.TestCase):

    def test_a_clean_report_is_ok(self):
        found = read(EMPTY)
        self.assertTrue(found['ok'])
        self.assertEqual(found['count'], 0)
        self.assertEqual(found['kicad_version'], '10.0.6')

    def test_a_violation_is_read_from_under_the_sheet(self):
        found = read(DIRTY)
        self.assertFalse(found['ok'])
        self.assertEqual(found['count'], 3)
        self.assertEqual(found['sheets'], [{'path': '/', 'violations': 2}])
        self.assertEqual(found['violations'][0]['type'], 'power_pin_not_driven')
        self.assertEqual(found['violations'][0]['position'], {'x': 0.9398, 'y': 0.254})

    def test_a_violation_at_several_places_is_several_records(self):
        # One finding drawn at two coordinates is still two places a reader has to go
        # and look, so the positions are not collapsed into a count.
        found = read(DIRTY)
        warnings = [v for v in found['violations'] if v['severity'] == 'warning']
        self.assertEqual(len(warnings), 2)
        self.assertEqual([v['item_ordinal'] for v in warnings], [0, 1])
        self.assertEqual(warnings[1]['position'], {'x': 3.0, 'y': 4.0})

    def test_the_severities_are_counted(self):
        found = read(DIRTY)
        self.assertEqual(found['by_severity']['error'], 1)
        self.assertEqual(found['by_severity']['warning'], 2)

    def test_a_report_with_no_sheets_key_is_clean_rather_than_a_crash(self):
        self.assertTrue(read({'kicad_version': '10.0.6'})['ok'])

    def test_the_summary_names_what_was_found(self):
        self.assertIn('clean', erc.summarize(read(EMPTY)))
        line = erc.summarize(read(DIRTY))
        self.assertIn('3 violation item(s)', line)
        self.assertIn('1 error', line)
        self.assertIn('2 warning', line)

    def test_json_that_is_not_a_report_is_refused_by_name(self):
        with self.assertRaises(erc.ErcError) as caught:
            erc.parse_erc_report('{ "sheets": [')
        self.assertIn('not an ERC report', str(caught.exception))

    def test_a_json_array_is_not_a_report(self):
        with self.assertRaises(erc.ErcError) as caught:
            erc.parse_erc_report('[]')
        self.assertIn('must be a JSON object', str(caught.exception))

    def test_a_path_and_the_same_text_read_the_same(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'r.json'
            path.write_text(json.dumps(DIRTY), encoding='utf-8')
            self.assertEqual(erc.parse_erc_report(path)['count'],
                             erc.parse_erc_report(json.dumps(DIRTY))['count'])


class UnverifiedTest(unittest.TestCase):

    def test_unverified_is_its_own_type_and_not_an_error_subclass_of_erc_error(self):
        # It has to be distinguishable so a caller can map it to exit 6: "we could not
        # check" is not "we checked and it is clean", and it is not a crash either.
        self.assertTrue(issubclass(erc.ErcUnverified, RuntimeError))
        self.assertFalse(issubclass(erc.ErcUnverified, erc.ErcError))
        self.assertTrue(issubclass(erc.ErcError, RuntimeError))

    def test_a_missing_report_file_raises_rather_than_reporting_clean(self):
        with self.assertRaises(OSError):
            erc.parse_erc_report(Path('no/such/report.json'))


if __name__ == '__main__':
    unittest.main()

"""The product ledger: valid, evidenced, and the spec's tables rendered from it."""
import copy
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from kicad_fusion import ledger as L

SPEC = L.REPO / 'docs' / 'product-spec.md'


class CommittedLedger(unittest.TestCase):
    def setUp(self):
        self.ledger = L.load()

    def test_every_done_row_has_evidence_in_this_checkout(self):
        self.assertEqual(L.missing_evidence(self.ledger), [])

    def test_spec_tables_are_rendered_from_the_ledger(self):
        text = SPEC.read_text(encoding='utf-8')
        self.assertEqual(L.render(self.ledger, text), text,
                         'run: PYTHONPATH=src python -m kicad_fusion.ledger')

    def test_every_area_has_a_table_in_the_spec(self):
        marked = L.marked_areas(SPEC.read_text(encoding='utf-8'))
        self.assertEqual(Counter(marked), Counter(a['id'] for a in self.ledger['areas']))

    def test_gate_view_holds_every_feature_exactly_once(self):
        grouped = [row['id'] for rows in L.by_gate(self.ledger).values() for row in rows]
        self.assertEqual(Counter(grouped), Counter(r['id'] for r in self.ledger['features']))

    def test_check_mode_passes_on_the_committed_spec(self):
        self.assertEqual(L.main(['--check', '--spec', str(SPEC)]), 0)


class Rejections(unittest.TestCase):
    def setUp(self):
        self.ledger = L.load()
        self.row = next(r for r in self.ledger['features'] if r['status'] == 'done')

    def assertInvalid(self, ledger, words):
        with self.assertRaises(L.LedgerError) as caught:
            L.validate(ledger)
        self.assertIn(words, str(caught.exception))

    def test_priority_text_must_agree_with_priority(self):
        bad = copy.deepcopy(self.ledger)
        row = next(r for r in bad['features'] if r['priority'] == 'NICE')
        row['priority_text'] = 'MUST'
        self.assertInvalid(bad, 'priority_text does not say NICE')

    def test_status_text_must_agree_with_status(self):
        bad = copy.deepcopy(self.ledger)
        next(r for r in bad['features'] if r['id'] == self.row['id'])['status_text'] = 'Missing'
        self.assertInvalid(bad, "status_text must start with 'Done'")

    def test_done_without_evidence_is_refused(self):
        bad = copy.deepcopy(self.ledger)
        next(r for r in bad['features'] if r['id'] == self.row['id'])['evidence'] = []
        self.assertInvalid(bad, 'a done row names its evidence')

    def test_unknown_gate_duplicate_id_and_unknown_field(self):
        bad = copy.deepcopy(self.ledger)
        bad['features'][0]['gate'] = 'G9'
        bad['features'][1]['id'] = bad['features'][2]['id']
        bad['features'][3]['approved'] = True
        for words in ('unknown gate G9', 'duplicate id', 'unknown fields'):
            self.assertInvalid(bad, words)

    def test_evidence_that_does_not_exist_is_reported(self):
        bad = copy.deepcopy(self.ledger)
        next(r for r in bad['features'] if r['id'] == self.row['id'])['evidence'] = [
            'src/no/such/module.py']
        self.assertEqual(L.missing_evidence(bad), [(self.row['id'], 'src/no/such/module.py')])

    def test_open_or_unknown_markers_are_refused(self):
        with self.assertRaises(L.LedgerError):
            L.render(self.ledger, '<!-- ledger:table 5.1 -->\n| stale |')
        with self.assertRaises(L.LedgerError):
            L.render(self.ledger, '<!-- ledger:table 9.9 -->\n<!-- /ledger:table -->')

    def test_check_mode_reports_a_stale_spec_as_exit_5(self):
        text = SPEC.read_text(encoding='utf-8').replace(
            '| ' + self.row['statement'] + ' |', '| edited by hand |', 1)
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / 'spec.md'
            spec.write_text(text, encoding='utf-8')
            self.assertEqual(L.main(['--check', '--spec', str(spec)]), 5)
            self.assertEqual(spec.read_text(encoding='utf-8'), text, '--check writes nothing')

    def test_committed_file_is_plain_json(self):
        json.loads(L.LEDGER.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

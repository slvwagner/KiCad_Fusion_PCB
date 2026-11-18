"""The product ledger on the review's gates (docs/plan.md, Phase 9, step 3).

Opt-in through ``page.ledger``: a MUST feature this checkout has not built is a
``not_verified`` check row of the gate that carries it, the ledger travels with
the preparation, and a ledger gate no policy gate maps is listed, never dropped.
No KiCad, no browser, temporary roots only.
"""
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import ledger as ledger_mod
from kicad_fusion.review import build as build_mod
from kicad_fusion.review import prepare, state

ALL_GATES = [{'id': g, 'title': g} for g in ledger_mod.GATES if g != 'platform']


def policy(page_ledger, gates=None):
    return {'schema_version': 1, 'gates': gates or ALL_GATES, 'checks': [],
            'page': {'ledger': page_ledger}, 'pointer': 'releases/current-review.json'}


def unbuilt_musts(gate):
    return {r['id'] for r in ledger_mod.by_gate(ledger_mod.load())[gate]
            if r['priority'] == 'MUST' and r['status'] != 'done'}


class LedgerView(unittest.TestCase):
    def test_policies_that_do_not_opt_in_are_unchanged(self):
        self.assertIsNone(prepare.ledger_view({'gates': ALL_GATES, 'page': {}}))
        self.assertIsNone(prepare.ledger_view({'gates': ALL_GATES}))

    def test_identity_mapping_turns_every_unbuilt_must_into_not_verified(self):
        checks, per_gate, unmapped = prepare.ledger_view(policy(True))
        for gate in ('G0', 'G1', 'G2'):
            rows = {c['id'][len('ledger:'):] for c in checks if c['gate'] == gate}
            self.assertEqual(rows, unbuilt_musts(gate))
        self.assertTrue(all(c['status'] == 'not_verified' and c['source'] == 'product_ledger'
                            for c in checks))
        self.assertEqual(per_gate['G2']['ledger_gates'], ['G2'])
        # Done and NICE rows are listed on the gate but never become check rows.
        listed = {f['id'] for f in per_gate['G2']['features']}
        self.assertTrue(unbuilt_musts('G2') < listed)
        self.assertEqual([g['id'] for g in unmapped], ['platform'])

    def test_explicit_mapping_lists_the_unmapped_gates(self):
        gates = [{'id': 'R0', 'title': 'Source and identity'},
                 {'id': 'R1', 'title': 'Routing state'}]
        checks, per_gate, unmapped = prepare.ledger_view(
            policy({'gates': {'R0': 'G0', 'R1': ['G2']}}, gates))
        self.assertEqual({c['gate'] for c in checks}, {'R0', 'R1'})
        self.assertEqual(per_gate['R1']['ledger_gates'], ['G2'])
        missing = {g['id'] for g in unmapped}
        self.assertEqual(missing, {'G1', 'G3', 'G4', 'G5', 'G6', 'platform'})
        listed = sum(len(g['features']) for g in unmapped) + sum(
            len(v['features']) for v in per_gate.values())
        self.assertEqual(listed, len(ledger_mod.load()['features']), 'nothing dropped')

    def test_bad_mappings_are_refused(self):
        gates = [{'id': 'R0', 'title': 'x'}, {'id': 'R1', 'title': 'y'}]
        for spec in ({'gates': {'R9': 'G0'}}, {'gates': {'R0': 'G9'}},
                     {'gates': {'R0': 'G0', 'R1': 'G0'}}, {'map': {}}, 'yes'):
            with self.assertRaises(ValueError, msg=repr(spec)):
                prepare.ledger_view(policy(spec, gates))

    def test_a_gate_with_an_unbuilt_requirement_cannot_fold_to_passed(self):
        checks, _, _ = prepare.ledger_view(policy(True))
        passed = [{'id': 'own', 'gate': 'G2', 'title': 't', 'status': 'passed'}]
        g2 = [c for c in checks if c['gate'] == 'G2']
        self.assertTrue(g2, 'the ledger has unbuilt G2 requirements')
        workflow = state.describe({'id': 'x', 'inputs': {}}, passed + g2, ALL_GATES)
        self.assertNotEqual(next(g for g in workflow['gates'] if g['id'] == 'G2')['status'],
                            'passed')


class PreparationCarriesTheLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, data):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(json.dumps(data).encode())
        return build_mod.record(self.root, path)

    def test_build_binds_the_ledger_and_annotates_the_gates(self):
        board = self.write('in/board.json', {'board': True})
        sch = self.write('in/schematic.json', {'sch': True})
        pol = policy(True, [{'id': 'G0', 'title': 'Source'}, {'id': 'G2', 'title': 'CAD'}])
        pol.update(downloads=['board'], checks=[
            {'id': 'identity', 'gate': 'G0', 'mode': 'fresh_identity', 'description': 'hashes'}])
        pol['page'].update(layout='combined', aliases=['board-review.html'])
        self.write('review-source.json', {
            'schema_version': 1, 'review_id': 'trial-ledger', 'kind': 'trial',
            'title': 'Synthetic', 'scope': 'Test', 'missing_inputs': [],
            'inputs': {'board': board, 'schematic': sch},
            'evidence_binding': {'board_sha256': board['sha256'],
                                 'schematic_sha256': sch['sha256']},
            'policy': self.write('in/policy.json', pol)})
        result = build_mod.build(self.root, 'review-source.json')
        prep = self.root / result['preparation']
        self.assertEqual((prep / prepare.LEDGER_FILE).read_bytes(), ledger_mod.LEDGER.read_bytes())
        manifest = json.loads((prep / 'manifest.json').read_bytes())
        self.assertIn(prepare.LEDGER_FILE, manifest['files'])
        workflow = json.loads((prep / 'release-workflow.json').read_bytes())
        self.assertEqual(workflow['ledger']['sha256'], ledger_mod.sha256())
        g2 = next(g for g in workflow['gates'] if g['id'] == 'G2')
        self.assertEqual(g2['ledger_gates'], ['G2'])
        self.assertNotEqual(g2['status'], 'passed')
        statuses = json.loads((prep / 'gate-status.json').read_bytes())
        self.assertEqual({s['id'][len('ledger:'):] for s in statuses if s['gate'] == 'G2'},
                         unbuilt_musts('G2'))
        page = (prep / 'review.html').read_text(encoding='utf-8')
        self.assertIn('#gate/', page)
        self.assertIn('gate-page', page)


if __name__ == '__main__':
    unittest.main()

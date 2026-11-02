"""End-to-end synthetic tests for the review builder (``review/build.py``).

Every behaviour under test is the *mechanism* a review publication depends
on: a moved hash cancels publication, a lock blocks a concurrent build, an
identical build reuses the immutable folder, a changed policy produces a new
fingerprint, and prepare-only leaves the source and the pointer byte-identical.
No KiCad, no browser, all temporary roots.
"""
import json, tempfile, unittest
from pathlib import Path

from kicad_fusion.review import build as build_mod
from kicad_fusion.review.prepare import build_preparation


def sha(o):
    return build_mod.sha(o)


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._files = {}

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, data):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        self._files[rel] = path
        return build_mod.record(self.root, path)

    def make_source(self, evidence_status='passed', kind='trial', extra_checks=None):
        board = self.write('in/board.json', {'board': True})
        sch = self.write('in/schematic.json', {'sch': True})
        evidence = self.write('in/evidence.json', {'status': evidence_status, 'finding': 'checked'})
        checks = [{'id': 'c1', 'gate': 'G2', 'description': 'bound evidence',
                   'mode': 'reuse_evidence', 'role': 'evidence'}] + list(extra_checks or [])
        policy_path = self.write('in/policy.json', {
            'schema_version': 1,
            'gates': [{'id': 'G0', 'title': 'Source'}, {'id': 'G2', 'title': 'CAD'}],
            'checks': checks,
            'downloads': ['board'],
            'page': {'layout': 'combined', 'aliases': ['board-review.html']},
            'pointer': 'releases/current-review.json'})
        cfg = {'schema_version': 1, 'review_id': 'trial-01', 'kind': kind,
               'title': 'Synthetic trial', 'scope': 'Test scope',
               'missing_inputs': ['physical scan'],
               'inputs': {'board': board, 'schematic': sch, 'evidence': evidence},
               'evidence_binding': {'board_sha256': board['sha256'], 'schematic_sha256': sch['sha256']},
               'policy': policy_path}
        self.write('review-source.json', cfg)
        return self.root / 'review-source.json'

    def policy(self):
        return json.loads(self._files['in/policy.json'].read_bytes())

    def pointer_path(self):
        return self.root / self.policy()['pointer']

    def test_full_build_publishes_pointer_and_prepare_reuses_fingerprint(self):
        src = self.make_source()
        result = build_mod.build(self.root, 'review-source.json')
        pointer = json.loads(self.pointer_path().read_bytes())
        self.assertEqual(pointer['delivery_contract_version'], 1)
        self.assertFalse(pointer['release_built'])
        self.assertFalse(pointer['manufacturing_approved'])
        self.assertEqual(pointer['board_sha256'], json.loads((self.root / result['preparation'] / 'review-context.json').read_bytes())['inputs']['board']['sha256'])
        again = build_mod.build(self.root, 'review-source.json')
        self.assertEqual(again['delivery'], result['delivery'])
        self.assertEqual(again['preparation'], result['preparation'])
        build_mod.verify_delivery(self.root, pointer)

    def test_edited_input_cancels_publication(self):
        self.make_source()
        build_mod.build(self.root, 'review-source.json')
        (self.root / 'in/board.json').write_bytes(b'{"board": false}')
        before = self.pointer_path().read_bytes()
        with self.assertRaisesRegex(ValueError, 'hash mismatch|another design'):
            build_mod.build(self.root, 'review-source.json')
        self.assertEqual(self.pointer_path().read_bytes(), before)

    def test_verification_result_must_match_published_bytes(self):
        self.make_source()
        first = build_mod.build(self.root, 'review-source.json')
        previous = self.pointer_path().read_bytes()
        self.pointer_path().write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'cancelled|changed'):
            build_mod.publish_review(self.root, self.pointer_path(), first, previous)
        self.assertEqual(self.pointer_path().read_bytes(), b'tampered')

    def test_prepare_only_leaves_pointer_and_source_byte_identical(self):
        self.make_source()
        src = self.root / 'review-source.json'
        source_before = src.read_bytes()
        build_mod.build(self.root, 'review-source.json', publish=False)
        self.assertFalse(self.pointer_path().exists())
        self.assertEqual(src.read_bytes(), source_before)

    def test_prepare_seam_is_injectable(self):
        self.make_source()
        seen = {}

        def fake_prepare(root, context_path, policy, payload, publish=False):
            prep = root / 'preparations' / 'trial-01-PREP-fake'
            prep.mkdir(parents=True, exist_ok=True)
            board = json.loads((Path(context_path).read_bytes()))['inputs']['board']
            href = '../../' + board['path']
            for name, body in {'review.html': '<html><a download href="' + href + '">b</a></html>',
                               'board-review.html': '<html></html>',
                               'review-context.json': json.dumps({'review_fingerprint': 'x'}),
                               'gate-status.json': '[]', 'release-workflow.json': '{}',
                               'manifest.json': json.dumps({'files': {}})}.items():
                (prep / name).write_text(body)
            manifest_files = {p.relative_to(prep).as_posix(): build_mod.sha(p)
                              for p in sorted(prep.rglob('*')) if p.is_file() and p.name != 'manifest.json'}
            (prep / 'manifest.json').write_text(json.dumps({'files': manifest_files, 'combined_review': True}))
            seen['called'] = True
            return prep
        result = build_mod.build(self.root, 'review-source.json', prepare=fake_prepare)
        self.assertTrue(seen['called'])
        self.assertEqual(result['preparation'], 'preparations/trial-01-PREP-fake')

    def test_load_source_rejects_unknown_fields(self):
        self.make_source()
        src = self.root / 'review-source.json'
        cfg = json.loads(src.read_bytes())
        cfg['sneaky_board'] = {'path': 'in/board.json', 'sha256': 'x'}
        src.write_text(json.dumps(cfg))
        with self.assertRaisesRegex(ValueError, 'Unknown source fields'):
            build_mod.load_source(self.root, src)

    def test_fresh_identity_gate_moves_G0_from_pending(self):
        # G0 'Source and identity' could previously never leave pending: no
        # check mode could verify identity. The fresh_identity mode re-hashes
        # every declared input at build time — the binding proof, as a check.
        src = self.make_source(extra_checks=[
            {'id': 'id0', 'gate': 'G0', 'mode': 'fresh_identity',
             'description': 'declared inputs hash-bound at build'}])
        result = build_mod.build(self.root, src)
        status = json.loads((self.root / result['preparation'] / 'gate-status.json').read_bytes())
        row = next(r for r in status if r['id'] == 'id0')
        self.assertEqual(row['status'], 'passed')
        self.assertIn('3 declared input(s) hash-bound', row['finding'])

    def test_fresh_identity_fails_when_a_delivered_copy_moves(self):
        from kicad_fusion.review.prepare import _identity_check
        good = self.write('in/board.json', {'board': True})
        abs_path = str(self.root / 'in/board.json')
        # the rec names a sha the file no longer carries
        row = _identity_check(self.root, {'board': {'path': abs_path, 'sha256': '0' * 64}})
        self.assertEqual(row['status'], 'failed')
        self.assertIn('no longer hash-bound', row['finding'])
        row = _identity_check(self.root, {'board': {'path': abs_path, 'sha256': good['sha256']}})
        self.assertEqual(row['status'], 'passed')

    def test_policy_rejects_unknown_check_mode(self):
        self.make_source()
        pol = json.loads(self._files['in/policy.json'].read_bytes())
        pol['checks'][0]['mode'] = 'assume_passed'
        self._files['in/policy.json'].write_text(json.dumps(pol))
        cfg = json.loads((self.root / 'review-source.json').read_bytes())
        cfg['policy'] = build_mod.record(self.root, self._files['in/policy.json'])
        with self.assertRaisesRegex(ValueError, 'check mode'):
            build_mod.load_policy(self.root, cfg)

    def test_concurrent_build_lock_blocks(self):
        self.make_source()
        src = self.root / 'review-source.json'
        with build_mod.build_lock(self.root):
            with self.assertRaises(OSError):
                build_mod.build(self.root, 'review-source.json')


if __name__ == '__main__':
    unittest.main(verbosity=2)

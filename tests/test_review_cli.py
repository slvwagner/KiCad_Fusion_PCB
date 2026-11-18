"""Exit-code matrix tests for ``kfr review``.

The codes are the interface: 0 published/verified, 5 open findings,
6 unverifiable-but-declared, 2 broken evidence.  A moved hash is always 2 --
never a quieter failure.
"""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT_SRC = Path(__file__).resolve().parent.parent / 'src'
sys.path.insert(0, str(ROOT_SRC))

from kicad_fusion import cli
from tests.test_review_build import BuildTests


def kfr(*args):
    return cli.main(list(args))


class CliTests(BuildTests):
    def test_verify_reconstructs_frozen_ledger_metadata(self):
        from unittest.mock import patch
        self.make_source()
        policy = self.policy()
        policy['page']['ledger'] = True
        rec = self.write('in/policy.json', policy)
        source = json.loads((self.root / 'review-source.json').read_bytes())
        source['policy'] = rec
        self.write('review-source.json', source)
        self.assertEqual(kfr('review', 'refresh', '--root', str(self.root)), 0)
        # Verification uses the delivered ledger, even if the live tool's path
        # changes later. It still reports pending requirements through status.
        with patch('kicad_fusion.ledger.LEDGER', self.root / 'missing-live-ledger.json'):
            self.assertEqual(kfr('review', 'verify', '--root', str(self.root)), 0)
            self.assertEqual(kfr('review', 'status', '--root', str(self.root)), 6)

    def test_refresh_status_verify_cycle(self):
        self.make_source()
        self.assertEqual(kfr('review', 'refresh', '--root', str(self.root)), 0)
        pointer = self.root / 'releases/current-review.json'
        self.assertTrue(pointer.exists())
        self.assertEqual(kfr('review', 'refresh', '--root', str(self.root),
                             '--prepare-only'), 0)
        self.assertEqual(kfr('review', 'status', '--root', str(self.root)), 0)
        self.assertEqual(kfr('review', 'verify', '--root', str(self.root)), 0)

    def test_status_reports_findings_honestly(self):
        self.make_source(evidence_status='failed')
        self.assertEqual(kfr('review', 'refresh', '--root', str(self.root)), 0)
        self.assertEqual(kfr('review', 'status', '--root', str(self.root)), 5)

    def test_status_reports_pending_as_not_verified_class(self):
        self.make_source(extra_checks=[{'id': 'manual-one', 'gate': 'G2',
                                        'description': 'declared manual', 'mode': 'manual'}])
        self.assertEqual(kfr('review', 'refresh', '--root', str(self.root)), 0)
        self.assertEqual(kfr('review', 'status', '--root', str(self.root)), 6)

    def test_moved_hash_is_tooling_failure(self):
        self.make_source()
        kfr('review', 'refresh', '--root', str(self.root))
        prep = json.loads((self.root / 'releases/current-review.json').read_bytes())['preparation']
        page = self.root / prep / 'review.html'
        page.write_bytes(page.read_bytes() + b' ')
        code = kfr('review', 'verify', '--root', str(self.root))
        self.assertEqual(code, 2)

    def test_missing_pointer_is_tooling_failure(self):
        self.make_source()
        self.assertEqual(kfr('review', 'status', '--root', str(self.root)), 2)


if __name__ == '__main__':
    unittest.main(verbosity=2)

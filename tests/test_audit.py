"""Tests for the evidence-quality detectors in ``audit``.

Every detector answers to the same contract, and both halves of it are
asserted: it **fires on the hostile fixture** -- the shape that hid a real
false claim in the sibling-audit it was built from -- and it **stays silent
on the clean one**, because a detector that cries wolf teaches people to
stop listening.  The registry rows for these detectors are checked in
``tests/test_fab.py``'s ``RegistryTest``.
"""

import hashlib
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import audit
from kicad_fusion.fab import gate

REPO = Path(__file__).resolve().parents[1]
REGISTRY = REPO / 'checks' / 'registry.yaml'


class RegistrySectionTest(unittest.TestCase):
    """The evidence section exists, and every row names a runnable check."""

    def test_every_evidence_row_names_a_runnable_detector(self):
        entries = gate.load_evidence_registry(REGISTRY)
        self.assertGreaterEqual(len(entries), 4)
        self.assertEqual(gate.validate_evidence_registry(entries), [])

    def test_a_row_with_an_unknown_detector_is_a_problem(self):
        problems = gate.validate_evidence_registry([
            {'id': 'x', 'description': 'd', 'detector': 'nope', 'match': 'm'}])
        self.assertEqual(len(problems), 1)
        self.assertIn('unknown detector', problems[0]['problem'])

    def test_a_row_with_a_clause_is_not_required(self):
        # Evidence rows fail a review, not a board run: no clause field.
        problems = gate.validate_evidence_registry([
            {'id': 'x', 'description': 'd', 'detector': 'copied_assertion',
             'match': 'm'}])
        self.assertEqual(problems, [])


class DetectorFixture:

    def __init__(self, root):
        self.root = root

    def write(self, name, text):
        path = self.root / name
        path.write_text(text, encoding='utf-8')
        return path


class CopiedAssertionTest(unittest.TestCase):

    HOSTILE = '''"""Re-verify the bundle."""  # it does not
import json
build = json.loads(open('build.json').read())
report = {
    'bundle_sha256': build['bundle_sha256'],   # copied, never computed
    'test_result': '47 passed',                # no tests were run
}
print(report)
'''

    CLEAN = '''import hashlib, json
from pathlib import Path
build = json.loads(Path('build.json').read_text(encoding='utf-8'))
actual = hashlib.sha256(Path(build['bundle']).read_bytes()).hexdigest()
assert actual == build['bundle_sha256'], 'bundle moved after the build'
print({'bundle_sha256': actual})
'''

    def test_fires_on_a_copied_digest(self):
        with tempfile.TemporaryDirectory() as folder:
            path = DetectorFixture(Path(folder)).write('verify_b.py', self.HOSTILE)
            flags = audit.copied_assertion(path)
            self.assertTrue(flags)
            # the "passed" literal is flagged too -- a test that never ran
            self.assertTrue(any('47 passed' in flag['text'] for flag in flags))

    def test_silent_when_the_bytes_are_rehashed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = DetectorFixture(Path(folder)).write('verify_b.py', self.CLEAN)
            self.assertEqual(audit.copied_assertion(path), [])


class UnassertedSurgeryTest(unittest.TestCase):

    HOSTILE = '''def generate(code):
    code = code.replace('rotate_u61', 'rotate_u61_and_current')
    code = code.replace('net_a', 'net_b')
    code = code.replace('old_main', 'new_main')
    return code
'''

    GUARDED = '''def generate(code):
    assert code.count('rotate_u61') == 1
    code = code.replace('rotate_u61', 'rotate_u61_and_current')
    code = code.replace('net_a', 'net_b')
    code = code.replace('0.125', '0.127')
    return code
'''

    def test_fires_on_an_unguarded_chain(self):
        with tempfile.TemporaryDirectory() as folder:
            path = DetectorFixture(Path(folder)).write('gen.py', self.HOSTILE)
            flags = audit.unasserted_string_surgery(path)
            self.assertEqual(len(flags), 1)
            self.assertIn('generate', flags[0]['text'])

    def test_silent_when_the_replacement_is_asserted(self):
        with tempfile.TemporaryDirectory() as folder:
            path = DetectorFixture(Path(folder)).write('gen.py', self.GUARDED)
            self.assertEqual(audit.unasserted_string_surgery(path), [])


class SortWithoutThresholdTest(unittest.TestCase):

    HOSTILE = '''def choose(matches):
    matches.sort(key=lambda h: -(h['stockCount'] or 0))
    chosen = matches[0]
    return chosen
'''

    GUARDED = '''def choose(matches):
    matches.sort(key=lambda h: -(h['stockCount'] or 0))
    chosen = matches[0]
    if (chosen['stockCount'] or 0) <= 0:
        raise ValueError('best-ranked candidate has no stock')
    return chosen
'''

    def test_fires_on_best_of_with_no_floor(self):
        with tempfile.TemporaryDirectory() as folder:
            path = DetectorFixture(Path(folder)).write('sel.py', self.HOSTILE)
            flags = audit.sort_without_threshold(path)
            self.assertEqual(len(flags), 1)

    def test_silent_when_a_floor_guards_the_pick(self):
        with tempfile.TemporaryDirectory() as folder:
            path = DetectorFixture(Path(folder)).write('sel.py', self.GUARDED)
            self.assertEqual(audit.sort_without_threshold(path), [])


class ReportArtifactDriftTest(unittest.TestCase):

    def test_fires_on_a_mismatched_binding(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = DetectorFixture(Path(folder))
            board = fixture.write('final.kicad_pcb', '(kicad_pcb)\n')
            report = fixture.write(
                'REPORT.md',
                f'Board: final.kicad_pcb (sha256 {"0" * 64})\n')
            flags = audit.report_artifact_drift(report)
            self.assertTrue(any('does not match' in flag['reason']
                                for flag in flags), flags)
            _ = board

    def test_fires_on_a_file_newer_than_the_report(self):
        import os
        with tempfile.TemporaryDirectory() as folder:
            fixture = DetectorFixture(Path(folder))
            report = fixture.write('REPORT.md', 'Board: final.kicad_pcb\n')
            board = fixture.write('final.kicad_pcb', '(kicad_pcb)\n')
            # report written yesterday; the board moved after it
            old = board.stat().st_mtime - 86400
            os.utime(report, (old, old))
            flags = audit.report_artifact_drift(report)
            self.assertTrue(any('newer than the report' in flag['reason']
                                for flag in flags), flags)

    def test_silent_on_a_verifying_binding(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = DetectorFixture(Path(folder))
            board = fixture.write('final.kicad_pcb', '(kicad_pcb)\n')
            digest = hashlib.sha256(board.read_bytes()).hexdigest()
            report = fixture.write(
                'REPORT.md',
                f'Board: final.kicad_pcb (sha256 `{digest[:16]}`)\n')
            # prefix provenance binding verifies; the board is not newer
            import os
            past = report.stat().st_mtime - 60
            os.utime(board, (past, past))
            self.assertEqual(audit.report_artifact_drift(report), [])

    def test_a_hash_with_no_named_file_is_called_uncheckable(self):
        with tempfile.TemporaryDirectory() as folder:
            report = DetectorFixture(Path(folder)).write(
                'REPORT.md', f'sha256: {"0" * 64} -- trust me\n')
            flags = audit.report_artifact_drift(report)
            self.assertTrue(any('cannot be re-derived' in flag['reason']
                                for flag in flags), flags)


if __name__ == '__main__':
    unittest.main()

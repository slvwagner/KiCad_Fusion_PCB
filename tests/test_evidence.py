"""Tests for atomic writes and hash-binding."""
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import evidence, io


class WriteBytesTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_creates_a_new_file(self):
        target = self.root / 'board.kicad_pcb'
        io.write_bytes(target, b'(kicad_pcb)')
        self.assertEqual(target.read_bytes(), b'(kicad_pcb)')

    def test_replaces_existing_content(self):
        target = self.root / 'a.txt'
        target.write_bytes(b'old')
        io.write_bytes(target, b'new')
        self.assertEqual(target.read_bytes(), b'new')

    def test_identical_content_leaves_the_file_untouched(self):
        target = self.root / 'a.txt'
        target.write_bytes(b'same')
        stamp = target.stat().st_mtime_ns
        io.write_bytes(target, b'same')
        self.assertEqual(target.stat().st_mtime_ns, stamp)

    def test_leaves_no_temporary_files_behind(self):
        target = self.root / 'a.txt'
        io.write_bytes(target, b'x')
        self.assertEqual([p.name for p in self.root.iterdir()], ['a.txt'])

    def test_concurrent_edit_is_refused(self):
        # The guard reads the target, so a change between read and replace must
        # raise rather than be silently clobbered.
        target = self.root / 'a.txt'
        target.write_bytes(b'original')
        original_read_bytes = Path.read_bytes
        state = {'first': True}

        def racing(self):
            data = original_read_bytes(self)
            if state['first'] and self == target:
                state['first'] = False
                original_read_bytes(self)  # no-op, keeps the shape obvious
                target.write_bytes(b'interloper')
                return b'original'
            return data

        Path.read_bytes = racing
        try:
            with self.assertRaises(RuntimeError):
                io.write_bytes(target, b'mine')
        finally:
            Path.read_bytes = original_read_bytes

    def test_write_json_is_sorted_and_stable(self):
        target = self.root / 'm.json'
        io.write_json(target, {'b': 1, 'a': 2})
        self.assertEqual(json.loads(target.read_text()), {'a': 2, 'b': 1})
        first = target.read_bytes()
        io.write_json(target, {'a': 2, 'b': 1})
        self.assertEqual(target.read_bytes(), first)


class EvidenceTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.board = self.root / 'board.kicad_pcb'
        self.board.write_bytes(b'(kicad_pcb (version 20241229))')

    def test_digest_matches_hashlib(self):
        import hashlib
        self.assertEqual(evidence.digest(self.board),
                         hashlib.sha256(self.board.read_bytes()).hexdigest())

    def test_bind_keys_are_relative_posix(self):
        bindings = evidence.bind(self.root, [self.board])
        self.assertEqual(list(bindings), ['board.kicad_pcb'])

    def test_bind_refuses_a_path_outside_the_root(self):
        outside = Path(tempfile.gettempdir()) / 'elsewhere.txt'
        with self.assertRaises(evidence.EvidenceError):
            evidence.bind(self.root, [outside])

    def test_verify_accepts_unchanged_input(self):
        bindings = evidence.bind(self.root, [self.board])
        self.assertEqual(evidence.verify(self.root, bindings), ['board.kicad_pcb'])

    def test_verify_rejects_a_changed_input(self):
        bindings = evidence.bind(self.root, [self.board])
        self.board.write_bytes(b'(kicad_pcb (version 20250114))')
        with self.assertRaises(evidence.EvidenceError) as caught:
            evidence.verify(self.root, bindings)
        self.assertIn('changed', str(caught.exception))

    def test_verify_rejects_a_missing_input(self):
        bindings = evidence.bind(self.root, [self.board])
        self.board.unlink()
        with self.assertRaises(evidence.EvidenceError) as caught:
            evidence.verify(self.root, bindings)
        self.assertIn('missing', str(caught.exception))

    def test_verify_reports_nothing_checked_rather_than_passing_silently(self):
        self.assertEqual(evidence.verify(self.root, {}), [])

    def test_check_unchanged_catches_a_torn_read(self):
        bindings = evidence.bind(self.root, [self.board])
        before = dict(bindings)
        self.board.write_bytes(b'(kicad_pcb (version 20260206))')
        with self.assertRaises(evidence.EvidenceError) as caught:
            evidence.check_unchanged(self.root, bindings, before)
        self.assertIn('while the check was running', str(caught.exception))

    def test_check_unchanged_passes_when_nothing_moved(self):
        bindings = evidence.bind(self.root, [self.board])
        self.assertEqual(evidence.check_unchanged(self.root, bindings, dict(bindings)),
                         ['board.kicad_pcb'])

    def test_load_reads_a_bindings_block(self):
        manifest = self.root / 'manifest.json'
        io.write_json(manifest, {'bindings': {'board.kicad_pcb': evidence.digest(self.board)}})
        self.assertEqual(evidence.load(manifest), {'board.kicad_pcb': evidence.digest(self.board)})

    def test_load_refuses_a_manifest_without_bindings(self):
        manifest = self.root / 'manifest.json'
        io.write_json(manifest, {'something': 'else'})
        with self.assertRaises(evidence.EvidenceError):
            evidence.load(manifest)


if __name__ == '__main__':
    unittest.main()

"""Tests for the Fusion archive reader.

Synthetic archives for the shape rules, plus the real archive when it is present
so the reader is exercised against what Fusion actually produces.
"""
import io
import os
import unittest
import zipfile
from pathlib import Path

from kicad_fusion.ir.fusion import FusionArchive, FusionError

# A real archive exported from Fusion, if it has been left in place.
REAL_ARCHIVE = Path(os.environ.get('KFR_REAL_ARCHIVE', ''))

SCHED = b'<?xml version="1.0"?><eagle version="9.7.0"><drawing><schematic/></drawing></eagle>'
BOARD = b'<?xml version="1.0"?><eagle version="9.7.0"><drawing><board/></drawing></eagle>'


def _inner(name, payload):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        archive.writestr(name, payload)
    return buffer.getvalue()


def _outer(members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, payload in members:
            archive.writestr(name, payload)
    return buffer.getvalue()


def _write(tmp, data, name='design.f3z'):
    path = Path(tmp) / name
    path.write_bytes(data)
    return path


STANDARD = [
    ('11111111-1111-1111-1111-111111111111.f3d', b'3d-model-bytes'),
    ('22222222-2222-2222-2222-222222222222.fprj', b'project-bytes'),
    ('33333333-3333-3333-3333-333333333333.fsch',
     _inner('Schematic Document Asset[Active]/electron.BlobParts/ExtFile.aaaa.sch', SCHED)),
    ('44444444-4444-4444-4444-444444444444.fbrd',
     _inner('PCB Document Asset[Active]/electron.BlobParts/ExtFile.bbbb.brd', BOARD)),
    ('Manifest.json', b'{"root":"22222222-2222-2222-2222-222222222222.fprj"}'),
]


class ArchiveTest(unittest.TestCase):

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.addCleanup(self._tmp.cleanup)

    def _open(self, members=STANDARD, name='design.f3z'):
        return FusionArchive(_write(self.tmp, _outer(members), name))

    def test_reads_the_schematic_and_board(self):
        with self._open() as archive:
            self.assertEqual(archive.schematic_bytes(), SCHED)
            self.assertEqual(archive.board_bytes(), BOARD)

    def test_reads_the_manifest(self):
        with self._open() as archive:
            self.assertEqual(archive.manifest()['root'],
                             '22222222-2222-2222-2222-222222222222.fprj')

    def test_manifest_is_none_when_absent(self):
        with self._open([m for m in STANDARD if m[0] != 'Manifest.json']) as archive:
            self.assertIsNone(archive.manifest())

    def test_describe_lists_members_largest_first(self):
        with self._open() as archive:
            described = archive.describe()
        sizes = [m['bytes'] for m in described['members']]
        self.assertEqual(sizes, sorted(sizes, reverse=True))
        self.assertEqual(described['name'], 'design.f3z')

    def test_two_schematics_are_refused_rather_than_guessed(self):
        # The failure this guards: silently taking the first match and producing a
        # conversion of the wrong document.
        members = STANDARD + [
            ('55555555-5555-5555-5555-555555555555.fsch',
             _inner('Schematic Document Asset[Active]/electron.BlobParts/ExtFile.cccc.sch',
                    SCHED))]
        with self._open(members) as archive:
            with self.assertRaises(FusionError) as caught:
                archive.schematic_bytes()
        self.assertIn('exactly one', str(caught.exception))

    def test_a_missing_schematic_is_refused(self):
        with self._open([m for m in STANDARD if not m[0].endswith('.fsch')]) as archive:
            with self.assertRaises(FusionError):
                archive.schematic_bytes()

    def test_a_flat_archive_with_xml_directly_is_accepted(self):
        # Archives from different Fusion versions have differed in nesting.
        members = [
            ('a.fsch', SCHED),
            ('b.fbrd', BOARD),
        ]
        with self._open(members) as archive:
            self.assertEqual(archive.schematic_bytes(), SCHED)
            self.assertEqual(archive.board_bytes(), BOARD)

    def test_a_nested_container_without_a_document_is_refused(self):
        members = [
            ('a.fsch', _inner('Schematic Document Asset[Active]/other/x.txt', b'hi')),
            ('b.fbrd', _inner('PCB Document Asset[Active]/electron.BlobParts/ExtFile.b.brd', BOARD)),
        ]
        with self._open(members) as archive:
            with self.assertRaises(FusionError):
                archive.schematic_bytes()

    def test_a_non_zip_is_refused_with_a_clear_error(self):
        path = _write(self.tmp, b'not a zip at all')
        with self.assertRaises(FusionError) as caught:
            FusionArchive(path)
        self.assertIn('not a readable zip', str(caught.exception))

    def test_extract_writes_both_documents_under_a_safe_stem(self):
        with self._open(name='my board r3.f3z') as archive:
            written = archive.extract(Path(self.tmp) / 'out')
        self.assertEqual(written['schematic'].name, 'my board r3.sch')
        self.assertEqual(written['board'].read_bytes(), BOARD)
        self.assertEqual(written['schematic'].parent, Path(self.tmp) / 'out')


@unittest.skipUnless(REAL_ARCHIVE.is_file(), 'set KFR_REAL_ARCHIVE to a .f3z to test the real thing')
class RealArchiveTest(unittest.TestCase):

    def test_reads_a_real_fusion_export(self):
        with FusionArchive(REAL_ARCHIVE) as archive:
            schematic = archive.schematic_bytes()
            board = archive.board_bytes()
        self.assertIn(b'<eagle', schematic)
        self.assertIn(b'<schematic', schematic)
        self.assertIn(b'<board', board)


if __name__ == '__main__':
    unittest.main()

"""The writer must change the documents and nothing else.

A `.f3z` carries the physical stackup, the project settings and the 3D document. A
native extended-layer design is valid only while those survive, and a writer that
rebuilds the archive drops them quietly -- the result opens with copper layers missing
rather than failing. So the load-bearing assertion here is not "the board changed" but
"nothing else did", stated as a per-member comparison rather than a total.
"""

import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from kicad_fusion.emit.fusion import FusionWriteError, repack
from kicad_fusion.ir.fusion import FusionArchive

SCH = b'<eagle><drawing><schematic n="1"/></drawing></eagle>'
BRD = b'<eagle><drawing><board n="1"/></drawing></eagle>'
BRD2 = b'<eagle><drawing><board n="2"/></drawing></eagle>'
MANIFEST = json.dumps({'design': 'x', 'stackup': '6 layer'}).encode()
THREE_D = bytes(range(256)) * 4


def _nested(document, inner, extra=b'untouched'):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr(f'electron.BlobParts/ExtFile.{inner}', document)
        z.writestr('electron.BlobParts/Thumbnail.png', extra)
    return buffer.getvalue()


def _archive(path):
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('Manifest.json', MANIFEST)
        z.writestr('DesignDescription.json', b'{"revision":"C14"}')
        z.writestr('Design.fsch', _nested(SCH, 'sch'))
        z.writestr('Design.fbrd', _nested(BRD, 'brd'))
        z.writestr('Design.f3d', THREE_D)
    return path


def _members(path):
    with zipfile.ZipFile(path) as z:
        return {i.filename: z.read(i.filename) for i in z.infolist()}


class RepackTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.src = _archive(self.dir / 'source.f3z')
        self.out = self.dir / 'out.f3z'

    def test_only_the_board_moves(self):
        before = _members(self.src)
        report = repack(self.src, self.out, board=BRD2)
        after = _members(self.out)

        self.assertEqual(set(before), set(after), 'a member was added or dropped')
        for name in before:
            if name == 'Design.fbrd':
                continue
            self.assertEqual(
                hashlib.sha256(before[name]).hexdigest(),
                hashlib.sha256(after[name]).hexdigest(),
                f'{name} changed but was not asked to')
        self.assertEqual(report['members']['Design.fbrd']['action'], 'replaced')
        self.assertEqual(report['members']['Manifest.json']['action'], 'preserved')

        with FusionArchive(self.out) as archive:
            self.assertEqual(archive.board_bytes(), BRD2)
            self.assertEqual(archive.schematic_bytes(), SCH)
            self.assertEqual(archive.manifest(), json.loads(MANIFEST))

    def test_the_nested_containers_other_members_survive(self):
        repack(self.src, self.out, board=BRD2)
        outer = _members(self.out)['Design.fbrd']
        with zipfile.ZipFile(io.BytesIO(outer)) as container:
            self.assertEqual(
                container.read('electron.BlobParts/Thumbnail.png'), b'untouched')
            names = container.namelist()
            self.assertEqual(len(names), 2, 'the container gained or lost a member')

    def test_both_documents_can_move_together(self):
        repack(self.src, self.out, board=BRD2, schematic=b'<eagle/>')
        with FusionArchive(self.out) as archive:
            self.assertEqual(archive.schematic_bytes(), b'<eagle/>')
            self.assertEqual(archive.board_bytes(), BRD2)

    def test_a_repack_with_nothing_to_write_is_a_failure(self):
        with self.assertRaises(FusionWriteError):
            repack(self.src, self.out, )

    def test_the_report_carries_a_hash_for_every_member(self):
        report = repack(self.src, self.out, board=BRD2)
        after = _members(self.out)
        self.assertEqual(set(report['members']), set(after))
        for name, entry in report['members'].items():
            self.assertEqual(
                entry['sha256'], hashlib.sha256(after[name]).hexdigest(),
                f'{name}: the report disagrees with what was written')

    def test_a_direct_xml_member_is_accepted_too(self):
        """The reader tolerates both container shapes, so the writer must."""
        direct = self.dir / 'direct.f3z'
        with zipfile.ZipFile(direct, 'w') as z:
            z.writestr('Manifest.json', MANIFEST)
            z.writestr('Design.fbrd', BRD)
        repack(direct, self.out, board=BRD2)
        with FusionArchive(self.out) as archive:
            self.assertEqual(archive.board_bytes(), BRD2)


if __name__ == '__main__':
    unittest.main()

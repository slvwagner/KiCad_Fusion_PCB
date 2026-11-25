"""Renaming a net in a Fusion document zip changes only that name, and never merges nets."""
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from kicad_fusion.emit.fusion_net_rename import rename

SCH = b'<eagle><drawing><schematic><sheets><sheet><nets><net name="A_"><segment/></net><net name="B"/></nets></sheet></sheets></schematic></drawing></eagle>'


class FusionNetRenameTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.src = Path(self.tmp.name) / 'in.fsch'
        with zipfile.ZipFile(self.src, 'w') as z:
            z.writestr('Doc/Manifest.dat', b'keep')
            z.writestr('Doc/blob/x.sch', SCH)

    def test_rename_and_keep_other_members(self):
        out = Path(self.tmp.name) / 'out.fsch'
        report = rename(self.src, out, {'A_': 'A'})
        self.assertEqual(report['renamed'], [{'old': 'A_', 'new': 'A'}])
        with zipfile.ZipFile(out) as z:
            self.assertEqual(z.read('Doc/Manifest.dat'), b'keep')
            names = [n.get('name') for n in ET.fromstring(z.read('Doc/blob/x.sch')).iter('net')]
        self.assertEqual(names, ['A', 'B'])

    def test_missing_or_merging_names_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'not in the document'):
            rename(self.src, Path(self.tmp.name) / 'o1.fsch', {'Z': 'Y'})
        with self.assertRaisesRegex(ValueError, 'merge'):
            rename(self.src, Path(self.tmp.name) / 'o2.fsch', {'A_': 'B'})


if __name__ == '__main__':
    unittest.main()

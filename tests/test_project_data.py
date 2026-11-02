"""Data-only boundary: recoverable retirement and changed-byte refusal."""
from pathlib import Path
import tempfile
import unittest
from kicad_fusion import project_data


class ProjectDataTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.project=self.root/'project';self.project.mkdir()
        (self.project/'old.py').write_bytes(b'print("historical")\n')
        (self.project/'board.kicad_pcb').write_bytes(b'CAD')
        (self.project/'review.html').write_bytes(b'<script>generated review</script>')

    def test_archive_retire_leaves_only_data_and_preserves_script_bytes(self):
        archive=self.root/'recovery.zip';record=project_data.archive(self.project,archive)
        self.assertEqual(len(record['files']),1)
        result=project_data.retire(self.project,archive,record['sha256'])
        self.assertEqual(result['retired'],1);self.assertFalse(project_data.inventory(self.project))
        self.assertEqual((self.project/'board.kicad_pcb').read_bytes(),b'CAD')
        self.assertTrue((self.project/'review.html').exists())
        self.assertEqual(project_data.verify_archive(archive,record['sha256']),record['files'])

    def test_changed_script_refuses_every_retirement(self):
        record=project_data.archive(self.project,self.root/'recovery.zip')
        (self.project/'old.py').write_bytes(b'new work')
        with self.assertRaisesRegex(ValueError,'nothing retired'):
            project_data.retire(self.project,self.root/'recovery.zip',record['sha256'])
        self.assertEqual((self.project/'old.py').read_bytes(),b'new work')

    def test_archive_must_be_outside_project(self):
        with self.assertRaises(ValueError):project_data.archive(self.project,self.project/'archive.zip')

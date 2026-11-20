"""Native-import handoffs preserve every project byte and refuse stale reviews."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from kicad_fusion.review.fusion_import import build, publish
from kicad_fusion.review.build import record


class FusionImportHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.files = {
            'design.kicad_pro': json.dumps({'board': {'design_settings': {
                'drc_exclusions': [['clearance|1|2|a|b', 'reviewed']]}}}).encode(),
            'design.kicad_pcb': b'(kicad_pcb)',
            'design.kicad_sch': b'(kicad_sch)',
            'child.kicad_sch': b'(kicad_sch (title "second sheet"))',
            'models/device.step': b'ISO-10303-21;',
            'library.pretty/device.kicad_mod': b'(footprint "device")',
        }
        pins = {n: hashlib.sha256(b).hexdigest() for n, b in self.files.items()}
        manifest = dict(project='design.kicad_pro', board='design.kicad_pcb',
                        schematic='design.kicad_sch', files=pins,
                        board_sha256=pins['design.kicad_pcb'],
                        schematic_sha256=pins['design.kicad_sch'])
        self.archive = self.root / 'package.zip'
        with zipfile.ZipFile(self.archive, 'w') as z:
            z.writestr('project/project-manifest.json', json.dumps(manifest))
            for name, data in self.files.items():
                z.writestr('project/' + name, data)
        doc = dict(archive=record(self.root, self.archive),
                   board_sha256=manifest['board_sha256'],
                   schematic_sha256=manifest['schematic_sha256'],
                   identity={'live_update_paths': True})
        link = self.root / 'link.json'
        link.write_text(json.dumps(doc))
        for name in ('design.kicad_pcb', 'design.kicad_sch'):
            (self.root / name).write_bytes(self.files[name])
        cfg = dict(inputs={
            'kicad_review': record(self.root, link),
            'kicad_package': record(self.root, self.archive),
            'board': record(self.root, self.root / 'design.kicad_pcb'),
            'schematic': record(self.root, self.root / 'design.kicad_sch')})
        self.source = self.root / 'review-source.json'
        self.source.write_text(json.dumps(cfg))

    def test_preserves_complete_package_and_exclusions(self):
        before = self.source.read_bytes()
        report = build(self.root, 'handoff')
        self.assertEqual(self.archive.read_bytes(), (self.root / 'handoff/Fusion-import-project.zip').read_bytes())
        for name, data in self.files.items():
            self.assertEqual(data, (self.root / 'handoff/files/project' / name).read_bytes())
        self.assertEqual(report['saved_kicad_exclusions'], 1)
        self.assertEqual(report['fusion_import'], 'not_verified')
        self.assertFalse(report['native_f3z_generated'])
        self.assertEqual(self.source.read_bytes(), before)

    def test_refuses_changed_archive_without_output(self):
        self.archive.write_bytes(self.archive.read_bytes() + b'changed')
        with self.assertRaises(ValueError):
            build(self.root, 'handoff')
        self.assertFalse((self.root / 'handoff').exists())

    def test_publication_refuses_advanced_review(self):
        build(self.root, 'handoff')
        self.source.write_text(self.source.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'Review advanced'):
            publish(self.root, 'handoff')

    def test_publication_refuses_changed_instructions(self):
        build(self.root, 'handoff')
        (self.root / 'handoff/Fusion-import-instructions.md').write_text('unverified replacement')
        with self.assertRaisesRegex(ValueError, 'instructions changed'):
            publish(self.root, 'handoff')


if __name__ == '__main__':
    unittest.main()

"""The wheel must carry runtime resources, independent of the source checkout."""
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ReleaseResources(unittest.TestCase):
    def test_packaged_policy_snapshots_match_their_sources(self):
        for source, resource in [('toolchain.json', 'toolchain.json'), ('checks/registry.yaml', 'registry.yaml')]:
            with self.subTest(source=source):
                self.assertEqual((ROOT/source).read_bytes(), (ROOT/'src/kicad_fusion/resources'/resource).read_bytes())

    def test_default_converter_is_packaged_and_generic(self):
        from kicad_fusion.emit import legacy_sch
        from unittest.mock import patch
        with patch.dict('os.environ', {'KFR_LEGACY_DIR': ''}):
            legacy_sch._converter.cache_clear()
            converter = legacy_sch._converter()
            self.assertEqual(converter.__name__, 'kicad_fusion.emit._legacy_core')
            self.assertIsNone(converter.KICAD10)
            self.assertTrue(Path(converter.__file__).is_relative_to(ROOT/'src'))
            legacy_sch._converter.cache_clear()


@unittest.skipUnless(os.environ.get('KFR_RELEASE_WHEEL'), 'set KFR_RELEASE_WHEEL to audit the built artifact')
class InstalledArtifact(unittest.TestCase):
    def test_wheel_contains_exact_resources_and_runs_without_checkout(self):
        wheel=Path(os.environ['KFR_RELEASE_WHEEL']).resolve()
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(wheel) as archive:
            package=ROOT/'src/kicad_fusion'
            for folder in ('review/assets','resources'):
                for path in (package/folder).rglob('*'):
                    if path.is_file():
                        self.assertEqual(archive.read(path.relative_to(ROOT/'src').as_posix()),path.read_bytes())
            archive.extractall(tmp)
            from tests.test_schematic_presentation import SOURCE
            (Path(tmp)/'input.sch').write_text(SOURCE,encoding='utf-8')
            env=dict(os.environ,PYTHONPATH=tmp)
            for key in ('KFR_LEGACY_DIR','KFR_TOOLCHAIN_RECORD'):env.pop(key,None)
            code="from kicad_fusion.review import page; from kicad_fusion.emit import legacy_sch; from kicad_fusion import toolchain; assert page._load('viewer3d/board3d_style.css'); assert legacy_sch._converter().__name__=='kicad_fusion.emit._legacy_core'; assert toolchain._record(); legacy_sch.convert_schematic('input.sch', 'output', 'PortableExample'); from pathlib import Path; assert Path('output/PortableExample.kicad_sch').is_file(); assert Path(page.__file__).parents[1].joinpath('resources/registry.yaml').is_file(); print('installed conversion and resources verified')"
            result=subprocess.run([sys.executable,'-c',code],cwd=tmp,env=env,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)

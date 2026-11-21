"""OCP is imported from the recorded wheel tree, and only when its bytes match.

Synthetic throughout: a tiny stand-in wheel (a pure-python ``OCP`` package
with a real RECORD) is built in a temp folder, so the resolution law is
tested without the real bindings and without a network.
"""

import base64
import hashlib
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from kicad_fusion import ocp, toolchain

UNPACK = 'fake-ocp-1.0'
DIST = 'fake_ocp-1.0.dist-info'
FILES = {
    'OCP/__init__.py': b'__version__ = "fake"\n',
    'fake_ocp.libs/engine.dll': b'not really a dll',
    DIST + '/METADATA': b'Name: fake-ocp\n',
}


def record_text(files):
    rows = ['%s,sha256=%s,%d' % (
        name, base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode(),
        len(data)) for name, data in files.items()]
    return ('\n'.join(rows + [DIST + '/RECORD,,']) + '\n').encode()


def write_wheel(path, files=FILES):
    with zipfile.ZipFile(path, 'w') as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        archive.writestr(DIST + '/RECORD', record_text(files))


class BindingsCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / 'home'
        self.wheel = self.tmp / 'fake_ocp-1.0-py3-none-any.whl'
        write_wheel(self.wheel)
        python, platform = ocp.interpreter_tags()
        self.asset = {
            'version': 'stand-in', 'url': self.wheel.as_uri(),
            'sha256': toolchain.sha(self.wheel), 'unpack': UNPACK,
            'install': UNPACK + '/' + DIST + '/RECORD',
            'install_sha256': hashlib.sha256(record_text(FILES)).hexdigest(),
            'tree': 'wheel-record', 'python': python, 'platform': platform}
        self.record = self.tmp / 'toolchain.json'
        self.write_record()
        patcher = mock.patch.dict(os.environ, {
            'KFR_TOOLCHAIN_RECORD': str(self.record), 'KFR_TOOLCHAIN_HOME': str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(ocp.OVERRIDE, None)
        self.root = self.home / UNPACK

    def write_record(self, **changes):
        self.asset.update(changes)
        self.record.write_text(json.dumps({'assets': {ocp.ASSET: self.asset}}))


class FetchTests(BindingsCase):
    def test_fetch_unpacks_the_named_wheel_and_verifies_every_file(self):
        done = toolchain.fetch([ocp.ASSET])
        self.assertEqual(Path(done[ocp.ASSET]), self.root.resolve())
        self.assertEqual((self.root / 'OCP/__init__.py').read_bytes(), FILES['OCP/__init__.py'])
        self.assertEqual(toolchain.verify([ocp.ASSET]), done)
        # a second fetch downloads nothing and still re-checks the tree
        self.wheel.unlink()
        self.assertEqual(toolchain.fetch([ocp.ASSET]), done)

    def test_a_download_that_is_not_the_recorded_wheel_is_refused(self):
        self.write_record(sha256='0' * 64)
        with self.assertRaisesRegex(toolchain.ToolchainError, 'does not match its recorded sha256'):
            toolchain.fetch([ocp.ASSET])
        self.assertFalse(self.root.exists())

    def test_an_unknown_name_is_a_tooling_failure(self):
        self.assertEqual(toolchain.main(['fetch', 'no_such_tool']), 2)
        self.assertEqual(toolchain.main(['verify', '--all']), 2)
        self.assertEqual(toolchain.main([]), 2)


class ResolutionTests(BindingsCase):
    def setUp(self):
        super().setUp()
        toolchain.fetch([ocp.ASSET])

    def test_the_recorded_tree_is_what_import_finds(self):
        directory, source = ocp.bindings()
        self.assertEqual((directory, source), (self.root.resolve(), 'toolchain'))
        self.assertTrue(ocp.available())
        spec = ocp.Finder().find_spec('OCP')
        self.assertEqual(Path(spec.origin), self.root.resolve() / 'OCP' / '__init__.py')
        self.assertIsNone(ocp.Finder().find_spec('OCPX'))
        self.assertIsNone(ocp.Finder().find_spec('OCP.gp'))
        described = ocp.describe()
        self.assertEqual(described['source'], 'toolchain')
        self.assertEqual(described['wheel_sha256'], self.asset['sha256'])

    def test_the_package_registers_exactly_one_finder_first(self):
        import sys
        ocp.install()
        finders = [f for f in sys.meta_path if isinstance(f, ocp.Finder)]
        self.assertEqual(len(finders), 1)
        self.assertIs(sys.meta_path[0], finders[0])

    def test_a_changed_library_is_refused_as_changed(self):
        (self.root / 'fake_ocp.libs/engine.dll').write_bytes(b'someone else rebuilt this')
        with self.assertRaisesRegex(ocp.Changed, 'engine.dll no longer matches its RECORD'):
            ocp.bindings()
        with self.assertRaises(ImportError):
            ocp.Finder().find_spec('OCP')
        with self.assertRaisesRegex(toolchain.ToolchainError, 'changed on disk'):
            toolchain.verify([ocp.ASSET])

    def test_a_rewritten_record_does_not_launder_a_changed_library(self):
        changed = dict(FILES, **{'fake_ocp.libs/engine.dll': b'someone else rebuilt this'})
        (self.root / 'fake_ocp.libs/engine.dll').write_bytes(changed['fake_ocp.libs/engine.dll'])
        (self.root / DIST / 'RECORD').write_bytes(record_text(changed))
        with self.assertRaisesRegex(ocp.Changed, 'changed on disk'):
            ocp.bindings()

    def test_a_missing_library_is_refused(self):
        (self.root / 'fake_ocp.libs/engine.dll').unlink()
        with self.assertRaisesRegex(ocp.Changed, 'incomplete: fake_ocp.libs/engine.dll is missing'):
            ocp.bindings()

    def test_a_file_the_record_does_not_name_is_refused(self):
        (self.root / 'OCP/planted.py').write_text('raise SystemExit')
        with self.assertRaisesRegex(ocp.Changed, 'OCP/planted.py is not named by its RECORD'):
            ocp.bindings()

    def test_interpreter_bytecode_caches_are_tolerated(self):
        cache = self.root / 'OCP' / '__pycache__'
        cache.mkdir()
        (cache / '__init__.cpython-311.pyc').write_bytes(b'cache')
        self.assertEqual(ocp.bindings()[1], 'toolchain')

    def test_a_wheel_for_another_interpreter_says_so(self):
        self.write_record(python='cp27')
        with self.assertRaisesRegex(ocp.Missing, 'built for cp27'):
            ocp.bindings()
        self.assertFalse(ocp.available())


class AbsentAndOverrideTests(BindingsCase):
    def test_not_fetched_names_the_command(self):
        self.assertFalse(ocp.available())
        with self.assertRaisesRegex(ocp.Missing, 'toolchain fetch ocp_bindings'):
            ocp.bindings()

    def test_a_record_without_the_asset_is_missing_not_a_crash(self):
        self.record.write_text(json.dumps({'assets': {}}))
        with self.assertRaisesRegex(ocp.Missing, 'records no ocp_bindings'):
            ocp.bindings()

    def test_the_override_is_explicit_and_reported_as_unchecked(self):
        other = self.tmp / 'elsewhere'
        (other / 'OCP').mkdir(parents=True)
        (other / 'OCP' / '__init__.py').write_text('')
        with mock.patch.dict(os.environ, {ocp.OVERRIDE: str(other)}):
            self.assertEqual(ocp.bindings(), (other, 'override'))
            self.assertTrue(ocp.available())
            self.assertIn('not hash-checked', ocp.describe()['note'])
            self.assertEqual(Path(ocp.Finder().find_spec('OCP').origin),
                             other / 'OCP' / '__init__.py')

    def test_an_override_without_the_package_is_refused(self):
        empty = self.tmp / 'empty'
        empty.mkdir()
        for value in (str(empty), str(self.tmp / 'absent')):
            with mock.patch.dict(os.environ, {ocp.OVERRIDE: value}):
                self.assertFalse(ocp.available())
                with self.assertRaisesRegex(ocp.Missing, 'holds no OCP package'):
                    ocp.bindings()


if __name__ == '__main__':
    unittest.main()

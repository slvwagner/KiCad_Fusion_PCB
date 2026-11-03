"""The routing toolchain is used only when its bytes match the record."""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kicad_fusion import toolchain
from kicad_fusion.autoroute import AutorouteError, freerouting


class ToolchainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / 'home'
        (self.home / 'fr').mkdir(parents=True)
        (self.home / 'jre').mkdir()
        self.jar = self.home / 'fr' / 'router.jar'
        self.java = self.home / 'jre' / 'java.exe'
        self.jar.write_bytes(b'jar bytes')
        self.java.write_bytes(b'java bytes')
        record = {'assets': {
            'freerouting_jar': {'url': 'https://example.invalid/router.jar',
                                'sha256': hashlib.sha256(b'jar bytes').hexdigest(),
                                'install': 'fr/router.jar'},
            'java': {'url': 'https://example.invalid/jre.zip', 'sha256': '0' * 64,
                     'unpack': 'jre', 'install': 'jre/java.exe',
                     'install_sha256': hashlib.sha256(b'java bytes').hexdigest()}}}
        self.record = Path(tmp.name) / 'toolchain.json'
        self.record.write_text(json.dumps(record))
        env = {'KFR_TOOLCHAIN_RECORD': str(self.record), 'KFR_TOOLCHAIN_HOME': str(self.home)}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        for variable in ('KFR_FREEROUTING_JAR', 'KFR_FREEROUTING_JAVA'):
            os.environ.pop(variable, None)

    def test_matching_install_resolves(self):
        self.assertEqual(freerouting.default_assets(), (self.jar, self.java))

    def test_a_changed_file_is_refused(self):
        self.java.write_bytes(b'someone else updated this')
        with self.assertRaisesRegex(AutorouteError, 'changed on disk'):
            freerouting.default_assets()

    def test_a_missing_file_says_how_to_fetch(self):
        self.jar.unlink()
        with self.assertRaisesRegex(AutorouteError, 'toolchain fetch'):
            freerouting.default_assets()

    def test_an_override_must_match_the_record(self):
        other = self.home / 'elsewhere.jar'
        other.write_bytes(b'a different jar')
        with mock.patch.dict(os.environ, {'KFR_FREEROUTING_JAR': str(other)}):
            with self.assertRaisesRegex(AutorouteError, 'does not match'):
                freerouting.default_assets()
        other.write_bytes(b'jar bytes')
        with mock.patch.dict(os.environ, {'KFR_FREEROUTING_JAR': str(other)}):
            self.assertEqual(freerouting.default_assets()[0], other)


if __name__ == '__main__':
    unittest.main()

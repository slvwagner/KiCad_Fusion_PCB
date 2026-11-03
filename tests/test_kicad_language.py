"""KiCad runs in English through its private profile only; other settings survive."""

import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import env


class EnglishProfileTests(unittest.TestCase):
    def test_default_language_becomes_english_and_other_settings_stay(self):
        with tempfile.TemporaryDirectory() as tmp:
            common = Path(tmp) / '10.0' / 'kicad_common.json'
            common.parent.mkdir(parents=True)
            common.write_text(json.dumps({'system': {'language': 'Default', 'file_history_size': 9},
                                          'graphics': {'canvas_type': 1}}), encoding='utf-8')
            env.english_kicad_config(tmp, version='10.0')
            data = json.loads(common.read_text(encoding='utf-8'))
            self.assertEqual(data['system']['language'], 'English')
            self.assertEqual(data['system']['file_history_size'], 9)
            self.assertEqual(data['graphics'], {'canvas_type': 1})

    def test_a_fresh_private_profile_is_created_in_english(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = env.english_kicad_config(tmp, version='10.0')
            self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['system']['language'],
                             'English')


if __name__ == '__main__':
    unittest.main()

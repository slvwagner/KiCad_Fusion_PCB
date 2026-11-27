"""Native DRC gets writable private settings and the installed library tables."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from kicad_fusion import env
from kicad_fusion.fab import gate


class PrivateDrcTests(unittest.TestCase):
    def test_default_drc_uses_temporary_profile_and_preserves_flags(self):
        seen = []
        def run(command, **kwargs):
            config = Path(kwargs['kicad_config_home'])
            self.assertTrue(config.is_dir())
            self.assertTrue(kwargs['crash_dialogs_suppressed'])
            self.assertIn('--refill-zones', command)
            self.assertIn('--save-board', command)
            self.assertIn('--schematic-parity', command)
            seen.append(config)
            return Mock(returncode=5, stdout='findings', stderr='')
        with patch.object(env, 'run_hidden', side_effect=run):
            self.assertEqual(gate.run_drc('board', 'report', cli='engine',
                             refill_zones=True, save_board=True, schematic_parity=True), (5, 'findings', ''))
        self.assertFalse(seen[0].exists())

    def test_explicit_profile_is_preserved(self):
        with patch.object(env, 'run_hidden', return_value=Mock(returncode=0, stdout='', stderr='')) as run:
            gate.run_drc('board', 'report', cli='engine', kicad_config_home='private')
        self.assertEqual(run.call_args.kwargs['kicad_config_home'], 'private')

    def test_stock_tables_are_seeded_but_existing_tables_survive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            template = root / 'install/share/kicad/template'
            template.mkdir(parents=True)
            for name in ('fp-lib-table', 'sym-lib-table'):
                (template / name).write_text('stock ' + name)
            config = root / 'private'
            with patch.object(env, 'kicad_root', return_value=root / 'install'):
                common = env.english_kicad_config(config, version='10.0')
                fp = common.parent / 'fp-lib-table'
                self.assertEqual(fp.read_text(), 'stock fp-lib-table')
                fp.write_text('custom table')
                env.english_kicad_config(config, version='10.0')
                self.assertEqual(fp.read_text(), 'custom table')
            self.assertEqual(json.loads(common.read_text())['system']['language'], 'English')

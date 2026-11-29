"""Machine-owned agent tooling must not absorb project conversations or credentials."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from kicad_fusion.review import chat_runtime
from kicad_fusion import project_data

class RuntimeBoundary(unittest.TestCase):
    def test_runtime_roots_are_external_and_project_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            with patch.dict(os.environ,{'KFR_CODEX_RUNTIME_HOME':str(base/'machine')}):
                one=chat_runtime.runtime_home(base/'one/chat',base/'one')
                two=chat_runtime.runtime_home(base/'two/chat',base/'two')
                self.assertNotEqual(one,two)
                self.assertFalse(one.is_relative_to(base/'one'))
            with patch.dict(os.environ,{'KFR_CODEX_RUNTIME_HOME':str(base/'one/cache')}):
                with self.assertRaises(ValueError):chat_runtime.runtime_home(base/'one/chat',base/'one')

    def test_environment_keeps_database_in_project_without_mutating_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);state=base/'project/chat';runtime=base/'machine'
            with patch.object(chat_runtime,'prepare',return_value=runtime), patch.dict(os.environ,{'CODEX_HOME':'host'}):
                env=chat_runtime.environment(state,base/'project')
                self.assertEqual(env['CODEX_HOME'],str(runtime))
                self.assertEqual(env['CODEX_SQLITE_HOME'],str(state/'sqlite'))
                self.assertEqual(os.environ['CODEX_HOME'],'host')

    def test_migration_archives_tooling_and_keeps_native_history_and_credentials(self):
        from kicad_fusion.review import codex_chat
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'project';state=root/'review/chat/codex';runtime=base/'machine'
            (state/'skills').mkdir(parents=True);runtime.mkdir()
            tool=state/'skills/example.py';tool.write_bytes(b'print("example")')
            (state/'sessions').mkdir();history=state/'sessions/session.jsonl';history.write_bytes(b'conversation')
            credentials=state/'auth.json';credentials.write_bytes(b'opaque fixture')
            (root/'review-chat.json').write_text(json.dumps({'codex_state':'review/chat/codex'}))
            service=Mock();archive=base/'recovery.zip'
            with patch.object(codex_chat,'configured',return_value=service),patch.object(codex_chat,'codex_login_status',return_value=(True,'signed')),patch.object(chat_runtime,'prepare',return_value=runtime):
                result=chat_runtime.migrate(root,archive)
            self.assertEqual(result['retired'],1)
            self.assertEqual(project_data.inventory(root),{})
            self.assertEqual((runtime/'skills/example.py').read_bytes(),b'print("example")')
            self.assertEqual(history.read_bytes(),b'conversation')
            self.assertEqual(credentials.read_bytes(),b'opaque fixture')
            self.assertTrue(archive.is_file());service.close.assert_called_once()

    def test_unsigned_runtime_does_not_retire_old_cache(self):
        from kicad_fusion.review import codex_chat
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'project';root.mkdir()
            (root/'review-chat.json').write_text('{}')
            with patch.object(codex_chat,'configured',return_value=Mock()),patch.object(codex_chat,'codex_login_status',return_value=(False,'signed out')),patch.object(chat_runtime,'prepare',return_value=base/'machine'):
                with self.assertRaisesRegex(ValueError,'Sign the isolated runtime'):
                    chat_runtime.migrate(root,base/'recovery.zip')
            self.assertFalse((base/'recovery.zip').exists())

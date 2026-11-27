"""tools/agent_jobs.py against a fake CLI that speaks stream-json: no network, no model."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'tools' / 'agent_jobs.py'
FAKE = '''
import sys, json, time, uuid
args = sys.argv[1:]
msg = sys.stdin.read()
sid = args[args.index('--resume') + 1] if '--resume' in args else str(uuid.uuid4())
assert '--allowedTools' in args and '--disallowedTools' in args
assert not any('bypass' in a.lower() or 'skip-permissions' in a.lower() for a in args)
print(json.dumps({"type": "system", "subtype": "init", "session_id": sid}), flush=True)
time.sleep(0.3)
print(json.dumps({"type": "assistant", "session_id": sid,
                  "message": {"content": [{"type": "text", "text": "echo " + msg}]}}), flush=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": "FAIL" in msg,
                  "session_id": sid, "result": "done " + msg, "total_cost_usd": 0.01}), flush=True)
'''


def _load():
    spec = importlib.util.spec_from_file_location('agent_jobs', TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class AgentJobsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.fake = Path(self.tmp.name) / 'fake_cli.py'
        self.fake.write_text(FAKE, encoding='utf-8')
        self.jobs = Path(self.tmp.name) / 'jobs'
        self.env = dict(os.environ, KFR_CLAUDE_CLI=str(self.fake))

    def tearDown(self):
        self.tmp.cleanup()

    def run_tool(self, *args):
        code = (f'import sys, importlib.util; s = importlib.util.spec_from_file_location("j", r"{TOOL}");'
                f'm = importlib.util.module_from_spec(s); s.loader.exec_module(m);'
                f'from pathlib import Path; m.JOBS = Path(r"{self.jobs}");'
                f'sys.argv[0] = r"{TOOL}"; sys.exit(m.main(sys.argv[1:]))')
        return subprocess.run([sys.executable, '-c', code, *args], capture_output=True,
                              text=True, env=self.env, cwd=self.tmp.name)

    def wait(self, name, states=('done', 'failed'), timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            try:
                st = json.loads((self.jobs / name / 'status.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):  # being replaced at this instant
                time.sleep(0.05)
                continue
            if st.get('state') in states:
                return st
            time.sleep(0.2)
        self.fail(f'{name} did not reach {states}')

    def test_job_runs_and_queued_message_resumes_same_session(self):
        # the detached supervisor imports the tool from disk, so point it at the temp jobs dir
        self.env['KFR_AGENT_JOBS_DIR'] = str(self.jobs)
        r = self.run_tool('start', 'one', '--prompt', 'hello', '--profile', 'readonly')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.run_tool('send', 'one', 'second')
        st = self.wait('one')
        self.assertEqual(st['state'], 'done')
        self.assertEqual(st['turns'], 2)
        self.assertEqual(st['last_reply'], 'done second')
        events = (self.jobs / 'one' / 'events.jsonl').read_text(encoding='utf-8').splitlines()
        sids = {json.loads(e)['session_id'] for e in events}
        self.assertEqual(len(sids), 1, 'the queued message must resume the same session')

    def test_send_after_end_resumes(self):
        self.env['KFR_AGENT_JOBS_DIR'] = str(self.jobs)
        self.run_tool('start', 'two', '--prompt', 'hello', '--profile', 'readonly')
        self.wait('two')
        r = self.run_tool('send', 'two', 'later')
        self.assertIn('resumed', r.stdout)
        time.sleep(0.5)
        st = self.wait('two')
        self.assertEqual((st['turns'], st['last_reply']), (2, 'done later'))

    def test_failed_turn_is_reported_as_failed_with_exit_5(self):
        self.env['KFR_AGENT_JOBS_DIR'] = str(self.jobs)
        self.run_tool('start', 'bad', '--prompt', 'FAIL please', '--profile', 'readonly')
        self.assertEqual(self.wait('bad')['state'], 'failed')
        self.assertEqual(self.run_tool('status', 'bad').returncode, 5)

    def test_bad_names_and_empty_input_are_refused(self):
        for name in ('../x', 'a/b', 'c:d', ''):
            self.assertNotEqual(self.run_tool('start', name, '--prompt', 'x').returncode, 0)
        self.assertNotEqual(self.run_tool('start', 'e', '--prompt', '   ').returncode, 0)
        self.assertNotEqual(self.run_tool('start', 'f', '--prompt', 'x', '--profile', 'root').returncode, 0)

    def test_push_and_destructive_commands_are_disallowed_in_every_profile(self):
        mod = _load()
        for bad in ('Bash(git push*)', 'Bash(rm -rf*)', 'Bash(git reset --hard*)', 'Bash(git clean*)'):
            self.assertIn(bad, mod.DISALLOWED)
        for prof in mod.PROFILES.values():
            self.assertFalse(any('git push' in t for t in prof))
        self.assertFalse(any(t in mod.PROFILES['readonly'] for t in ('Edit', 'Write', 'Workflow')))



class JobDataBelongsToTheProject(unittest.TestCase):
    def setUp(self):
        self.mod = _load()

    def test_no_project_and_no_folder_is_refused(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('KFR_AGENT_JOBS_DIR', None)
            with self.assertRaisesRegex(SystemExit, 'belongs to the project'):
                self.mod.use_project(None)

    def test_a_jobs_folder_inside_the_repository_is_refused(self):
        with self.assertRaisesRegex(SystemExit, 'inside the repository'):
            self.mod.use_project(ROOT)

    def test_the_project_holds_its_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.mod.use_project(tmp), Path(tmp).resolve() / 'agent-jobs')


if __name__ == '__main__':
    unittest.main()

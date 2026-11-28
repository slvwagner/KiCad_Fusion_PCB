"""A review built by older tools must not replace the published one (a real temporary git repo)."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.review import publish_guard

ASSETS = Path(__file__).resolve().parents[1] / 'src' / 'kicad_fusion' / 'review' / 'assets'
OLD_PLACEHOLDER = 'Chat: not connected in this version'


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


class PublishGuardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.repo, self.project = Path(tmp.name) / 'repo', Path(tmp.name) / 'project'
        self.repo.mkdir()
        self.project.mkdir()
        git(self.repo, 'init', '-q', '-b', 'main')
        git(self.repo, 'config', 'user.email', 'test@example.invalid')
        git(self.repo, 'config', 'user.name', 'test')
        self.commit('a')
        self.old = git(self.repo, 'rev-parse', 'HEAD')
        git(self.repo, 'branch', 'old-branch')
        self.commit('b')

    def commit(self, name):
        (self.repo / name).write_text(name)
        git(self.repo, 'add', name)
        git(self.repo, 'commit', '-q', '-m', name)

    def test_first_publication_is_allowed_and_recorded(self):
        self.assertTrue(publish_guard.check(self.project, self.repo)[0])
        rec = publish_guard.record(self.project, self.repo)
        stored = json.loads((self.project / publish_guard.RECORD).read_text())
        self.assertEqual(stored['commit'], rec['commit'])
        self.assertEqual(stored['branch'], 'main')

    def test_an_older_branch_is_refused_and_a_newer_commit_allowed(self):
        publish_guard.record(self.project, self.repo)          # published from main at b
        git(self.repo, 'checkout', '-q', 'old-branch')          # a branch cut before b
        allowed, why = publish_guard.check(self.project, self.repo)
        self.assertFalse(allowed)
        self.assertIn('does not contain', why)
        git(self.repo, 'checkout', '-q', 'main')
        self.commit('c')                                        # newer than the publication
        self.assertTrue(publish_guard.check(self.project, self.repo)[0])

    def test_a_branch_that_merged_the_published_commit_is_allowed(self):
        publish_guard.record(self.project, self.repo)
        git(self.repo, 'checkout', '-q', 'old-branch')
        self.commit('side')
        git(self.repo, 'merge', '-q', '--no-edit', 'main')
        self.assertTrue(publish_guard.check(self.project, self.repo)[0])

    def test_unknown_or_unreadable_records_do_not_refuse(self):
        rec = self.project / publish_guard.RECORD
        rec.parent.mkdir(parents=True, exist_ok=True)
        rec.write_text('{"commit": "0123456789abcdef0123456789abcdef01234567"}')
        self.assertTrue(publish_guard.check(self.project, self.repo)[0])
        rec.write_text('not json')
        self.assertTrue(publish_guard.check(self.project, self.repo)[0])

    def test_the_page_template_never_carries_the_old_chat_placeholder(self):
        # the chat panel is one shared markup (agent_chat.html), placed by both pages
        html = (ASSETS / 'workbench.html').read_text(encoding='utf-8') + (ASSETS / 'agent_chat.html').read_text(encoding='utf-8')
        self.assertNotIn(OLD_PLACEHOLDER, html)
        self.assertIn('/*__WB_CHAT_LINE__*/', (ASSETS / 'workbench.html').read_text(encoding='utf-8'))
        self.assertIn('id="wb-chat-provider"', html)


if __name__ == '__main__':
    unittest.main()

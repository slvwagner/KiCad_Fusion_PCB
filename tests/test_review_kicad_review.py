"""The KiCad review package (review/kicad_review.py) — archive contract,
launch law and the served API row.

Everything but the final exec is synthetic: a real zip with plausible KiCad
files, launched through an injectable launcher (subprocess.Popen is never
started in a test). Each refusal is a law with its own test.
"""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from kicad_fusion.review import kicad_review as kr
from kicad_fusion.review import page as review_page
from kicad_fusion.review import server as review_server
from kicad_fusion.review.tasks import TaskStore, review_id


def archive_doc(tmp, *, board_sha='b' * 64, schematic_sha='s' * 64,
                live=True, proofs=None):
    """Build + document a minimal verified package (entrypoints are
    prefix-free names — the manifest's own law)."""
    files = {
        'Example.kicad_pro': '(kicad_pro)',
        'Example.kicad_pcb': '(kicad_pcb)',
        'Example.kicad_sch': '(kicad_sch)',
    }
    blob = {
        'schema_version': 1,
        'source_id': 'trial',
        'project': 'Example.kicad_pro',
        'board': 'Example.kicad_pcb', 'schematic': 'Example.kicad_sch',
        'board_sha256': board_sha, 'schematic_sha256': schematic_sha,
        'identity': {'live_update_paths': live},
        'files': {name: __import__('hashlib').sha256(
            files[name].encode()).hexdigest() for name in files},
        **(proofs or {}),
    }
    path = tmp / 'pkg.kicad_zip'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('pkg/project-manifest.json', json.dumps(blob))
        for name, content in files.items():
            z.writestr('pkg/' + name, content)
    archive_rec = {'path': 'pkg.kicad_zip', 'sha256':
                   __import__('hashlib').sha256(path.read_bytes()).hexdigest()}
    doc = {'schema_version': 1, 'archive': archive_rec,
           'source_id': 'trial',
           'board_sha256': board_sha, 'schematic_sha256': schematic_sha,
           'identity': {'live_update_paths': live}}
    if proofs:
        doc['proofs'] = proofs
    return path, doc


class ArchiveLawTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='kicadrev-'))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_inspect_passes_and_carries_manifest(self):
        _, doc = archive_doc(self.tmp)
        manifest, prefix = kr.inspect_archive(self.tmp / 'pkg.kicad_zip')
        self.assertEqual(prefix, 'pkg/')
        self.assertEqual(manifest['project'], 'Example.kicad_pro')

    def test_a_traversal_member_refuses(self):
        path = self.tmp / 'bad.kicad_zip'
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('pkg/project-manifest.json', json.dumps(
                {'files': {'../evil': '0'}, 'project': 'x',
                 'board': 'x', 'schematic': 'x'}))
            z.writestr('pkg/../evil', 'evil')
        with self.assertRaises(ValueError):
            kr.inspect_archive(path)

    def test_a_symlink_member_refuses(self):
        path = self.tmp / 'sym.kicad_zip'
        info = zipfile.ZipInfo('pkg/link')
        info.external_attr = (0o120777 << 16)
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr(info, '../elsewhere')
            z.writestr('pkg/project-manifest.json', '{}')
        with self.assertRaises(ValueError):
            kr.inspect_archive(path)

    def test_a_changed_member_refuses(self):
        _, doc = archive_doc(self.tmp)
        # rebuild the package with one tampered member, keep the manifest's
        # recorded hashes — the manifest stays stale on purpose
        import hashlib, zipfile as zf
        with zf.ZipFile(str(self.tmp / 'pkg.kicad_zip')) as original:
            blob = json.loads(original.read('pkg/project-manifest.json'))
            members = {n: original.read(n) for n in original.namelist()
                       if n != 'pkg/project-manifest.json'}
        members['pkg/Example.kicad_pcb'] = b'(tampered)'
        path = self.tmp / 'tampered.kicad_zip'
        with zf.ZipFile(path, 'w') as z:
            for name, data in members.items():
                z.writestr(name, data)
            z.writestr('pkg/project-manifest.json', json.dumps(blob))
        with self.assertRaises(ValueError) as caught:
            kr.inspect_archive(path)
        self.assertIn('member changed', str(caught.exception))

    def test_verify_doc_laws(self):
        _, doc = archive_doc(self.tmp)
        # binding mismatch refuses
        with self.assertRaises(ValueError) as caught:
            kr.verify_doc(self.tmp, doc, board_sha='x' * 64, schematic_sha='s' * 64)
        self.assertIn('another source', str(caught.exception))
        # missing identity audit refuses
        broken = {k: v for k, v in doc.items() if k != 'identity'}
        with self.assertRaises(ValueError) as caught:
            kr.verify_doc(self.tmp, broken, board_sha='b' * 64, schematic_sha='s' * 64)
        self.assertIn('identity audit', str(caught.exception))
        # parent chains refuse (not ported here)
        chained = dict(doc, readback_parent={})
        with self.assertRaises(ValueError) as caught:
            kr.verify_doc(self.tmp, chained)
        self.assertIn('rebuild the package fresh', str(caught.exception))
        # the happy path binds and carries the manifest
        manifest, prefix = kr.verify_doc(self.tmp, doc,
                                         board_sha='b' * 64, schematic_sha='s' * 64)
        self.assertEqual(manifest['project'], 'Example.kicad_pro')


class WorkspaceLawTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='kicadws-'))
        self.launches = []
        self._root_env = dict(kr.__dict__.get('os', None) or {})
        import os
        self._old_env = os.environ.get('KFR_KICAD_ROOT')

    def tearDown(self):
        import os, shutil
        if self._old_env is not None:
            os.environ['KFR_KICAD_ROOT'] = self._old_env
        else:
            os.environ.pop('KFR_KICAD_ROOT', None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _launcher(self, argv, **kwargs):
        class Child:
            pid = 4242
        self.launches.append(argv)
        return Child()

    def test_open_extracts_a_workspace_and_retains_it(self):
        import os
        os.environ['KFR_KICAD_ROOT'] = str(self.tmp / 'kicad')
        (self.tmp / 'kicad/bin').mkdir(parents=True)
        (self.tmp / 'kicad/bin/kicad.exe').write_text('exe')
        _, doc = archive_doc(self.tmp)
        result = kr.open_project(self.tmp, doc, launch=self._launcher)
        self.assertTrue(result['opened'])
        ws = Path(result['project'])
        self.assertTrue(ws.is_file())
        first_argv = self.launches[0]
        # second open: the workspace is REUSED, never re-extracted; user
        # edits made between opens would now be lost by a rebuild
        marker = ws.parent.parent / 'workspace-source.json'
        self.assertTrue(marker.is_file())
        ws.write_text('(user edited)')
        # a moved project is an error, never a silent reset
        (ws.parent.parent / 'pkg' / 'Example.kicad_pro').replace(
            ws.parent.parent / 'pkg' / 'moved.kicad_pro')
        with self.assertRaises(ValueError) as caught:
            kr.open_project(self.tmp, doc, launch=self._launcher)
        self.assertIn('was moved or deleted', str(caught.exception))
        # launch argv: the exe plus the project, env isolated
        self.assertIn(str(ws.parent.parent / 'pkg' / 'Example.kicad_pro'), first_argv[1])

    def test_an_open_workspace_is_brought_forward_not_launched_twice(self):
        # Measured 2026-11-05: a second KiCad on a locked project stops at a
        # "File Open Warning" hidden behind the browser -- the button looked dead.
        import os
        os.environ['KFR_KICAD_ROOT'] = str(self.tmp / 'kicad')
        (self.tmp / 'kicad/bin').mkdir(parents=True)
        (self.tmp / 'kicad/bin/kicad.exe').write_text('exe')
        _, doc = archive_doc(self.tmp)
        first = kr.open_project(self.tmp, doc, launch=self._launcher,
                                running=lambda p: self.fail('no lock yet: no lookup'))
        project = Path(first['project'])
        project.with_name('~' + project.name + '.lck').write_text('{}')
        focused = []
        again = kr.open_project(self.tmp, doc, launch=self._launcher,
                                running=lambda p: [777] if Path(p) == project else [],
                                focus=lambda pid: focused.append(pid) or True)
        self.assertEqual(len(self.launches), 1)
        self.assertEqual((again['already_open'], again['focused'], again['pid']), (True, True, 777))
        self.assertEqual(focused, [777])
        # a stale lock (no KiCad on this project) launches as before
        kr.open_project(self.tmp, doc, launch=self._launcher, running=lambda p: [])
        self.assertEqual(len(self.launches), 2)

    def test_open_refuses_without_kicad_root(self):
        import os
        os.environ.pop('KFR_KICAD_ROOT', None)
        _, doc = archive_doc(self.tmp)
        with self.assertRaises(ValueError) as caught:
            kr.open_project(self.tmp, doc, launch=self._launcher)
        self.assertIn('KiCad 10 was not found', str(caught.exception))


class ServedApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='kicadserved-'))
        self.prep = self.tmp / 'prep'
        self.root = self.tmp

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build_page_with_package(self):
        _, doc = archive_doc(self.tmp)
        board_sha = 'b' * 64
        rep = {'schema_version': 1, 'board_sha256': board_sha,
               'findings': [{'id': 'f1', 'title': 't', 'kind': 'loose',
                             'severity': 'low', 'status': 'open',
                             'references': [], 'side': 'top', 'score': None,
                             'stable_key': 'k'}]}
        rep['review_id'] = review_id(rep)
        merged = review_page.merged_findings([rep], board_sha)
        data = review_page.payload(
            self.root, self.prep, {'review_id': 'trial', 'kind': 'trial',
                                   'fingerprint': 'f'},
            {}, [], [], {}, {}, board={'board_sha256': board_sha},
            findings_review=merged,
            kicad_review={'archive': doc['archive'], 'project': 'Example.kicad_pro',
                          'identity': {'live_update_paths': True}, 'proofs': {},
                          'proofed': False, 'source_id': 'trial'})
        self.prep.mkdir(parents=True, exist_ok=True)
        review_page.write(self.root, self.prep, data)
        return merged, doc

    def test_page_carries_the_panel_and_the_server_serves_the_row(self):
        merged, doc = self.build_page_with_package()
        files = review_server.ReviewFiles(self.root, self.prep / 'review.html')
        self.assertIsNotNone(files.kicad)
        self.assertEqual(files.kicad['project'], 'Example.kicad_pro')
        store = TaskStore(self.root / 'tasks.sqlite3')
        store.register(merged)
        with review_server.make_server(files, 0, store) as srv:
            port = srv.server_port
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            base = f'http://127.0.0.1:{port}'
            got = json.loads(urllib.request.urlopen(
                base + '/api/kicad', timeout=5).read())
            self.assertIn('archive_sha256', got)
            self.assertIn('csrf_token', got)
            # the contract: available reflects the real executable lookup,
            # whatever the environment carries (a test box with KiCad
            # installed reports True — never pin the boolean, pin the law)
            self.assertEqual(got['available'],
                             kr.executable() is not None)
            self.assertEqual(got['archive_sha256'], doc['archive']['sha256'])
            page = urllib.request.urlopen(
                base + '/' + files.page_key, timeout=5).read()
            self.assertIn(b'kicad-review-panel', page)
            self.assertIn(b'kicad_review.js', page)
            srv.shutdown()

    def test_a_page_without_a_package_answers_404(self):
        self.prep.mkdir(parents=True, exist_ok=True)
        rep = {'schema_version': 1, 'board_sha256': 'b' * 64,
               'findings': [{'id': 'f1', 'title': 't', 'kind': 'loose',
                             'severity': 'low', 'status': 'open',
                             'references': [], 'side': 'top', 'score': None,
                             'stable_key': 'k'}]}
        rep['review_id'] = review_id(rep)
        (self.prep / 'review.html').write_text(
            '<script>\nconst FINDING_REVIEW = ' + json.dumps(rep) + ';\n</script>',
            encoding='utf-8')
        files = review_server.ReviewFiles(self.root, self.prep / 'review.html')
        self.assertIsNone(files.kicad)
        store = TaskStore(self.root / 't2.sqlite3')
        store.register(rep)
        with review_server.make_server(files, 0, store) as srv:
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            base = f'http://127.0.0.1:{srv.server_port}'
            try:
                urllib.request.urlopen(base + '/api/kicad', timeout=5)
                self.fail('expected 404')
            except urllib.error.HTTPError as error:
                self.assertEqual(error.code, 404)
                self.assertEqual(error.read(), b'No KiCad package is bound to this review')
            finally:
                srv.shutdown()


if __name__ == '__main__':
    unittest.main()
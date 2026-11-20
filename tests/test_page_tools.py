"""The generic page tools: screenshots at given sizes, and the screen reading.

Two tiers.  Wherever ``node`` is installed: bad arguments are exit 2 and nothing
is written.  With ``KFR_BROWSER_TESTS`` set (node + Chrome): an invented page is
shot at two sizes, the one too narrow for it is reported as overflowing (exit 5),
the PNGs match their reported hashes, the input is untouched, and the screen
reader keeps the headless number apart from the monitor.
"""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

BROWSER = Path(__file__).resolve().parent / 'browser'
NODE = shutil.which('node')
RUN = os.environ.get('KFR_BROWSER_TESTS')

PAGE = ('<!doctype html><html><head><meta charset="utf-8"><title>t</title></head>'
        '<body style="margin:0"><div id="wide" style="width:900px;height:50px">x</div>'
        '</body></html>').encode('utf-8')


def node(script, *argv):
    return subprocess.run([NODE, str(BROWSER / script), *[str(a) for a in argv]],
                          capture_output=True, text=True, encoding='utf-8', timeout=180)


class _Files(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.page = self.tmp / 'page.html'
        self.page.write_bytes(PAGE)
        self.out = self.tmp / 'out'
        self.out.mkdir()


@unittest.skipUnless(NODE, 'node is not installed')
class ArgumentTest(_Files):

    def test_bad_arguments_exit_2_and_write_nothing(self):
        cases = [(), (self.page,), (self.page, self.out), (self.page, self.out, 'wide'),
                 (self.page, self.out, '800x'), (self.tmp / 'absent.html', self.out, '800x600'),
                 (self.page, self.tmp / 'no-such-dir', '800x600'),
                 (self.page, self.out, '800x600', '--frobnicate')]
        for argv in cases:
            with self.subTest(argv=[str(a) for a in argv]):
                run = node('shot_page.mjs', *argv)
                self.assertEqual(run.returncode, 2)
                self.assertIn('shot_page:', run.stderr)
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertEqual(self.page.read_bytes(), PAGE)
        self.assertEqual(node('screen_geometry.mjs', '--what').returncode, 2)


@unittest.skipUnless(NODE and RUN, 'set KFR_BROWSER_TESTS to run (node + Chrome)')
class BrowserTest(_Files):

    def test_one_png_per_size_and_overflow_is_a_finding(self):
        run = node('shot_page.mjs', self.page, self.out, '1200x700', '600x700@2',
                   '--wait-selector', '#wide')
        self.assertEqual(run.returncode, 5, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report['source']['sha256'], hashlib.sha256(PAGE).hexdigest())
        self.assertEqual(report['overflow_sizes'], ['600x700@2'])
        wide, narrow = report['shots']
        self.assertEqual((wide['innerWidth'], wide['overflow_x']), (1200, False))
        self.assertEqual((narrow['innerWidth'], narrow['scrollWidth'], narrow['overflow_px']),
                         (600, 900, 300))
        for shot in report['shots']:
            png = Path(shot['png']).read_bytes()
            self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
            self.assertEqual(shot['png_sha256'], hashlib.sha256(png).hexdigest())
        self.assertEqual(sorted(p.name for p in self.out.iterdir()),
                         ['shot-1200x700.png', 'shot-600x700@2.png'])
        self.assertEqual(self.page.read_bytes(), PAGE)

    def test_a_page_that_fits_is_exit_0_and_a_missing_selector_exit_2(self):
        self.assertEqual(node('shot_page.mjs', self.page, self.out, '1000x600').returncode, 0)
        run = node('shot_page.mjs', self.page, self.out, '1000x600', '--wait-selector',
                   '#never', '--timeout-ms', '1500')
        self.assertEqual(run.returncode, 2)
        self.assertIn('did not become ready', run.stderr)

    def test_the_headless_number_is_never_called_the_monitor(self):
        run = node('screen_geometry.mjs')
        self.assertIn(run.returncode, (0, 6))
        report = json.loads(run.stdout)
        self.assertIs(report['headless']['is_the_monitor'], False)
        self.assertEqual(report['headed_device_pixel_ratio']['status'], 'not_verified')
        self.assertEqual(run.returncode, 0 if report['os']['status'] == 'measured' else 6)


if __name__ == '__main__':
    unittest.main()

"""The fills export (task 3, fills-as-artifact).

The default tier covers the worker contract against the pure side; the one
engine-backed integration runs the worker on a synthetic two-layer board
and is skipped unless ``KFR_KICAD_ROOT`` is set.
"""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.verify import fills


ZONE_BOARD = '''(kicad_pcb (version 20260206) (generator "t")
	(general (thickness 1.6))
	(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (36 "Edge.Cuts" user))
	(gr_line (start 0 0) (end 30 0) (layer "Edge.Cuts") (width 0.1))
	(gr_line (start 30 0) (end 30 20) (layer "Edge.Cuts") (width 0.1))
	(gr_line (start 30 20) (end 0 20) (layer "Edge.Cuts") (width 0.1))
	(gr_line (start 0 20) (end 0 0) (layer "Edge.Cuts") (width 0.1))
	(zone (net 0) (net_name "GND") (layers "F.Cu") (hatch edge 0.5)
		(min_thickness 0.2) (filled_areas_thickness no)
		(fill (thermal_gap 0.4) (thermal_bridge_width 0.4))
		(polygon (pts (xy 2 2) (xy 28 2) (xy 28 18) (xy 2 18)))))'''


@unittest.skipUnless(os.environ.get('KFR_KICAD_ROOT'), 'needs a KiCad install')
class FillsTests(unittest.TestCase):
    """The worker + host glue, measured against the engine (the read of a
    SAVED fill needs the engine: a zone's saved fill only exists after a
    ZONE_FILLER run, which is exactly the source's own workflow)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='fills-'))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _filled_copy(self, source):
        """Refill the zone on a disposable copy — the exporter itself never
        computes a fill (the source's stated workflow)."""
        import kicad_fusion.env as env
        script = self.tmp / 'fill_once.py'
        script.write_text(
            'import pcbnew, sys\n'
            'board = pcbnew.LoadBoard(sys.argv[1])\n'
            'board.BuildConnectivity()\n'
            'if not pcbnew.ZONE_FILLER(board).Fill(board.Zones()): sys.exit(3)\n'
            'pcbnew.SaveBoard(sys.argv[2], board)\n',
            encoding='utf-8')
        out = self.tmp / ('filled-' + source.name)
        run = env.run_hidden(
            [str(env.kicad_python()), '-I', str(script), str(source), str(out)],
            timeout=300)
        self.assertEqual(run.returncode, 0, run.stderr.strip())
        return out

    def test_empty_zone_exports_no_islands(self):
        source = self.tmp / 'empty.kicad_pcb'
        source.write_text(ZONE_BOARD, encoding='utf-8')
        # no fill has ever been computed: the export reads saved fill only
        payload = fills.export(source)
        self.assertEqual(payload['islands'], [])
        self.assertTrue(payload['boards_agree'])
        self.assertEqual(payload['board_sha256'],
                         hashlib.sha256(source.read_bytes()).hexdigest())

    def test_refilled_zone_exports_its_islands(self):
        source = self.tmp / 'zone.kicad_pcb'
        source.write_text(ZONE_BOARD, encoding='utf-8')
        candidate = self._filled_copy(source)
        payload = fills.export(candidate)
        self.assertGreater(len(payload['islands']), 0)
        island = payload['islands'][0]
        self.assertEqual(island['net'], 'GND')
        self.assertEqual(island['layer'], 'F.Cu')
        self.assertGreater(len(island['outline']), 3)
        xs = [p[0] for p in island['outline']]
        ys = [p[1] for p in island['outline']]
        self.assertLessEqual(min(xs), 2.0)
        self.assertGreaterEqual(max(xs), 28.0)
        self.assertLessEqual(round(min(ys), 4), 2.0)
        self.assertGreaterEqual(round(max(ys), 4), 18.0)

    def test_cli_exit_law_and_report_hash(self):
        import io
        import contextlib
        import sys
        from unittest import mock
        source = self.tmp / 'zone.kicad_pcb'
        source.write_text(ZONE_BOARD, encoding='utf-8')
        with mock.patch.object(sys, 'argv',
                               ['fills', str(source),
                                '--output', str(self.tmp / 'out.json')]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(fills.main(), 0)
        payload = json.loads((self.tmp / 'out.json').read_text(encoding='utf-8'))
        self.assertEqual(payload['board_sha256'],
                         hashlib.sha256(source.read_bytes()).hexdigest())


if __name__ == '__main__':
    unittest.main()
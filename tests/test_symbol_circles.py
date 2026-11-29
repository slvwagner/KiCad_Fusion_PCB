"""Schematic symbol circles keep their size and fill through the conversion.

EAGLE/Fusion write a circle's size as ``radius``; the converter read ``r`` and wrote every circle
with radius 0, so a fiducial's filled disc and a hole's ring showed as dots. A circle of width 0
is EAGLE's filled disc; KiCad's word for that fill is ``outline`` (a symbol library holding
``(fill (type solid))`` does not load in KiCad 10). Synthetic data only.
"""
import os
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from kicad_fusion.emit._legacy_core import symbol_graphics

NEWLINE = chr(10)


class SymbolCircles(unittest.TestCase):
    def test_radius_and_fill_follow_eagle(self):
        symbol = ET.fromstring('<symbol><circle x="0" y="0" radius="2.54" width="0" layer="94"/>'
                               '<circle x="1" y="2" radius="1.8" width="0.254" layer="94"/></symbol>')
        text = NEWLINE.join(symbol_graphics(list(symbol), 1, {}))
        self.assertIn('(circle (center 0 0) (radius 2.54)', text)
        self.assertIn('(circle (center 1 2) (radius 1.8)', text)
        disc, ring = text.split('(circle')[1:]
        self.assertIn('(fill (type outline))', disc)    # width 0: a filled disc (KiCad's word for it)
        self.assertIn('(fill (type none))', ring)       # with a width: a ring
        self.assertIn('(stroke (width 0.254)', ring)
        self.assertNotIn('(type solid)', text)


def _kicad_cli():
    root = os.environ.get('KFR_KICAD_ROOT')
    if not root:
        return None
    for name in ('kicad-cli.exe', 'kicad-cli'):
        path = Path(root) / 'bin' / name
        if path.is_file():
            return path
    return None


@unittest.skipUnless(_kicad_cli(), 'set KFR_KICAD_ROOT to load the library in KiCad')
class FilledCircleLoadsInKiCad(unittest.TestCase):
    def test_a_library_with_a_filled_disc_loads(self):
        symbol = ET.fromstring('<symbol><circle x="0" y="0" radius="2.54" width="0" layer="94"/></symbol>')
        body = NEWLINE.join(symbol_graphics(list(symbol), 2, {}))
        library = NEWLINE.join([
            '(kicad_symbol_lib (version 20241209) (generator "example")',
            ' (symbol "DISC" (in_bom yes) (on_board yes)',
            '  (property "Reference" "X" (at 0 0 0) (effects (font (size 1.27 1.27))))',
            '  (property "Value" "DISC" (at 0 0 0) (effects (font (size 1.27 1.27))))',
            '  (symbol "DISC_1_1"', body, '  )', ' )', ')', ''])
        folder = Path(tempfile.mkdtemp())
        (folder / 'example.kicad_sym').write_text(library, encoding='utf-8')
        result = subprocess.run([str(_kicad_cli()), 'sym', 'export', 'svg', '-o', str(folder / 'out'),
                                 str(folder / 'example.kicad_sym')], capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        svg = next((folder / 'out').glob('*.svg')).read_text(encoding='utf-8')
        self.assertIn('r="2.5400"', svg)


if __name__ == '__main__':
    unittest.main()

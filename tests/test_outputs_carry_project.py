"""Every routing pass writes its output board together with its project.

A board alone is measured under KiCad's defaults; worse, the engine writes a
default .kicad_pro beside it on save, so the missing project is invisible
(measured: a clean rip-up result re-measured as 2 opens and 347 non-silk
findings).  A bare `shutil.copyfile(<board>, out_board)` is the defect.
"""

import re
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / 'src' / 'kicad_fusion' / 'autoroute'
ALLOWED = {'campaign.py': 1}   # write_output itself copies the board after the project


class OutputsCarryProjectTests(unittest.TestCase):
    def test_no_pass_copies_a_bare_board_to_its_output(self):
        found = {}
        for path in sorted(SRC.glob('*.py')):
            text = path.read_text(encoding='utf-8')
            hits = re.findall(r'shutil\.copyfile\(\w+, out_board\)', text)
            guarded = len(re.findall(r'if (?:\w+\.name != out_board\.name|out_board\.name != \w+\.name):'
                                     r'\s*\n\s*shutil\.copyfile', text))
            if len(hits) - guarded > ALLOWED.get(path.name, 0):
                found[path.name] = hits
        self.assertEqual(found, {})


if __name__ == '__main__':
    unittest.main()

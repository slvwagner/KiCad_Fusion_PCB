"""Dangling stubs are peeled in one geometric pass; pre-existing copper is kept."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kicad_fusion.autoroute import boards

BOARD = '''(kicad_pcb (version 20240108) (generator "t")
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal))
  (footprint "R" (at 0 0) (property "Reference" "R1")
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "S")))
  (footprint "R" (at 10 0) (property "Reference" "R2")
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "S")))
  (segment (start 0 0) (end 10 0) (width 0.2) (layer "F.Cu") (net "S") (uuid "aaaa0001"))
  (segment (start 10 0) (end 10 5) (width 0.2) (layer "F.Cu") (net "S") (uuid "aaaa0002"))
  (segment (start 10 5) (end 14 5) (width 0.2) (layer "F.Cu") (net "S") (uuid "aaaa0003"))
  (segment (start 0 0) (end 0 -4) (width 0.2) (layer "F.Cu") (net "S") (uuid "bbbb0001"))
)'''


class PeelTests(unittest.TestCase):
    def run_peel(self, keep=()):
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / 'b.kicad_pcb'
            board.write_text(BOARD, encoding='utf-8')
            seen = {}

            def fake_worker(op, src, out, uuids_path):
                seen['op'] = op
                seen['uuids'] = json.loads(Path(uuids_path).read_text(encoding='utf-8'))
                return {'removed': len(seen['uuids']), 'removed_vias': 0}

            with mock.patch.object(boards, '_run_worker', side_effect=fake_worker):
                result = boards.peel_dangling(board, board, keep=keep)
            return result, seen

    def test_a_two_segment_stub_goes_in_one_pass(self):
        result, seen = self.run_peel()
        self.assertEqual(seen['op'], 'clean-dangling')
        self.assertEqual(set(seen['uuids']), {'aaaa0002', 'aaaa0003', 'bbbb0001'})
        self.assertEqual(result['removed'], 3)

    def test_copper_that_was_there_before_is_kept(self):
        _result, seen = self.run_peel(keep={'bbbb0001'})
        self.assertNotIn('bbbb0001', seen['uuids'])
        self.assertIn('aaaa0003', seen['uuids'])


if __name__ == '__main__':
    unittest.main()

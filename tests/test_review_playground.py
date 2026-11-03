"""The playground boundary: electronics data travels, tooling never does.

The derivation is exercised end-to-end on a real project by the operator (it
needs KiCad for the strip/3D/DRC steps); these tests pin the two laws that make
the playground safe to hand to another agent: only electronics files are copied,
and a leaked script is a refusal.
"""

import tempfile
import unittest
from pathlib import Path

from kicad_fusion.review import playground
from kicad_fusion.review.tasks import TaskStore


class PlaygroundBoundaryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.source = self.root / 'source'
        self.source.mkdir()
        (self.source / 'board.kicad_pcb').write_text('(kicad_pcb)')
        (self.source / 'board.kicad_sch').write_text('(kicad_sch)')
        (self.source / 'board.kicad_pro').write_text('{}')
        (self.source / 'fp-lib-table').write_text('')
        (self.source / 'models').mkdir()
        (self.source / 'models' / 'part.step').write_text('STEP')
        (self.source / 'tools').mkdir()
        (self.source / 'tools' / 'apply.py').write_text('print(1)')
        (self.source / 'build.log').write_text('log')

    def test_copy_electronics_carries_only_project_data(self):
        target = self.root / 'playground'
        copied = playground.copy_electronics(self.source, target)
        self.assertEqual(sorted(copied), [
            'board.kicad_pcb', 'board.kicad_pro', 'board.kicad_sch',
            'fp-lib-table', 'models/part.step'])
        self.assertTrue((target / 'board.kicad_pcb').is_file())
        self.assertFalse((target / 'tools' / 'apply.py').exists())
        self.assertFalse((target / 'build.log').exists())

    def test_scan_tooling_refuses_a_leaked_script(self):
        target = self.root / 'playground'
        playground.copy_electronics(self.source, target)
        self.assertEqual(playground.scan_tooling(target), [])
        (target / 'make_page.js').write_text('console.log(1)')
        self.assertEqual(playground.scan_tooling(target), ['make_page.js'])

    def test_project_entrypoints_requires_exactly_one_board(self):
        board, schematic, pro = playground.project_entrypoints(self.source)
        self.assertEqual(board.name, 'board.kicad_pcb')
        self.assertEqual(schematic.name, 'board.kicad_sch')
        self.assertEqual(pro.name, 'board.kicad_pro')
        (self.source / 'second.kicad_pcb').write_text('(kicad_pcb)')
        with self.assertRaisesRegex(ValueError, 'exactly one board'):
            playground.project_entrypoints(self.source)
        (self.source / 'second.kicad_pcb').unlink()
        (self.source / 'second.kicad_pro').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'exactly one .kicad_pro'):
            playground.project_entrypoints(self.source)

    def test_empty_findings_report_passes_task_validation(self):
        report = playground._findings_report('a' * 64, 'bare board')
        self.assertEqual(TaskStore.validate(report), report['review_id'])
        self.assertEqual(report['findings'], [])
        self.assertEqual(report['board_sha256'], 'a' * 64)

    def test_derive_requires_a_project_or_fusion(self):
        with self.assertRaisesRegex(ValueError, 'needs a --project or a --fusion'):
            playground.derive({'root': self.root / 'playground'})


if __name__ == '__main__':
    unittest.main()


class BoardProjectCopyTests(unittest.TestCase):
    def test_only_the_boards_own_project_files_travel(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'src'
            src.mkdir()
            for name in ('b.kicad_pcb', 'b.kicad_pro', 'stripped.kicad_pro', 'stripped.kicad_prl',
                         'fp-lib-table', 'b.kicad_sch'):
                (src / name).write_text('x', encoding='utf-8')
            dst = Path(tmp) / 'dst'
            copied = playground.copy_board_project(src / 'b.kicad_pcb', dst)
            self.assertEqual(sorted(copied), ['b.kicad_pcb', 'b.kicad_pro', 'b.kicad_sch', 'fp-lib-table'])
            self.assertFalse((dst / 'stripped.kicad_pro').exists())

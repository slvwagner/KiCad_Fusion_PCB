"""Contact-via stitching: sites side by side, the same choice as one at a time."""

import contextlib
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from kicad_fusion.autoroute import contact_via

BOARD = '(kicad_pcb (version 20240108) (generator "t"))'


class StitchTests(unittest.TestCase):
    """stitch() with the engine scripted: which site helps is decided by a table."""

    def run_stitch(self, helps, jobs, sites=8, max_vias=8, opens=3):
        """``helps``: site indexes whose via lowers the open count, in any order."""
        state = {'opens': opens, 'cluster_reads': [], 'running': 0, 'overlap': 0}
        lock = threading.Lock()
        site_rows = [{'x': float(i), 'y': 0.0, 'area_mm2': float(i), 'rank': 0, 'layer': 'B.Cu', 'island': i}
                     for i in range(sites)]

        def worker(op, *args):
            if op == 'contact-via-sites':
                return {'sites': site_rows}
            if op == 'add-via':
                current, trial, _net, x = args[0], args[1], args[2], args[3]
                Path(trial).parent.mkdir(parents=True, exist_ok=True)
                base = Path(current).read_text(encoding='utf-8')
                Path(trial).write_text(base + '\n;via %d' % int(x), encoding='utf-8')
                return {}
            raise AssertionError(op)

        def measure(board, drc_path):
            with lock:
                state['running'] += 1
                state['overlap'] = max(state['overlap'], state['running'])
            time.sleep(0.02)
            vias = [int(line.split()[-1]) for line in Path(board).read_text(encoding='utf-8').splitlines()
                    if line.startswith(';via')]
            with lock:
                state['running'] -= 1
            return {'unconnected': opens - sum(1 for v in vias if v in helps), 'non_silk': 0, 'drc_objects': 0}

        def clusters(board):
            state['cluster_reads'].append(Path(board).parent.name)
            return {'GND': 1}

        def copy(src, dst):
            Path(dst).mkdir(parents=True, exist_ok=True)
            for f in Path(src).glob('*.kicad_pcb'):
                (Path(dst) / f.name).write_text(f.read_text(encoding='utf-8'), encoding='utf-8')

        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            board = Path(tmp) / 'in' / 'b.kicad_pcb'
            board.parent.mkdir()
            board.write_text(BOARD, encoding='utf-8')
            for target, fake in (('kicad_fusion.autoroute.contact_via.boards._run_worker', worker),
                                 ('kicad_fusion.autoroute.contact_via._measure', measure),
                                 ('kicad_fusion.autoroute.contact_via.boards.net_clusters', clusters),
                                 ('kicad_fusion.review.playground.copy_electronics', copy)):
                stack.enter_context(mock.patch(target, side_effect=fake))
            stack.enter_context(mock.patch('kicad_fusion.autoroute.contact_via.campaign.project_rules',
                                           return_value={'via_diameter': 0.6, 'via_drill': 0.3, 'hole_to_hole': 0.25}))
            stack.enter_context(mock.patch('kicad_fusion.autoroute.contact_via.campaign.write_output',
                                           side_effect=lambda src, out: (Path(out).parent.mkdir(parents=True, exist_ok=True),
                                                                         Path(out).write_text(Path(src).read_text(encoding='utf-8'), encoding='utf-8'))))
            stack.enter_context(mock.patch('kicad_fusion.autoroute.contact_via.campaign.sha', return_value='sha'))
            code, report = contact_via.stitch.__wrapped__(board, Path(tmp) / 'w', Path(tmp) / 'o' / 'b.kicad_pcb',
                                                          net='GND', max_vias=max_vias, jobs=jobs)
            kept_text = Path(report['output']['path']).read_text(encoding='utf-8') if report.get('output') else ''
        vias = [int(line.split()[-1]) for line in kept_text.splitlines() if line.startswith(';via')]
        return code, report, vias, state

    def test_side_by_side_keeps_exactly_what_one_at_a_time_keeps(self):
        for helps in ({5}, {2, 6}, {0, 7}, set(), {1, 2, 3}):
            one = self.run_stitch(helps, jobs=1)
            four = self.run_stitch(helps, jobs=4)
            self.assertEqual(one[2], four[2], helps)                     # the same vias, in the same order
            self.assertEqual((one[0], one[1]['verdict'], one[1]['kept_vias']),
                             (four[0], four[1]['verdict'], four[1]['kept_vias']), helps)

    def test_the_first_helping_site_in_site_order_wins_within_a_batch(self):
        _code, report, vias, _state = self.run_stitch({3, 1}, jobs=4, max_vias=1)
        self.assertEqual(vias, [1])

    def test_sites_really_run_side_by_side(self):
        _code, _report, _vias, state = self.run_stitch(set(), jobs=4)
        self.assertGreater(state['overlap'], 1)
        _code, _report, _vias, state = self.run_stitch(set(), jobs=1)
        self.assertEqual(state['overlap'], 1)

    def test_the_starting_board_is_read_once_per_round_not_once_per_site(self):
        _code, report, _vias, state = self.run_stitch(set(), jobs=4, sites=8)
        self.assertEqual(len(report['attempts']), 8)
        self.assertEqual(state['cluster_reads'].count('input'), 1)


if __name__ == '__main__':
    unittest.main()

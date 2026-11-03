"""Library telemetry writes outbox events the event log accepts, or nothing at all."""

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kicad_fusion import telemetry

REPO = Path(__file__).resolve().parents[1]


def _eventlog():
    import sys
    if str(REPO / 'tools') not in sys.path:
        sys.path.insert(0, str(REPO / 'tools'))      # eventlog imports eventlog_metadata
    try:
        spec = importlib.util.spec_from_file_location('eventlog_under_test', REPO / 'tools' / 'eventlog.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except ImportError:
        return None


class TelemetryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        patcher = mock.patch.dict(os.environ, {'KFR_EVENT_HOME': str(self.home),
                                               'MOTION_EVENT_RUN_ID': 'run-test'})
        patcher.start()
        self.addCleanup(patcher.stop)

    def events(self):
        return [json.loads(p.read_text(encoding='utf-8'))
                for p in sorted((self.home / 'pending').glob('*.json'))] \
            if (self.home / 'pending').is_dir() else []

    def test_unconfigured_log_records_nothing(self):
        with telemetry.span('x'):
            pass
        telemetry.checkpoint('b', 3, True, 'a' * 64)
        self.assertEqual(self.events(), [])

    def test_pass_span_and_checkpoint_are_valid_events(self):
        (self.home / 'mysql.json').write_text('{}', encoding='utf-8')
        board = self.home / 'b.kicad_pcb'
        board.write_text('(kicad_pcb)', encoding='utf-8')

        @telemetry.routing_pass('autoroute.test_pass')
        def fake(board_path, work, out):
            return 5, {'baseline': {'unconnected': 4, 'non_silk': 0},
                       'final': {'unconnected': 1, 'non_silk': 0}, 'kept_links': 3,
                       'links': [{'tries': [1, 2]}, {'tries': [3]}],
                       'verdict': 'improved', 'output': {'sha256': 'b' * 64}}

        code, report = fake(board, None, None)
        self.assertEqual((code, report['verdict']), (5, 'improved'))   # result unchanged
        events = self.events()
        kinds = sorted(e['kind'] for e in events)
        self.assertEqual(kinds, ['event', 'span.end', 'span.start'])
        end = next(e for e in events if e['kind'] == 'span.end')
        self.assertEqual(end['measurements']['routing.joins_closed']['value'], 3)
        self.assertEqual(end['measurements']['routing.attempts']['value'], 3)
        point = next(e for e in events if e['kind'] == 'event')
        self.assertEqual(point['name'], 'checkpoint.verified')
        self.assertTrue(point['attributes']['gate_passed'])
        self.assertEqual(point['measurements']['board.remaining_joins']['value'], 1)
        eventlog = _eventlog()
        if eventlog is None:
            self.skipTest('event-log driver not installed')
        for event in events:
            eventlog.validate(event)     # the log's own contract, not a copy of it


if __name__ == '__main__':
    unittest.main()

"""Engineering-event telemetry from library code, through the event log's outbox.

``tools/eventlog.py`` owns the database, the viewer and the KPIs (session
time, process coverage, operation p95, ``joins_per_wall_hour`` from verified
checkpoints).  Library code must not need its database driver, so it writes
events into the log's durable outbox (``<home>/pending/<sha256(id)>.json``,
the format ``eventlog.queue_event`` writes) and ``python tools/eventlog.py
flush`` -- or the running service -- delivers them.  When the log is not
configured (no ``<home>/mysql.json``) every call is a no-op: telemetry never
changes a result or fails a run.

What is recorded follows the sibling project's measurement contract
(``vendor/PROVENANCE.md``): every tool pass is a ``process`` span with its
input hash and settings; outcomes are explicit measurements with units; an
accepted, gated board state is a ``checkpoint.verified`` event carrying
``board.remaining_joins`` -- the only progress the log turns into a rate.
"""

import hashlib
import re
import json
import os
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def home():
    return Path(os.environ.get('KFR_EVENT_HOME') or os.environ.get('MOTION_EVENT_HOME')
                or REPO / '.tools' / 'engineering-events')


def enabled():
    return (home() / 'mysql.json').is_file()


def run_id():
    explicit = os.environ.get('KFR_EVENT_RUN_ID') or os.environ.get('MOTION_EVENT_RUN_ID')
    if explicit:
        return explicit
    active = home() / 'active.json'
    if active.is_file():
        try:
            return json.loads(active.read_text(encoding='utf-8'))['run_id']
        except (ValueError, KeyError):
            pass
    return 'unassigned'


def _now():
    return datetime.now(timezone.utc).isoformat()


def _write(event):
    """Queue one event; silently skip when the log is not configured."""
    if not enabled():
        return event
    raw = json.dumps(event, allow_nan=False, sort_keys=True, separators=(',', ':'))
    folder = home() / 'pending'
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (hashlib.sha256(event['id'].encode()).hexdigest() + '.json')
    temporary = folder / (str(uuid.uuid4()) + '.tmp')
    temporary.write_text(raw, encoding='utf-8')
    temporary.replace(target)
    return event


def measurement(value, unit, kind='gauge'):
    return {'value': float(value), 'unit': unit, 'kind': kind}


def emit(name, attributes=None, measurements=None):
    return _write({'id': str(uuid.uuid4()), 'run_id': run_id(), 'kind': 'event', 'name': name,
                   'at': _now(), 'schema_version': 1, 'attributes': attributes or {},
                   'measurements': measurements or {}})


@contextmanager
def span(name, category='process', attributes=None):
    """Time a block as a span; the yielded dict collects end attributes/measurements.

    ``result['status']`` may be set to ``failed``/``rejected``; an exception
    ends the span ``failed`` and propagates unchanged.
    """
    span_id = str(uuid.uuid4())
    started = time.perf_counter()
    _write({'id': str(uuid.uuid4()), 'run_id': run_id(), 'kind': 'span.start', 'name': name,
            'at': _now(), 'schema_version': 1, 'span_id': span_id, 'category': category,
            'attributes': dict(attributes or {}, is_process=category == 'process'),
            'measurements': {}})
    result = {'status': 'ok', 'attributes': {}, 'measurements': {}}
    try:
        yield result
    except BaseException:
        result['status'] = 'failed'
        raise
    finally:
        _write({'id': str(uuid.uuid4()), 'run_id': run_id(), 'kind': 'span.end', 'name': name,
                'at': _now(), 'schema_version': 1, 'span_id': span_id,
                'status': result['status'], 'elapsed_seconds': time.perf_counter() - started,
                'attributes': result['attributes'], 'measurements': result['measurements']})


def checkpoint(design, remaining_joins, gate_passed, board_sha256, **measurements):
    """A verified board state: the log's progress KPI reads ``board.remaining_joins``."""
    values = {'board.remaining_joins': measurement(remaining_joins, 'count')}
    for key, value in measurements.items():
        if value is not None:
            values[key.replace('__', '.')] = value if isinstance(value, dict) \
                else measurement(value, 'count')
    return emit('checkpoint.verified',
                {'design': design, 'gate_passed': bool(gate_passed), 'board_sha256': board_sha256},
                values)


def _attempt_count(report):
    """Router attempts in a pass report, whatever its shape (links/tries/attempts)."""
    if 'links' in report:
        return sum(len(link.get('tries') or [link]) for link in report['links'])
    if 'attempts' in report:
        return len(report['attempts'])
    if 'stages' in report:
        return len(report['stages'])
    return 1


def routing_pass(name):
    """Decorate ``fn(board, work, out, ...) -> (code, report)`` with a span + KPIs.

    Measured per pass: opens before/after (``board.remaining_joins``), the
    joins it closed, non-silk DRC after, attempts and accepted steps, and --
    when the pass wrote a board -- a ``checkpoint.verified`` on that board.
    The pass result is returned unchanged.
    """
    def wrap(fn):
        def inner(board_path, work, out_board, *args, **kwargs):
            board_path = Path(board_path)
            attributes = {'tool': name, 'design': board_path.stem,
                          'input_sha256': hashlib.sha256(board_path.read_bytes()).hexdigest()}
            with span(name, 'process', attributes) as result:
                code, report = fn(board_path, work, out_board, *args, **kwargs)
                before = (report.get('baseline') or {}).get('unconnected')
                after = (report.get('final') or report.get('candidate') or {}).get('unconnected')
                if after is None and 'unconnected' in report:
                    after = report['unconnected']
                non_silk = (report.get('final') or report.get('candidate') or {}).get('non_silk')
                kept = report.get('kept_links', report.get('kept_vias'))
                result['attributes'].update(verdict=report.get('verdict'), exit_code=code)
                values = {'routing.attempts': measurement(_attempt_count(report), 'count', 'increment')}
                if kept is not None:
                    values['routing.accepted_steps'] = measurement(kept, 'count', 'increment')
                if before is not None:
                    values['board.remaining_joins_before'] = measurement(before, 'count')
                if after is not None:
                    values['board.remaining_joins_after'] = measurement(after, 'count')
                if before is not None and after is not None:
                    values['routing.joins_closed'] = measurement(max(0, before - after), 'count',
                                                                 'increment')
                if non_silk is not None:
                    values['drc.non_silk_after'] = measurement(non_silk, 'count')
                result['measurements'] = values
                output = report.get('output')
                if not output:
                    result['status'] = 'rejected' if code else 'ok'
                elif after is not None:
                    checkpoint(board_path.stem, after, True, output.get('sha256'),
                               drc__non_silk=non_silk)
            return code, report
        inner.__name__, inner.__doc__ = fn.__name__, fn.__doc__
        inner.__wrapped__ = fn
        return inner
    return wrap


_REPORTS = ('campaign.json', 'staged.json', 'stitch.json', 'links.json', 'pns.json', 'ripup.json',
            'shorten.json', 'loops.json')


def _at(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def backfill_routing(routing_dir, session_name, design):
    """Import one finished routing session from its evidence, as an *imported* run.

    Each pass directory under ``routing_dir`` holding a pass report becomes a
    ``process`` span from the directory's creation time to the report's last
    write, with the report's own measured opens and verdict; each pass that
    wrote a board becomes a ``checkpoint.verified`` at that time.  Times are
    file-system times, flagged ``source: imported_from_evidence`` -- nothing
    is estimated, and passes without a report are not invented.  Returns the
    number of events queued (0 when the log is not configured).
    """
    if not enabled():
        return 0
    rows = []
    for folder in sorted(Path(routing_dir).iterdir()):
        report_path = next((folder / name for name in _REPORTS if (folder / name).is_file()), None)
        if report_path is None:
            continue
        report = json.loads(report_path.read_text(encoding='utf-8'))
        rows.append((folder.stat().st_ctime, report_path.stat().st_mtime, folder.name, report_path, report))
    if not rows:
        return 0
    rows.sort()
    rid = str(uuid.uuid4())
    common = {'source': 'imported_from_evidence', 'evidence_root': str(Path(routing_dir))}
    events = [{'id': str(uuid.uuid4()), 'run_id': rid, 'kind': 'run.start', 'name': session_name,
               'at': _at(rows[0][0]), 'schema_version': 1,
               'attributes': dict(common, actor='ai', design=design), 'measurements': {}}]
    for began, ended, name, report_path, report in rows:
        span_id = str(uuid.uuid4())
        before = (report.get('baseline') or {}).get('unconnected')
        final = report.get('final') or report.get('candidate') or {}
        after = final.get('unconnected', report.get('unconnected'))
        attrs = dict(common, tool=name, report=report_path.name, verdict=report.get('verdict'),
                     is_process=True)
        values = {'routing.attempts': measurement(_attempt_count(report), 'count', 'increment')}
        if before is not None and after is not None:
            values.update({'board.remaining_joins_before': measurement(before, 'count'),
                           'board.remaining_joins_after': measurement(after, 'count'),
                           'routing.joins_closed': measurement(max(0, before - after), 'count',
                                                               'increment')})
        events.append({'id': str(uuid.uuid4()), 'run_id': rid, 'kind': 'span.start',
                       'name': 'autoroute.' + re.sub(r'-\d+$', '', name), 'at': _at(began),
                       'schema_version': 1, 'span_id': span_id, 'category': 'process',
                       'attributes': attrs, 'measurements': {}})
        events.append({'id': str(uuid.uuid4()), 'run_id': rid, 'kind': 'span.end',
                       'name': 'autoroute.' + re.sub(r'-\d+$', '', name), 'at': _at(ended),
                       'schema_version': 1, 'span_id': span_id,
                       'status': 'ok' if report.get('output') else 'rejected',
                       'elapsed_seconds': max(0.0, ended - began), 'attributes': {},
                       'measurements': values})
        if report.get('output') and after is not None:
            events.append({'id': str(uuid.uuid4()), 'run_id': rid, 'kind': 'event',
                           'name': 'checkpoint.verified', 'at': _at(ended), 'schema_version': 1,
                           'attributes': dict(common, design=design, gate_passed=True,
                                              board_sha256=report['output'].get('sha256')),
                           'measurements': {'board.remaining_joins': measurement(after, 'count'),
                                            'drc.non_silk': measurement(final.get('non_silk', 0),
                                                                        'count')}})
    events.append({'id': str(uuid.uuid4()), 'run_id': rid, 'kind': 'run.end', 'name': 'session',
                   'at': _at(rows[-1][1]), 'schema_version': 1, 'status': 'ok',
                   'attributes': {}, 'measurements': {}})
    for event in events:
        _write(event)
    return len(events)


def main(argv=None):
    import sys
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 2 or argv[0] != 'backfill':
        print('usage: python -m kicad_fusion.telemetry backfill <routing_dir> '
              '--name <session> --design <design>', file=sys.stderr)
        return 2
    name = argv[argv.index('--name') + 1] if '--name' in argv else 'imported routing session'
    design = argv[argv.index('--design') + 1] if '--design' in argv else Path(argv[1]).parent.name
    print(json.dumps({'queued_events': backfill_routing(argv[1], name, design)}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

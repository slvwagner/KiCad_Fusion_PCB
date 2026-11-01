"""Persistent work ledger for AI-assisted findings; append-only evidence.

Ported from the predecessor repository's finding-work tooling
(vendor/PROVENANCE.md). Measured 2026-11-01: the source project's one-hour
work cap (``LIMIT=3600``) was THAT project's reviewer's own instruction,
scoped to their own batch — it binds here only if the user sets one. The
port therefore carries the LEDGER only: per-finding timers, outcome notes,
next steps, evidence and the append-only event outbox — with NO automatic
stop. A budget bound exists only where a caller passes ``budget_seconds``
explicitly; ``None`` (the default) is an unbounded ledger: a long interval
accumulates and nothing refuses it.

Laws kept from the source because they are ledger integrity, not policy:
one active work interval per review; a shared interval counts fully toward
every member finding while allocated effort divides it equally; stopping an
interval requires an outcome note; recording an outcome requires the timer
closed plus reason, next step and evidence; prior unmeasured time stays
'unknown' — no time is ever invented; an open interval stays visible in the
report, and the frozen-measurements contract refuses a report with an open
timer. The task store is consulted read-only before a timer starts: a
stale review (superseded on the successor chain), an ignored finding, a
resolved finding and a finding not owned by AI are all refused. The
source's hardcoded ``routing_detour`` exclusion was its reviewer's scope
instruction — here it is configuration (``excluded_kinds``), not a law.
"""
import argparse
import datetime
import json
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

OUTCOME_STATES = ('completed', 'improved_open', 'not_completed', 'blocked', 'pending')


def utc(value=None):
    return datetime.datetime.fromtimestamp(
        time.time() if value is None else value, datetime.timezone.utc).isoformat()


def _read_uri(path):
    return path.resolve().as_uri() + '?mode=ro'


class FindingWorkError(ValueError):
    """A refusal the ledger records for a reason the caller must fix."""


class WorkStore:
    def __init__(self, path, tasks, *, clock=time.time):
        self.path = Path(path)
        self.tasks = Path(tasks)
        self.clock = clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as c:
            c.executescript(
                '''CREATE TABLE IF NOT EXISTS budgets(review_id TEXT,finding TEXT,seconds REAL NOT NULL DEFAULT 0,allocated REAL NOT NULL DEFAULT 0,status TEXT NOT NULL DEFAULT 'pending',reason TEXT NOT NULL DEFAULT '',next_step TEXT NOT NULL DEFAULT '',evidence TEXT NOT NULL DEFAULT '[]',budget_seconds REAL,PRIMARY KEY(review_id,finding));
CREATE TABLE IF NOT EXISTS intervals(id TEXT PRIMARY KEY,review TEXT,board TEXT,run TEXT,name TEXT,started REAL,ended REAL,started_at_utc TEXT,ended_at_utc TEXT,members TEXT,reason TEXT,budget_seconds REAL);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_review ON intervals(review) WHERE ended IS NULL;
CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY,review TEXT,event TEXT,delivered INTEGER NOT NULL DEFAULT 0);''')

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def validate_report(report):
        """The frozen-measurements contract (their finding_work_report):
        no open timer may reach a published report; every timed finding
        needs outcome, next step and evidence; remaining_seconds and the
        allocated-effort total must agree with the ledger."""
        if report.get('schema_version') != 1:
            raise ValueError('Expected a schema_version 1 finding-work report')
        ids = set()
        for r in report['findings']:
            if r['finding'] in ids:
                raise ValueError('Duplicate timed finding')
            ids.add(r['finding'])
            for key in ('seconds', 'allocated'):
                value = r[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) \
                        or value != value or value < 0:
                    raise ValueError('Invalid measured time')
            if r['status'] not in OUTCOME_STATES:
                raise ValueError('Invalid timed outcome')
            for key in ('reason', 'next_step'):
                if not isinstance(r[key], str) or not r[key].strip():
                    raise ValueError('Every timed finding needs an outcome, next step and evidence')
            if not r['evidence']:
                raise ValueError('Every timed finding needs evidence')
            if r['budget_seconds'] is not None:
                expect = max(0.0, r['budget_seconds'] - r['seconds'])
                if abs(r['remaining_seconds'] - expect) > 1e-6:
                    raise ValueError('Inconsistent finding budget')
            elif r['remaining_seconds'] is not None:
                raise ValueError('remaining_seconds set without a budget')
        if any(r['ended'] is None for r in report['intervals']):
            raise ValueError('Close finding timers before publishing frozen measurements')
        expect = sum(r['allocated'] for r in report['findings'])
        if abs(report['allocated_effort_seconds'] - expect) > 1e-5:
            raise ValueError('Inconsistent allocated effort')

    def queue(self, c, run, name, review, **fields):
        event = dict(id=str(uuid.uuid4()), run_id=run, name=name, at=utc(self.clock()),
                     review=review, **fields)
        c.execute('INSERT INTO outbox(id,review,event) VALUES (?,?,?)',
                  (event['id'], review, json.dumps(event)))
        return event

    def assigned(self, review, finding_ids, *, excluded_kinds=()):
        """Read-only check against the review task store: the findings must
        be actively assigned to AI on the CURRENT review. Writes nothing."""
        if not finding_ids or len(finding_ids) != len(set(finding_ids)):
            raise FindingWorkError('Select distinct findings')
        with closing(sqlite3.connect(_read_uri(self.tasks), uri=True)) as c:
            c.row_factory = sqlite3.Row
            if c.execute('SELECT 1 FROM review_successors WHERE previous_review=?',
                         (review,)).fetchone():
                raise FindingWorkError('Stale review; work belongs to the current review')
            row = c.execute('SELECT board_sha256 FROM reviews WHERE id=?', (review,)).fetchone()
            if row is None:
                raise FindingWorkError('Unknown review')
            for fid in finding_ids:
                t = c.execute(
                    'SELECT f.data AS data, a.owner AS owner, d.disposition AS disposition'
                    ' FROM findings f'
                    ' LEFT JOIN assignments a USING(review_id,finding_id)'
                    ' LEFT JOIN finding_dispositions d USING(review_id,finding_id)'
                    ' WHERE f.review_id=? AND f.finding_id=?', (review, fid)).fetchone()
                if t is None or t['owner'] != 'ai':
                    raise FindingWorkError('Finding is not assigned to AI: ' + fid)
                if t['disposition'] == 'ignored':
                    raise FindingWorkError('Ignored finding: ' + fid)
                data = json.loads(t['data'])
                if data.get('status') == 'resolved':
                    raise FindingWorkError('Resolved finding: ' + fid)
                if data.get('kind') in excluded_kinds:
                    raise FindingWorkError('Finding kind excluded from work scope: ' + fid)
            return row['board_sha256']

    def start(self, review, finding_ids, run, name, *, budget_seconds=None,
              excluded_kinds=()):
        """Open one work interval. One per review at a time; the member
        findings must be AI-assigned and active. No cap by default."""
        board = self.assigned(review, finding_ids, excluded_kinds=excluded_kinds)
        now = self.clock()
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT 1 FROM intervals WHERE review=? AND ended IS NULL',
                         (review,)).fetchone():
                raise FindingWorkError('Stop or recover the existing work interval first')
            for fid in finding_ids:
                c.execute('INSERT OR IGNORE INTO budgets(review_id,finding,budget_seconds)'
                          ' VALUES (?,?,?)', (review, fid, budget_seconds))
            group = str(uuid.uuid4())
            c.execute('INSERT INTO intervals'
                      ' VALUES (?,?,?,?,?,?,NULL,?,NULL,?,NULL,?)',
                      (group, review, board, run, name, now, utc(now),
                       json.dumps(list(finding_ids)), budget_seconds))
            self.queue(c, run, name, review, kind='span.start', span_id=group,
                       attributes=dict(actor='ai', finding_ids=list(finding_ids),
                                       shared=len(finding_ids) > 1,
                                       budget_seconds=budget_seconds))
            return dict(group=group, findings=list(finding_ids), review=review,
                        board_sha256=board, budget_seconds=budget_seconds)

    def remaining(self, group):
        """(remaining, interval) for an open interval; remaining is None
        when the interval carries no declared budget — the ledger counts,
        it does not stop."""
        with self.db() as c:
            row = c.execute('SELECT * FROM intervals WHERE id=?', (group,)).fetchone()
        if row is None or row['ended'] is not None:
            raise FindingWorkError('Work interval is not active')
        now = self.clock()
        if now < row['started']:
            raise FindingWorkError('Clock moved backwards; investigate before charging time')
        if row['budget_seconds'] is None:
            return None, dict(row)
        return max(0.0, row['budget_seconds'] - (now - row['started'])), dict(row)

    def stop(self, group, reason):
        """Close an interval and charge it. No cap: an interval may run any
        length; the seconds are recorded and that is the whole enforcement."""
        if not reason or not reason.strip():
            raise FindingWorkError('Work interval needs an outcome note')
        _unbudgeted, row = self.remaining(group)
        now = self.clock()
        elapsed = now - row['started']
        finding_ids = json.loads(row['members'])
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if not c.execute('UPDATE intervals SET ended=?,ended_at_utc=?,reason=?'
                             ' WHERE id=? AND ended IS NULL',
                             (now, utc(now), reason, group)).rowcount:
                raise FindingWorkError('Interval already stopped')
            self.queue(c, row['run'], row['name'], row['review'], kind='span.end',
                       span_id=group, elapsed_seconds=elapsed, reason=reason,
                       attributes=dict(actor='ai', finding_ids=finding_ids,
                                       shared=len(finding_ids) > 1,
                                       duration_clock='UTC wall clock across calls'))
            cap = row['budget_seconds']
            for fid in finding_ids:
                c.execute('UPDATE budgets SET seconds=seconds+?, allocated=allocated+?'
                          ' WHERE review_id=? AND finding=?',
                          (elapsed, elapsed / len(finding_ids), row['review'], fid))
                budget = c.execute('SELECT seconds FROM budgets WHERE review_id=? AND finding=?',
                                   (row['review'], fid)).fetchone()
                self.queue(c, row['run'], 'finding.work.' + fid, row['review'],
                           kind='finding.work',
                           measurement='finding.total_seconds', value=budget['seconds'],
                           attributes=dict(actor='ai', finding_id=fid,
                                           review_id=row['review'],
                                           board_sha256=row['board'],
                                           interval_id=group,
                                           shared=len(finding_ids) > 1, reason=reason),
                           remaining_seconds=None if cap is None else max(0.0, cap - budget['seconds']))
        return dict(group=group, elapsed_seconds=elapsed, shared_findings=len(finding_ids),
                    remaining_seconds=None if cap is None else max(0.0, cap - elapsed))

    def outcome(self, review, fid, run, status, reason, next_step, evidence):
        if status not in OUTCOME_STATES:
            raise FindingWorkError('Invalid outcome')
        if not reason.strip() or not next_step.strip() or not evidence:
            raise FindingWorkError('Outcome requires reason, next step and evidence')
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            budget = c.execute('SELECT seconds FROM budgets WHERE review_id=? AND finding=?',
                               (review, fid)).fetchone()
            if budget is None:
                raise FindingWorkError('No timed work exists for this finding')
            for r in c.execute('SELECT members FROM intervals WHERE review=? AND ended IS NULL',
                               (review,)).fetchall():
                if fid in json.loads(r['members']):
                    raise FindingWorkError('Stop the finding timer before recording an outcome')
            c.execute('UPDATE budgets SET status=?,reason=?,next_step=?,evidence=?'
                      ' WHERE review_id=? AND finding=?',
                      (status, reason, next_step, json.dumps(list(evidence)), review, fid))
            self.queue(c, run, 'finding.outcome.' + fid, review,
                       attributes=dict(actor='ai', finding_id=fid, outcome=status,
                                       reason=reason, next_step=next_step,
                                       evidence=list(evidence),
                                       total_seconds=budget['seconds']))

    def report(self, review, *, budget_seconds_default=None):
        """The measurements for one review's ledger. Open intervals are
        listed honestly; a report passes validate_report() only when none
        are open, and remains unpublishable until then."""
        with self.db() as c:
            rows = [dict(r) for r in c.execute(
                'SELECT * FROM budgets WHERE review_id=? ORDER BY finding', (review,))]
            intervals = [dict(r) for r in c.execute(
                'SELECT * FROM intervals WHERE review=? ORDER BY started', (review,))]
            pending = c.execute('SELECT count(*) FROM outbox WHERE delivered=0').fetchone()[0]
        for r in rows:
            r['evidence'] = json.loads(r['evidence'])
            cap = r['budget_seconds'] if r['budget_seconds'] is not None else budget_seconds_default
            r['budget_seconds'] = cap
            r['remaining_seconds'] = None if cap is None else max(0.0, cap - r['seconds'])
        return dict(schema_version=1, review=review,
                    limit_seconds=budget_seconds_default,
                    findings=rows, intervals=intervals, pending_outbox_events=pending,
                    open_intervals=[r['id'] for r in intervals if r['ended'] is None],
                    prior_unmeasured_time='unknown',
                    allocated_effort_seconds=sum(d['allocated'] for d in rows),
                    interpretation='Shared intervals count fully toward each member budget. '
                                   'Allocated effort divides each shared interval equally; sum '
                                   'that measure, not active seconds. Open intervals remain '
                                   'explicit; no time is invented. Without a declared budget the '
                                   'ledger counts and nothing stops.')

    def flush(self, sink, *, review=None):
        """Deliver each queued event once, marking the rows; a failed sink
        leaves the outbox durably queued for a retry of the same ids."""
        with self.db() as c:
            if review:
                rows = c.execute('SELECT id,review,event FROM outbox'
                                 ' WHERE delivered=0 AND review=? ORDER BY rowid',
                                 (review,)).fetchall()
            else:
                rows = c.execute('SELECT id,review,event FROM outbox'
                                 ' WHERE delivered=0 ORDER BY rowid').fetchall()
        for row in rows:
            sink(json.loads(row['event']))
        if rows:
            with self.db() as c:
                c.execute('BEGIN IMMEDIATE')
                c.executemany('UPDATE outbox SET delivered=1 WHERE id=?',
                              [(row['id'],) for row in rows])
        return len(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--tasks', type=Path, required=True,
                        help='the review task store (consulted read-only)')
    parser.add_argument('--review')
    parser.add_argument('--run-id')
    parser.add_argument('--finding', action='append')
    parser.add_argument('--name')
    parser.add_argument('--budget-seconds', type=float, default=None,
                        help='a cap the USER declared for this work; default None = unbounded')
    parser.add_argument('--excluded-kind', action='append', default=[],
                        help='finding kinds outside the authorized work scope')
    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('start')
    a = sub.add_parser('stop'); a.add_argument('group'); a.add_argument('--reason', required=True)
    a = sub.add_parser('remaining'); a.add_argument('group')
    a = sub.add_parser('outcome')
    a.add_argument('finding')
    a.add_argument('--status', required=True, choices=OUTCOME_STATES)
    a.add_argument('--reason', required=True)
    a.add_argument('--next-step', required=True)
    a.add_argument('--evidence', action='append', required=True)
    a = sub.add_parser('report')
    a = sub.add_parser('flush')

    args = parser.parse_args(argv)
    store = WorkStore(args.db, args.tasks)
    if args.cmd == 'start':
        if args.review is None or not args.finding or not args.name or args.run_id is None:
            parser.error('start needs --review, --finding, --name and --run-id')
        return store.start(args.review, args.finding, args.run_id, args.name,
                           budget_seconds=args.budget_seconds,
                           excluded_kinds=set(args.excluded_kind or ()))
    if args.cmd == 'remaining':
        left, row = store.remaining(args.group)
        return dict(remaining_seconds=left,
                    deadline=None if left is None else utc(row['started'] + left))
    if args.cmd == 'stop':
        return store.stop(args.group, args.reason)
    if args.cmd == 'outcome':
        if args.review is None or args.run_id is None:
            parser.error('outcome needs --review and --run-id')
        store.outcome(args.review, args.finding, args.run_id, args.status,
                      args.reason, args.next_step, args.evidence)
        return {'recorded': args.finding}
    if args.cmd == 'report':
        if args.review is None:
            parser.error('report needs --review')
        return store.report(args.review,
                            budget_seconds_default=args.budget_seconds)
    if args.cmd == 'flush':
        return {'delivered': store.flush(review=args.review, sink=lambda event: None)}
    parser.error('unreachable')


if __name__ == '__main__':
    print(json.dumps(main(), indent=2))
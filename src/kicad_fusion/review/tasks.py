"""Local, revision-bound review assignments. No CAD execution or release approval.

Ported from the predecessor repository's review tooling (``vendor/PROVENANCE.md``).
Generalized: the database path is a required constructor argument (no baked-in
default location); the HTTP entry points that paired with the source module live
in ``server.py`` here.
"""
from pathlib import Path
import datetime, hashlib, json, re, sqlite3, uuid
from contextlib import contextmanager

OWNERS = {'unassigned', 'user', 'ai'}
DISPOSITIONS = {'active', 'ignored'}


def review_id(report):
    data = {k: v for k, v in report.items() if k != 'review_id'}
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


class Conflict(ValueError):
    def __init__(self, current):
        super().__init__('Review state changed in another view; reload before saving.')
        self.current = current


class TaskStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS reviews(id TEXT PRIMARY KEY,board_sha256 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS findings(review_id TEXT,finding_id TEXT,data TEXT NOT NULL,PRIMARY KEY(review_id,finding_id));
CREATE TABLE IF NOT EXISTS assignments(review_id TEXT,finding_id TEXT,owner TEXT NOT NULL,revision INTEGER NOT NULL,updated_at TEXT NOT NULL,PRIMARY KEY(review_id,finding_id));
CREATE TABLE IF NOT EXISTS assignment_events(id INTEGER PRIMARY KEY,review_id TEXT,finding_id TEXT,owner TEXT,revision INTEGER,updated_at TEXT);
CREATE TABLE IF NOT EXISTS finding_dispositions(review_id TEXT,finding_id TEXT,disposition TEXT NOT NULL,revision INTEGER NOT NULL,updated_at TEXT NOT NULL,PRIMARY KEY(review_id,finding_id));
CREATE TABLE IF NOT EXISTS disposition_events(id INTEGER PRIMARY KEY,review_id TEXT,finding_id TEXT,disposition TEXT,revision INTEGER,updated_at TEXT,message TEXT,batch_id TEXT);
CREATE TABLE IF NOT EXISTS finding_instructions(review_id TEXT,finding_id TEXT,message TEXT NOT NULL,revision INTEGER NOT NULL,updated_at TEXT NOT NULL,batch_id TEXT NOT NULL,needs_review INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(review_id,finding_id));
CREATE TABLE IF NOT EXISTS instruction_events(id INTEGER PRIMARY KEY,review_id TEXT,finding_id TEXT,message TEXT NOT NULL,revision INTEGER NOT NULL,updated_at TEXT NOT NULL,batch_id TEXT NOT NULL,needs_review INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS review_successors(previous_review TEXT PRIMARY KEY,current_review TEXT NOT NULL,history TEXT NOT NULL,created_at TEXT NOT NULL);''')
            # Additive migration: preserve older decisions without inventing reasons.
            db.execute('BEGIN IMMEDIATE')
            for table in ('finding_dispositions', 'disposition_events'):
                columns = {r['name'] for r in db.execute('PRAGMA table_info(' + table + ')')}
                for name in ('message', 'batch_id'):
                    if name not in columns:
                        db.execute('ALTER TABLE ' + table + ' ADD COLUMN ' + name + " TEXT NOT NULL DEFAULT ''")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def validate(report):
        key = report.get('review_id')
        board = report.get('board_sha256')
        if report.get('reconstructed_from_store'):
            # TaskStore.reconstruct() returns the store's own carried bytes;
            # the original page that produced them is not re-readable, so the
            # self-hash can no longer be recomputed. Identity is the stored
            # review id, whose rows were validated when first registered.
            if not isinstance(key, str) or not re.fullmatch('[0-9a-f]{64}', key) \
                    or not isinstance(board, str) or not re.fullmatch('[0-9a-f]{64}', board):
                raise ValueError('Invalid review fingerprint')
            return key
        if not isinstance(key, str) or not re.fullmatch('[0-9a-f]{64}', key) or key != review_id(report):
            raise ValueError('Invalid review fingerprint')
        if not isinstance(board, str) or not re.fullmatch('[0-9a-f]{64}', board):
            raise ValueError('Invalid board fingerprint')
        ids = [f['id'] for f in report['findings']]
        if len(ids) != len(set(ids)) or any(not isinstance(i, str) or not 1 <= len(i) <= 180 for i in ids):
            raise ValueError('Invalid finding identifiers')
        return key

    def register(self, report):
        key = self.validate(report)
        board = report['board_sha256']
        with self.connect() as db:
            db.execute('INSERT OR IGNORE INTO reviews VALUES (?,?)', (key, board))
            for f in report['findings']:
                # stable_key rides: transfer.identity prefers it, so the
                # carried subset must keep it or a reconstructed generation
                # loses its pairing against a report that names one.
                data = {k: f.get(k) for k in ('id', 'title', 'kind', 'severity', 'status', 'references', 'side', 'score', 'stable_key')}
                # Upsert, not IGNORE: an older register that carried less
                # must not orphan the pairing fields forever -- the review
                # id binds the content, so a re-register is the same truth.
                db.execute('INSERT INTO findings VALUES (?,?,?) ON CONFLICT(review_id, finding_id) DO UPDATE SET data=excluded.data', (key, f['id'], json.dumps(data)))
        return key

    def carry_unchanged_owners(self, previous, current):
        """Carry review choices only for identical findings on the exact same board."""
        if previous['board_sha256'] != current['board_sha256']:
            return 0
        self.register(previous)
        self.register(current)
        old = {f['id']: f for f in previous['findings']}
        same = {f['id'] for f in current['findings'] if old.get(f['id']) == f}
        count = 0
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            for row in db.execute('SELECT * FROM assignments WHERE review_id=?', (previous['review_id'],)).fetchall():
                if row['finding_id'] not in same:
                    continue
                cur = db.execute('INSERT OR IGNORE INTO assignments VALUES (?,?,?,?,?)',
                                 (current['review_id'], row['finding_id'], row['owner'], row['revision'], row['updated_at']))
                count += cur.rowcount
            for row in db.execute('SELECT * FROM finding_dispositions WHERE review_id=?', (previous['review_id'],)).fetchall():
                if row['finding_id'] in same:
                    db.execute('INSERT OR IGNORE INTO finding_dispositions VALUES (?,?,?,?,?,?,?)',
                               (current['review_id'], row['finding_id'], row['disposition'], row['revision'], row['updated_at'], row['message'], row['batch_id']))
            for row in db.execute('SELECT * FROM finding_instructions WHERE review_id=?', (previous['review_id'],)).fetchall():
                if row['finding_id'] in same:
                    db.execute('INSERT OR IGNORE INTO finding_instructions VALUES (?,?,?,?,?,?,?)',
                               (current['review_id'], row['finding_id'], row['message'], row['revision'], row['updated_at'], row['batch_id'], row['needs_review']))
        return count

    def publish_successor(self, previous, current, publisher=lambda: None):
        from .transfer import publish
        return publish(self, previous, current, publisher)

    def register_successor_from(self, parent, current, publisher=lambda: None):
        """Publish current as the successor of the LIVING chain head.

        The pointer names the review of one generation back, but the chain --
        not the pointer -- is the authority for which review is current
        (require_current refuses saves on anything superseded). When a
        delivered page's review is regenerated out of band, the pointer's
        parent can therefore stand one or more recorded successors behind,
        and the raw parent -> current edge would raise Conflict on an orderly
        state instead of carrying it. So walk every recorded successor,
        rebuild the head's stored findings, and publish that edge directly.

        Intermediates are reconstructed from the store's own rows: transfer
        maps identities and evidence from exactly the fields register()
        persists, so a rebuilt report is sufficient even though it is not
        byte-equal to the page that recorded it.
        """
        previous = parent
        target = current.get('review_id')
        self.break_successor_cycles()
        for _ in range(1000):
            src = self.register(previous)
            with self.connect() as db:
                row = db.execute(
                    'SELECT current_review FROM review_successors WHERE previous_review=?',
                    (src,)).fetchone()
            nxt = row['current_review'] if row else None
            if nxt is None or nxt == target:
                break
            previous = self.reconstruct(nxt)
        else:
            raise Conflict({'review': target,
                            'message': 'Successor chain does not terminate'})
        return self.publish_successor(previous, current, publisher)

    def break_successor_cycles(self):
        """Repair loops in the successor chain; return the edges removed.

        A loop can only come from a revived review (see ``transfer.publish``)
        whose old forward edge was kept.  In each loop the NEWEST edge points
        at the revived review, so the revived review's own forward edge is
        the stale one and is the one removed -- the same rule publish now
        applies.  Assignments and decisions live in their own tables and are
        not touched."""
        removed = []
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            while True:
                rows = db.execute('SELECT previous_review, current_review, created_at '
                                  'FROM review_successors').fetchall()
                nxt = {r['previous_review']: r for r in rows}
                loop = None
                for start in nxt:
                    seen, node = [], start
                    while node in nxt and node not in seen:
                        seen.append(node)
                        node = nxt[node]['current_review']
                    if node in seen:
                        loop = [nxt[n] for n in seen[seen.index(node):]]
                        break
                if loop is None:
                    return removed
                revived = max(loop, key=lambda r: r['created_at'])['current_review']
                stale = nxt[revived]
                db.execute('DELETE FROM review_successors WHERE previous_review=?', (revived,))
                removed.append({'previous_review': revived,
                                'current_review': stale['current_review'],
                                'created_at': stale['created_at']})

    def reconstruct(self, review_id):
        """Rebuild the store's best understanding of a registered review.

        Only the carried fields survive; publish() needs exactly these
        (identity keys, evidence fields, board sha). Raises KeyError for a
        review the store has never seen -- the caller cannot have reached it
        through a recorded successor edge in that case.
        """
        with self.connect() as db:
            row = db.execute('SELECT board_sha256 FROM reviews WHERE id=?',
                             (review_id,)).fetchone()
            if row is None:
                raise KeyError('The successor chain names an unregistered review')
            findings = [json.loads(r['data']) for r in db.execute(
                'SELECT data FROM findings WHERE review_id=? ORDER BY rowid',
                (review_id,)).fetchall()]
        return {'review_id': review_id, 'board_sha256': row['board_sha256'],
                'findings': findings, 'reconstructed_from_store': True}

    def require_current(self, db, key):
        row = db.execute('SELECT current_review FROM review_successors WHERE previous_review=?', (key,)).fetchone()
        if row:
            raise Conflict({'successor_review': row['current_review'],
                            'message': 'This review has been replaced; reload the current review before saving.'})

    def list(self, key, owner=None):
        if owner is not None and owner not in OWNERS:
            raise ValueError('Invalid owner')
        with self.connect() as db:
            review = db.execute('SELECT * FROM reviews WHERE id=?', (key,)).fetchone()
            if review is None:
                raise ValueError('Unknown review')
            inherited = db.execute('SELECT history FROM review_successors WHERE current_review=? ORDER BY created_at DESC LIMIT 1', (key,)).fetchone()
            rows = db.execute('SELECT f.finding_id,f.data,a.owner,a.revision,a.updated_at,d.disposition,d.revision AS disposition_revision,d.updated_at AS disposition_updated_at,d.message,d.batch_id,i.message AS instruction_message,i.revision AS instruction_revision,i.updated_at AS instruction_updated_at,i.batch_id AS instruction_batch_id,i.needs_review AS instruction_needs_review FROM findings f LEFT JOIN assignments a ON a.review_id=f.review_id AND a.finding_id=f.finding_id LEFT JOIN finding_dispositions d ON d.review_id=f.review_id AND d.finding_id=f.finding_id LEFT JOIN finding_instructions i ON i.review_id=f.review_id AND i.finding_id=f.finding_id WHERE f.review_id=? ORDER BY f.finding_id', (key,)).fetchall()
        tasks = []
        for r in rows:
            data = json.loads(r['data'])
            data.update(owner=r['owner'] or 'unassigned', revision=r['revision'] or 0, updated_at=r['updated_at'],
                        disposition=r['disposition'] or 'active', disposition_revision=r['disposition_revision'] or 0,
                        disposition_updated_at=r['disposition_updated_at'], ignore_message=r['message'] or '',
                        ignore_batch_id=r['batch_id'] or '',
                        instruction_message=r['instruction_message'] or '', instruction_revision=r['instruction_revision'] or 0,
                        instruction_updated_at=r['instruction_updated_at'], instruction_batch_id=r['instruction_batch_id'] or '',
                        instruction_needs_review=bool(r['instruction_needs_review']))
            if owner is None or data['owner'] == owner:
                tasks.append(data)
        return dict(review_id=key, board_sha256=review['board_sha256'], tasks=tasks, disposition_api_version=2,
                    instructions_api_version=1,
                    automatic_execution=False, manufacturing_approved=False,
                    previous_review_choices=json.loads(inherited['history']) if inherited else None)

    def assign_ai_instructions(self, key, items, message, *, edit_only=False):
        from .instructions import assign_ai
        return assign_ai(self, key, items, message, edit_only=edit_only)

    def assign(self, key, finding, owner, expected_revision):
        return self.assign_many(key, [{'finding_id': finding, 'expected_revision': expected_revision}], owner)[0]

    def assign_many(self, key, items, owner):
        if owner not in OWNERS or not isinstance(items, list) or not 1 <= len(items) <= 500:
            raise ValueError('Invalid assignment batch')
        ids = []
        for item in items:
            if not isinstance(item, dict) or set(item) != {'finding_id', 'expected_revision'}:
                raise ValueError('Invalid assignment fields')
            if not isinstance(item['finding_id'], str) or not 1 <= len(item['finding_id']) <= 180 \
                    or isinstance(item['expected_revision'], bool) or not isinstance(item['expected_revision'], int) \
                    or item['expected_revision'] < 0:
                raise ValueError('Invalid assignment')
            ids.append(item['finding_id'])
        if len(ids) != len(set(ids)):
            raise ValueError('Duplicate finding in batch')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self.require_current(db, key)
            pending = []
            for item in items:
                finding, expected = item['finding_id'], item['expected_revision']
                f = db.execute('SELECT data FROM findings WHERE review_id=? AND finding_id=?', (key, finding)).fetchone()
                if f is None:
                    raise ValueError('Unknown finding')
                if json.loads(f['data']).get('status') == 'resolved':
                    raise ValueError('Corrected history is not an open task')
                r = db.execute('SELECT owner,revision,updated_at FROM assignments WHERE review_id=? AND finding_id=?', (key, finding)).fetchone()
                current = dict(r) if r else dict(owner='unassigned', revision=0, updated_at=None)
                if current['revision'] != expected:
                    raise Conflict(dict(finding_id=finding, **current))
                pending.append((finding, current))
            result = []
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            for finding, current in pending:
                if current['owner'] == owner:
                    result.append(dict(finding_id=finding, **current))
                    continue
                revision = current['revision'] + 1
                db.execute('INSERT INTO assignments VALUES (?,?,?,?,?) ON CONFLICT(review_id,finding_id) DO UPDATE SET owner=excluded.owner,revision=excluded.revision,updated_at=excluded.updated_at',
                           (key, finding, owner, revision, now))
                db.execute('INSERT INTO assignment_events(review_id,finding_id,owner,revision,updated_at) VALUES (?,?,?,?,?)',
                           (key, finding, owner, revision, now))
                result.append(dict(finding_id=finding, owner=owner, revision=revision, updated_at=now))
        return result

    def set_dispositions(self, key, items, disposition, message=None, *, reviewer=False):
        """Save triage atomically; a reviewer Ignore also takes ownership.

        Non-interactive callers preserve ownership unless explicitly acting for
        the reviewer (ported 2026-11-01).  Restore retains the owner and the
        recorded ignore reason.
        """
        if not isinstance(reviewer, bool):
            raise ValueError('Invalid reviewer flag')
        if not isinstance(disposition, str) or disposition not in DISPOSITIONS or not isinstance(items, list) or not 1 <= len(items) <= 1000:
            raise ValueError('Invalid disposition batch')
        if disposition == 'ignored':
            if not isinstance(message, str) or not message.strip() or len(message) > 2000:
                raise ValueError('An ignore message of 1 to 2000 characters is required')
            message = message.strip()
        elif message is not None:
            raise ValueError('Restore preserves the recorded ignore message')
        ids = []
        for item in items:
            if not isinstance(item, dict) or set(item) != {'finding_id', 'expected_revision'}:
                raise ValueError('Invalid disposition fields')
            if not isinstance(item['finding_id'], str) or not 1 <= len(item['finding_id']) <= 180 \
                    or isinstance(item['expected_revision'], bool) or not isinstance(item['expected_revision'], int) \
                    or item['expected_revision'] < 0:
                raise ValueError('Invalid disposition')
            ids.append(item['finding_id'])
        if len(ids) != len(set(ids)):
            raise ValueError('Duplicate finding in batch')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self.require_current(db, key)
            pending = []
            for item in items:
                finding = item['finding_id']
                f = db.execute('SELECT data FROM findings WHERE review_id=? AND finding_id=?', (key, finding)).fetchone()
                if f is None:
                    raise ValueError('Unknown finding')
                if json.loads(f['data']).get('status') == 'resolved':
                    raise ValueError('Corrected history cannot be ignored')
                r = db.execute('SELECT disposition,revision,updated_at,message,batch_id FROM finding_dispositions WHERE review_id=? AND finding_id=?', (key, finding)).fetchone()
                current = dict(r) if r else dict(disposition='active', revision=0, updated_at=None, message='', batch_id='')
                if current['revision'] != item['expected_revision']:
                    raise Conflict(dict(finding_id=finding, **current))
                pending.append((finding, current))
            result = []
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            batch_id = uuid.uuid4().hex
            for finding, current in pending:
                if reviewer and disposition == 'ignored':
                    # In the same transaction, after every disposition
                    # revision has passed validation; covers edits to an
                    # existing Ignore reason and never creates a second
                    # assignment event when the reviewer already owns it.
                    row = db.execute('SELECT owner,revision FROM assignments WHERE review_id=? AND finding_id=?', (key, finding)).fetchone()
                    if row is None or row['owner'] != 'user':
                        owner_revision = (row['revision'] if row else 0) + 1
                        db.execute('INSERT INTO assignments VALUES (?,?,?,?,?) ON CONFLICT(review_id,finding_id) DO UPDATE SET owner=excluded.owner,revision=excluded.revision,updated_at=excluded.updated_at', (key, finding, 'user', owner_revision, now))
                        db.execute('INSERT INTO assignment_events(review_id,finding_id,owner,revision,updated_at) VALUES (?,?,?,?,?)', (key, finding, 'user', owner_revision, now))
                note = message if disposition == 'ignored' else current['message']
                if current['disposition'] == disposition and current['message'] == note:
                    result.append(dict(finding_id=finding, **current))
                    continue
                revision = current['revision'] + 1
                db.execute('INSERT INTO finding_dispositions VALUES (?,?,?,?,?,?,?) ON CONFLICT(review_id,finding_id) DO UPDATE SET disposition=excluded.disposition,revision=excluded.revision,updated_at=excluded.updated_at,message=excluded.message,batch_id=excluded.batch_id',
                           (key, finding, disposition, revision, now, note, batch_id))
                db.execute('INSERT INTO disposition_events(review_id,finding_id,disposition,revision,updated_at,message,batch_id) VALUES (?,?,?,?,?,?,?)',
                           (key, finding, disposition, revision, now, note, batch_id))
                result.append(dict(finding_id=finding, disposition=disposition, revision=revision, updated_at=now, message=note, batch_id=batch_id))
        return result

    def reviews(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM reviews ORDER BY rowid DESC')]

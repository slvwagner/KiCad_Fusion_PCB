"""Atomic AI assignment and reviewer instructions; no automatic task execution.

Ported from the predecessor repository's review tooling (vendor/PROVENANCE.md).
Batches of at most 1000; each item carries both the assignment revision and
its instruction revision, so a conflicting view fails the whole batch before
any write.  `edit_only` refuses to hand a `user`-owned finding to the AI
silently -- it only edits instructions of already-AI-owned findings.
Saving does not start automatic work; `manufacturing_approved` stays false.
"""
from datetime import datetime, timezone
import uuid


def assign_ai(store, key, items, message, *, edit_only=False):
    from .tasks import Conflict
    if not isinstance(edit_only, bool) or not isinstance(items, list) or not 1 <= len(items) <= 1000:
        raise ValueError('Invalid instruction batch')
    if message is not None:
        if not isinstance(message, str) or len(message) > 4000:
            raise ValueError('Instructions must contain at most 4000 characters')
        message = message.strip()
    ids = []
    for item in items:
        if not isinstance(item, dict) or set(item) != {'finding_id', 'expected_revision', 'expected_instruction_revision'}:
            raise ValueError('Invalid instruction fields')
        ref = item['finding_id']
        if not isinstance(ref, str) or not 1 <= len(ref) <= 180:
            raise ValueError('Invalid finding')
        for name in ('expected_revision', 'expected_instruction_revision'):
            v = item[name]
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise ValueError('Invalid instruction revision')
        ids.append(ref)
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate finding in instruction batch')
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        store.require_current(db, key)
        pending = []
        for item in items:
            ref = item['finding_id']
            finding = db.execute('SELECT data FROM findings WHERE review_id=? AND finding_id=?', (key, ref)).fetchone()
            if finding is None:
                raise ValueError('Unknown finding')
            import json
            if json.loads(finding['data']).get('status') == 'resolved':
                raise ValueError('Corrected history is not an open task')
            a = db.execute('SELECT owner,revision,updated_at FROM assignments WHERE review_id=? AND finding_id=?', (key, ref)).fetchone()
            a = dict(a) if a else dict(owner='unassigned', revision=0, updated_at=None)
            n = db.execute('SELECT message,revision,updated_at,batch_id,needs_review FROM finding_instructions WHERE review_id=? AND finding_id=?', (key, ref)).fetchone()
            n = dict(n) if n else dict(message='', revision=0, updated_at=None, batch_id='', needs_review=0)
            if a['revision'] != item['expected_revision'] or n['revision'] != item['expected_instruction_revision'] \
                    or (edit_only and a['owner'] != 'ai'):
                raise Conflict(dict(finding_id=ref, owner=a['owner'], revision=a['revision'],
                                    instruction_revision=n['revision'], instruction_message=n['message']))
            pending.append((ref, a, n))
        now = datetime.now(timezone.utc).isoformat()
        batch = uuid.uuid4().hex
        result = []
        for ref, a, n in pending:
            if a['owner'] != 'ai':
                a = dict(owner='ai', revision=a['revision'] + 1, updated_at=now)
                db.execute('INSERT INTO assignments VALUES (?,?,?,?,?) ON CONFLICT(review_id,finding_id) DO UPDATE SET owner=excluded.owner,revision=excluded.revision,updated_at=excluded.updated_at', (key, ref, 'ai', a['revision'], now))
                db.execute('INSERT INTO assignment_events(review_id,finding_id,owner,revision,updated_at) VALUES (?,?,?,?,?)', (key, ref, 'ai', a['revision'], now))
            if message is not None and (message != n['message'] or n['needs_review']):
                n = dict(message=message, revision=n['revision'] + 1, updated_at=now, batch_id=batch, needs_review=0)
                values = (key, ref, n['message'], n['revision'], now, batch, 0)
                db.execute('INSERT INTO finding_instructions VALUES (?,?,?,?,?,?,?) ON CONFLICT(review_id,finding_id) DO UPDATE SET message=excluded.message,revision=excluded.revision,updated_at=excluded.updated_at,batch_id=excluded.batch_id,needs_review=excluded.needs_review', values)
                db.execute('INSERT INTO instruction_events(review_id,finding_id,message,revision,updated_at,batch_id,needs_review) VALUES (?,?,?,?,?,?,?)', values)
            result.append(dict(finding_id=ref, **a, instruction_message=n['message'],
                               instruction_revision=n['revision'], instruction_updated_at=n['updated_at'],
                               instruction_batch_id=n['batch_id'], instruction_needs_review=bool(n['needs_review'])))
    return result
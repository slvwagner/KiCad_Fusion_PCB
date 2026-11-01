"""Explicit successor-review transfer. History and reviewer intent survive CAD edits.

Ported from the predecessor repository's review tooling (``vendor/PROVENANCE.md``).
Generalized: finding identity prefers an explicit ``stable_key`` supplied by the
report author; the reported equivalence fields (``equivalence_rules`` on the
report) replace the source project's hardcoded kind-upgrading rules.  The
kind-specific fallbacks below are the ported behaviour, kept so pre-existing
reports still match.
"""
import json, datetime
from collections import defaultdict

# Ported kind fallbacks (see module docstring): findings of these kinds are
# matched across reviews by a single identifying field rather than by id.
_KIND_KEYS = {
    'crowding': lambda f: f['id'],
    'routing_detour': lambda f: f.get('routing', {}).get('net'),
    'generic_net_name': lambda f: f.get('title'),
}
# A finding upgraded to a richer kind keeps matching its source kind.
_UPGRADED_KINDS = {'body_model_review': ('body_proximity', 'body_overlap')}
# Ported default equivalence rules (the 2026-11-01 successor transfer adds
# them): fields that only make existing source-outline semantics explicit
# never reopen an Ignore.  A report's own equivalence_rules extend these.
DEFAULT_EQUIVALENCE_RULES = {
    'gap_basis': 'source_documentation_outline',
    'documentation_gap_mm': None,
}


def identity(f):
    key = f.get('stable_key')
    if isinstance(key, str) and key:
        return f.get('kind'), key
    kind = f.get('kind')
    refs = tuple(sorted(f.get('references', [])))
    if kind in _UPGRADED_KINDS and f.get('source_finding_kind') in _UPGRADED_KINDS[kind]:
        kind = f['source_finding_kind']
    if kind in _KIND_KEYS:
        return kind, _KIND_KEYS[kind](f)
    return (kind, refs) if refs else (kind, f['id'])


def mapping(previous, current):
    old = {f['id']: f for f in previous['findings']}
    new = {f['id']: f for f in current['findings'] if f.get('status') != 'resolved'}
    a = defaultdict(list)
    b = defaultdict(list)
    for k, f in old.items():
        a[identity(f)].append(k)
    for k, f in new.items():
        b[identity(f)].append(k)
    pairs = {}
    for k, f in old.items():
        if k in new and identity(f) == identity(new[k]):
            pairs[k] = k
        elif len(a[identity(f)]) == 1 and len(b[identity(f)]) == 1:
            pairs[k] = b[identity(f)][0]
    return old, new, pairs


def evidence_equal(a, b, rules=None):
    """Two findings describe the same evidence.

    ``rules`` is a mapping ``{field: default_value}`` from the report's own
    ``equivalence_rules``: a field whose value equals its documented default is
    dropped before comparison, so rediscovering a known gap does not reopen an
    ignore.  A finding may also name self-evident metadata fields in its own
    ``equivalent_defaults``.
    """
    def canonical(f):
        f = dict(f)
        for field in f.get('equivalent_defaults', ()):
            f.pop(field, None)
        if rules:
            for field, default in rules.items():
                if f.get(field) == default or (default is None and field in f and f[field] is None):
                    f.pop(field, None)
        if f.get('source_finding_kind') == f.get('kind'):
            f.pop('source_finding_kind', None)
        return f
    return canonical(a) == canonical(b)


def publish(store, previous, current, publisher):
    """Capture latest choices while writes are locked; fail stale writes explicitly.

    The pointer callback runs before commit. A failed callback rolls back the
    transfer. The server can repeat this idempotently after a process interruption.
    No Ignore decision follows changed finding evidence.
    """
    from .tasks import Conflict
    src = store.register(previous)
    dst = store.register(current)
    if src == dst:
        return publisher()
    old, new, pairs = mapping(previous, current)
    rules = dict(DEFAULT_EQUIVALENCE_RULES)
    rules.update(current.get('equivalence_rules')
                 or previous.get('equivalence_rules') or {})
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        existing = db.execute('SELECT current_review FROM review_successors WHERE previous_review=?', (src,)).fetchone()
        if existing:
            if existing['current_review'] != dst:
                raise Conflict({'successor_review': existing['current_review']})
            return publisher()
        choices = store.list(src)['tasks']
        history = []
        for task in choices:
            k = task['id']
            target = pairs.get(k)
            unchanged = target is not None and evidence_equal(old[k], new[target], rules)
            disposition = task['disposition'] if unchanged else 'active'
            if target is not None:
                if task['revision']:
                    db.execute('INSERT OR IGNORE INTO assignments VALUES (?,?,?,?,?)', (dst, target, task['owner'], task['revision'], task['updated_at']))
                if task['disposition_revision']:
                    revision = task['disposition_revision'] + int(disposition != task['disposition'])
                    db.execute('INSERT OR IGNORE INTO finding_dispositions VALUES (?,?,?,?,?,?,?)', (dst, target, disposition, revision, task['disposition_updated_at'], task['ignore_message'], task['ignore_batch_id']))
                if task.get('instruction_revision'):
                    # Transfer AI instructions too; evidence that CHANGED marks
                    # them for review instead of carrying them silently.
                    needs_review = bool(task.get('instruction_needs_review')
                                        or (not unchanged and task.get('instruction_message')))
                    revision = task['instruction_revision'] + int(needs_review != bool(task.get('instruction_needs_review')))
                    db.execute('INSERT OR IGNORE INTO finding_instructions VALUES (?,?,?,?,?,?,?)', (dst, target, task['instruction_message'], revision, task['instruction_updated_at'], task['instruction_batch_id'], int(needs_review)))
            if task['owner'] != 'unassigned' or task['disposition'] == 'ignored' or task.get('instruction_revision'):
                status = 'No longer flagged; retained in history' if target is None else 'Assignment retained'
                if task['disposition'] == 'ignored':
                    status = 'Ignore and message retained' if unchanged else 'Changed evidence: active again; prior ignore message retained'
                if target is not None and task.get('instruction_message') and not unchanged:
                    status += '; AI instructions retained and need review'
                history.append(dict(task, current_id=target, current_status=status))
        payload = {'review_id': src, 'board_sha256': previous['board_sha256'], 'tasks': history}
        db.execute('INSERT INTO review_successors VALUES (?,?,?,?)', (src, dst, json.dumps(payload), datetime.datetime.now(datetime.timezone.utc).isoformat()))
        return publisher()

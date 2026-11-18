"""Explicit successor-review transfer. History and reviewer intent survive CAD edits.

Ported from the predecessor repository's review tooling (``vendor/PROVENANCE.md``).
Generalized: finding identity prefers an explicit ``stable_key`` supplied by the
report author; the reported equivalence fields (``equivalence_rules`` on the
report) replace the source project's hardcoded kind-upgrading rules.  The
kind-specific fallbacks below are the ported behaviour, kept so pre-existing
reports still match.

Row 1.10 adoption (2026-11-02, from the source project's newest transfer):
route detour evidence is compared GEOMETRICALLY, not byte-for-byte —
collinear splitting, endpoint serialization order and sub-1e-8-mm numeric
noise are not copper and must never reopen an Ignore; and a net with
several detour branches matches only on a UNIQUE physical endpoint pair,
never broadcasting one branch's decision across the net's findings.
"""
import copy
import json, datetime
import math
from collections import defaultdict

# Numerical noise only (the ported floor): 1e-8 mm is far below any
# CAD/manufacturing tolerance, and floats drift below it between exports.
_ROUTE_EPS = 1e-8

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


def _point(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError('Missing route point')
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in value):
        raise ValueError('Invalid route point')
    return tuple(round(v, 9) for v in value)


def _route_ends(finding):
    """The sorted physical endpoint pair of a detour's segments — the
    branch's fingerprint (the identity on a multi-branch net)."""
    try:
        segments = finding['routing']['segments']
        return tuple(sorted((_point(segments[0]['start']),
                             _point(segments[-1]['end']))))
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def _route_geometry(segments):
    """Canonical segment geometry: merges collinear continuations, drops
    non-copper serialization (source indices, split flags, endpoint
    attributes), rounds noise, and emits direction-invariant JSON so a
    route authored end-first compares equal to the same copper
    start-first.  Incomplete evidence raises — it stays strict."""
    if not isinstance(segments, list) or not segments:
        raise ValueError('No physical route evidence')
    merged = []
    has_curve = False
    for segment in segments:
        start, end = _point(segment['start']), _point(segment['end'])
        width = segment['width_mm']
        if not isinstance(width, (int, float)) or not math.isfinite(width) or width <= 0:
            raise ValueError('Invalid route width')
        props = {k: v for k, v in segment.items()
                 if k not in ('start', 'end', 'wire_index', 'split', 'attributes')}
        props['width_mm'] = round(width, 9)
        attrs = {k: v for k, v in segment.get('attributes', {}).items()
                 if k not in ('x1', 'y1', 'x2', 'y2', 'width', 'layer')}
        curve = float(attrs.get('curve', 0))
        if curve == 0:
            attrs.pop('curve', None)
        has_curve |= curve != 0
        props['attributes'] = attrs
        if merged and merged[-1][1] == start and merged[-1][2] == props and not curve:
            previous = merged[-1][0]
            ax, ay = start[0] - previous[0], start[1] - previous[1]
            bx, by = end[0] - start[0], end[1] - start[1]
            if ax * bx + ay * by > 0 and abs(ax * by - ay * bx) <= _ROUTE_EPS * math.hypot(ax, ay):
                merged[-1] = (previous, end, props)
                continue
        merged.append((start, end, props))
    forward = json.dumps(merged, sort_keys=True, separators=(',', ':'))
    if has_curve:
        return forward  # Do not infer equivalence of differently encoded arcs.
    reverse = json.dumps([(b, a, props) for a, b, props in reversed(merged)],
                         sort_keys=True, separators=(',', ':'))
    return min(forward, reverse)


def _numeric_noise(value):
    """Round every finite float at 9 decimals: below 1e-8 mm the values are
    serialization noise, not design."""
    if isinstance(value, float) and math.isfinite(value):
        return round(value, 9)
    if isinstance(value, dict):
        return {k: _numeric_noise(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_numeric_noise(v) for v in value]
    return value


def _normalize_route(finding):
    result = copy.deepcopy(finding)
    route = result['routing']
    route['segments'] = _route_geometry(route['segments'])
    result.pop('id', None)
    result.pop('route_svg', None)  # Rendered from the independently compared geometry.
    route.pop('id', None)
    route.pop('corners', None)  # Raw segment count changes under collinear splitting.
    return result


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
    # A net may have several detour branches: identity(net) is then
    # ambiguous, and the unique PHYSICAL endpoint pair decides — never a
    # broadcast of one branch's decision to every finding on the net.
    endpoint_old = defaultdict(list)
    endpoint_new = defaultdict(list)
    for key, f in old.items():
        if key not in pairs and f.get('kind') == 'routing_detour' and (ends := _route_ends(f)):
            endpoint_old[(f.get('routing', {}).get('net'), ends)].append(key)
    used = set(pairs.values())
    for key, f in new.items():
        if key not in used and f.get('kind') == 'routing_detour' and (ends := _route_ends(f)):
            endpoint_new[(f.get('routing', {}).get('net'), ends)].append(key)
    for key, items in endpoint_old.items():
        if len(items) == 1 and len(endpoint_new.get(key, [])) == 1:
            pairs[items[0]] = endpoint_new[key][0]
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
        if f.get('kind') == 'routing_detour':
            try:
                f = _normalize_route(f)
            except (KeyError, TypeError, ValueError):
                pass  # Incomplete evidence stays strict.
        return _numeric_noise(f)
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
        # Review ids are content hashes, so a board that returns to an earlier
        # findings set revives an earlier review.  The revived review is the
        # head again: its old forward edge is dropped, or the chain closes
        # into a loop (measured 2026-11-05: a1a2 -> 7ce3 was published while
        # 7ce3 -> 0473 -> a1a2 stood, and every later publish failed).
        db.execute('DELETE FROM review_successors WHERE previous_review=?', (dst,))
        db.execute('INSERT INTO review_successors VALUES (?,?,?,?)', (src, dst, json.dumps(payload), datetime.datetime.now(datetime.timezone.utc).isoformat()))
        return publisher()

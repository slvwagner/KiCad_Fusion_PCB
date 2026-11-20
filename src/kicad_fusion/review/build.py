"""Build an immutable review delivery and publish the current-review pointer.

One hash-pinned source contract in, one immutable delivery folder plus a
preparation folder out, one atomic pointer replacement last.  No CAD editing
and no manufacturing approval: a changed design requires new evidence, and an
all-passed workflow still issues no release.

Ported from the predecessor repository's delivery builder (``vendor/PROVENANCE.md``).
Generalized: the project supplies its values through ``review-source.json`` and
``review-policy.json`` (gate ids, check titles, evidence roles, pointer
location); the tool-hash manifest covers this installed package instead of a
project's tool tree; and the preparation build happens behind an injectable
``prepare`` seam (``prepare.py`` by default) so the skeleton's locking,
staging and publication rules are testable without CAD payloads.
"""
import contextlib
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid

from .. import io as _io
from .tasks import TaskStore

KINDS = ('candidate', 'return', 'trial')
CHECK_MODES = ('fresh_drc', 'fresh_gate', 'reuse_evidence', 'fresh_identity', 'manual')
SOURCE_FIELDS = {'schema_version', 'review_id', 'kind', 'title', 'scope', 'missing_inputs',
                 'inputs', 'evidence_binding', 'policy', 'automation', 'remaining_integration'}
POLICY_FIELDS = {'schema_version', 'gates', 'checks', 'downloads', 'page', 'pointer',
                 'stale_prefixes', 'alias_names', 'findings_roles', 'required_inputs'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def encode(value):
    return (json.dumps(value, indent=2, ensure_ascii=False) + '\n').encode('utf-8')


def local(root, value):
    path = (root / value).resolve()
    path.relative_to(root.resolve())
    return path


def record(root, path):
    return {'path': path.resolve().relative_to(root.resolve()).as_posix(), 'sha256': sha(path)}


def require_record(root, rec):
    path = local(root, rec['path'])
    if sha(path) != rec['sha256']:
        raise ValueError('Source hash mismatch: ' + rec['path'])
    return path


@contextlib.contextmanager
def staging_directory(parent):
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent / ('delivery-build-' + uuid.uuid4().hex)
    stage.mkdir()
    try:
        yield stage
    finally:
        resolved = stage.resolve()
        resolved.relative_to(parent.resolve())
        if resolved.parent != parent.resolve():
            raise ValueError('Unexpected staging cleanup path')
        shutil.rmtree(resolved)


def atomic_json(path, value, expected=None):
    """Compare-before-replace: with the build lock, no concurrent lost update.

    The byte equality check is race-safe: ``io.write_bytes`` re-reads before
    replacing and raises on a concurrent edit instead of truncating the record.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    current = path.read_bytes() if path.exists() else b''
    if expected is not None and current != expected:
        raise ValueError('Current delivery changed during build; publication cancelled')
    _io.write_bytes(path, encode(value))


@contextlib.contextmanager
def build_lock(root):
    """OS releases this lock after a crash; no stale lockfile deletion is needed."""
    path = root / '.tools/review/delivery-build.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as handle:
        handle.seek(0)
        handle.write(b'0')
        handle.flush()
        handle.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == 'nt':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def load_source(root, path):
    cfg = json.loads(Path(path).read_bytes())
    if cfg.get('schema_version') != 1 or not isinstance(cfg.get('review_id'), str) \
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{1,62}', cfg['review_id']):
        raise ValueError('Expected a versioned review source with a safe review_id')
    if set(cfg) - SOURCE_FIELDS:
        raise ValueError('Unknown source fields: board/schematic must be declared inputs, never free fields')
    if cfg.get('kind') not in KINDS:
        raise ValueError('Unknown review kind: ' + str(cfg.get('kind')))
    inputs = cfg.get('inputs')
    if not isinstance(inputs, dict) or not inputs:
        raise ValueError('A review source must declare hash-pinned inputs')
    for role, rec in inputs.items():
        if not isinstance(role, str) or not isinstance(rec, dict) or set(rec) != {'path', 'sha256'}:
            raise ValueError('Every input role needs exactly {path, sha256}')
        require_record(root, rec)
    binding = cfg.get('evidence_binding')
    if not isinstance(binding, dict) or set(binding) != {'board_sha256', 'schematic_sha256'}:
        raise ValueError('Evidence needs an explicit board/schematic binding')
    for role in ('board', 'schematic'):
        if role not in inputs:
            raise ValueError('The bound design must declare board and schematic inputs')
        if sha(local(root, inputs[role]['path'])) != binding[role + '_sha256']:
            raise ValueError('Evidence belongs to another design; refresh it before publishing')
    if set(cfg.get('policy', {})) != {'path', 'sha256'}:
        raise ValueError('The policy must be a hash-pinned record')
    return cfg


def require_record_text(path):
    return Path(path).read_bytes().decode('utf-8')


def load_policy(root, cfg):
    rec = cfg['policy']
    path = require_record(root, rec)
    policy = json.loads(path.read_bytes())
    if policy.get('schema_version') != 1 or set(policy) - POLICY_FIELDS:
        raise ValueError('Unknown policy fields')
    if not isinstance(policy.get('gates'), list) or not policy['gates'] \
            or any(set(g) - {'id', 'title'} or 'id' not in g for g in policy['gates']):
        raise ValueError('Policy gates need at least an id')
    checks = policy.get('checks', [])
    if not isinstance(checks, list):
        raise ValueError('Policy checks must be a list')
    ids = set()
    gate_ids = {g['id'] for g in policy['gates']}
    for c in checks:
        if not isinstance(c, dict) or set(c) - {'id', 'gate', 'description', 'mode', 'role'} \
                or 'id' not in c or c.get('gate') not in gate_ids:
            raise ValueError('Every policy check needs an id and a declared gate')
        if c['id'] in ids:
            raise ValueError('Duplicate policy check: ' + c['id'])
        ids.add(c['id'])
        if c.get('mode', 'manual') not in CHECK_MODES:
            raise ValueError('Unknown check mode: ' + str(c.get('mode')))
        if c.get('mode') == 'reuse_evidence' and c.get('role') not in cfg['inputs']:
            raise ValueError('reuse_evidence checks must name a declared input role')
    if not isinstance(policy.get('pointer'), str) or '..' in Path(policy['pointer']).parts:
        raise ValueError('The policy must name a single current-review pointer')
    return policy


def dependencies():
    """Every installed source/asset file of this package is a tool hash."""
    base = Path(__file__).resolve().parent.parent
    paths = sorted(p for p in base.rglob('*')
                   if p.is_file() and p.suffix in ('.py', '.js', '.html', '.css', '.json'))
    return {p.resolve().as_posix(): sha(p) for p in paths}


def verify_dependencies(deps):
    for p, digest in deps.items():
        if sha(p) != digest:
            raise ValueError('Tool changed during build: ' + p)


def verify_files(folder):
    manifest = json.loads((folder / 'manifest.json').read_bytes())
    for name, digest in manifest['files'].items():
        if sha(local(folder, name)) != digest:
            raise ValueError('Immutable delivery changed: ' + name)
    return manifest


def build_payload(root, cfg, stage):
    """Stage the declared inputs as the immutable delivery. No derivation here."""
    stage.mkdir(parents=True)
    paths = {}
    for role, rec in cfg['inputs'].items():
        target = stage / (role + '-' + Path(rec['path']).name)
        shutil.copyfile(require_record(root, rec), target)
        paths[role] = target
    (stage / 'authoritative-source.json').write_bytes(encode(cfg))
    return paths


def payload_context(root, cfg, stage, payload, paths):
    return dict(schema_version=1, review_id=cfg['review_id'], kind=cfg['kind'],
                inputs={role: {'path': (payload / p.relative_to(stage)).relative_to(root).as_posix(),
                               'sha256': sha(p)}
                        for role, p in paths.items()},
                scope=cfg.get('scope', ''), missing_inputs=list(cfg.get('missing_inputs', [])))


def verify_delivery(root, pointer, store_path=None):
    """Also used by the server: HTML and every download must be the pinned set."""
    prep = local(root, pointer['preparation'])
    payload = local(root, pointer['delivery'])
    if sha(prep / 'manifest.json') != pointer['manifest_sha256']:
        raise ValueError('Preparation manifest changed')
    if sha(payload / 'manifest.json') != pointer['delivery_manifest_sha256']:
        raise ValueError('Delivery manifest changed')
    verify_files(payload)
    verify_files(prep)
    from .server import ReviewFiles
    files = ReviewFiles(root, local(root, pointer['review_page']))
    for role, rec in pointer.get('downloads', {}).items():
        if files.health['download_hashes'].get(rec['path']) != rec['sha256']:
            raise ValueError('Review download does not match authoritative input: ' + role)
    context = json.loads((payload / 'source-context.json').read_bytes())
    inputs = context['inputs']
    for role in ('board', 'schematic'):
        if inputs.get(role, {}).get('sha256') != pointer[role + '_sha256']:
            raise ValueError('Review bound files differ from the published design')
    findings = ctx_findings(prep)
    for path in findings:
        report = json.loads(path.read_bytes())
        if report.get('board_sha256') != pointer['board_sha256']:
            raise ValueError('Findings belong to another board')
        TaskStore.validate(report)
    workflow = json.loads((prep / 'review-context.json').read_bytes())
    if workflow.get('review_fingerprint') != pointer.get('review_fingerprint') \
            and pointer.get('review_fingerprint') is not None:
        raise ValueError('Review context fingerprint moved after publication')
    return True


def ctx_findings(prep):
    context = json.loads((prep / 'review-context.json').read_bytes())
    return [prep / name for name in context.get('findings', [])]


def page_merged_review(root, prep):
    """The entry page's FINDING_REVIEW; secondary surfaces keep their identities.
    Fallback: a page that
    embeds no review at all returns None (the role report then publishes)."""
    from .server import ReviewFiles
    page = Path(prep) / 'review.html'
    if not page.exists():
        return None
    # Component and linked schematic queues are independent surfaces. When
    # the board report is absent they must not become its predecessor.
    return ReviewFiles(root, page).primary_review


def publish_review(root, pointer_path, result, previous, store_path=None):
    """An unchanged findings identity retains its existing predecessor and choices.

    Measured 2026-11-02: publishing by the findings ROLE report's id hit
    the chain's already-superseded edge (the role report was a recorded
    successor generation) and raised Conflict -- the chain, not the
    pointer's parent id, is the authority, and the pages' merged reviews
    are what assignments bind to.  So the successor edge starts at the PAGES'
    merged review (falling back to the role report for pages that embed
    none) and publishes from the living head, state carried (the
    register_successor_from law)."""
    if not previous:
        atomic_json(pointer_path, result, expected=previous)
        return
    prior = json.loads(previous)
    old_prep = local(root, prior['preparation'])
    new_prep = local(root, result['preparation'])
    old_findings = ctx_findings(old_prep)
    new_findings = ctx_findings(new_prep)
    old_report = json.loads(old_findings[0].read_bytes()) if old_findings else None
    new_report = json.loads(new_findings[0].read_bytes()) if new_findings else None
    old_merged = page_merged_review(root, old_prep)
    new_merged = page_merged_review(root, new_prep)
    old_key = (old_merged or old_report or {}).get('review_id')
    new_key = (new_merged or new_report or {}).get('review_id')
    if old_key is not None and old_key == new_key:
        result.pop('review_parent', None)
        if parent := prior.get('review_parent'):
            if json.loads(require_record(root, parent).read_bytes()).get('review_id') == new_key:
                raise ValueError('A review cannot be its own predecessor')
            result['review_parent'] = parent
        atomic_json(pointer_path, result, expected=previous)
        return
    if old_key is not None and new_key is not None:
        result['review_parent'] = record(root, old_findings[0])
        store = TaskStore(store_path or root / '.tools/review/tasks.sqlite3')
        try:
            store.validate(old_merged or old_report)
        except ValueError as error:
            # A predecessor the task store can never register (measured: two
            # parts without a designator gave it duplicate finding ids, so its
            # own server refused to start) has no assignments or decisions to
            # carry.  Publish without the successor edge and say why, instead
            # of making every later review unpublishable.
            result['review_parent_unregistered'] = str(error)
            store.register(new_merged or new_report)
            atomic_json(pointer_path, result, expected=previous)
            return
        store.register_successor_from(old_merged or old_report,
                                      new_merged or new_report,
                                      lambda: atomic_json(pointer_path, result,
                                                          expected=previous))
    else:
        atomic_json(pointer_path, result, expected=previous)


def build(root, source, *, publish=True, prepare=None, payload_root='deliveries',
          staging_root='.tools/review'):
    root = root.resolve()
    source = local(root, source)
    with build_lock(root):
        cfg = load_source(root, source)
        if 'fusion_export_config' in cfg['inputs']:
            from .fusion_sync import ensure_current
            cfg = ensure_current(root, source, cfg)
        policy = load_policy(root, cfg)
        pointer_path = local(root, policy['pointer'])
        previous = pointer_path.read_bytes() if pointer_path.exists() else b''
        selected = record(root, source)
        deps = dependencies()
        fingerprint = hashlib.sha256(encode({'source': cfg, 'policy': policy, 'tools': deps})).hexdigest()
        payload = root / payload_root / (cfg['review_id'] + '-' + fingerprint[:12])
        if not payload.exists():
            staging = root / staging_root
            staging.mkdir(parents=True, exist_ok=True)
            with staging_directory(staging) as temp:
                stage = Path(temp) / 'payload'
                paths = build_payload(root, cfg, stage)
                (stage / 'source-context.json').write_bytes(
                    encode(payload_context(root, cfg, stage, payload, paths)))
                manifest = dict(schema_version=1, kind='single_source_delivery',
                                fingerprint=fingerprint, tools=deps,
                                files={p.relative_to(stage).as_posix(): sha(p)
                                       for p in sorted(stage.rglob('*')) if p.is_file()},
                                release_built=False, manufacturing_approved=False)
                (stage / 'manifest.json').write_bytes(encode(manifest))
                load_source(root, source)
                require_record(root, selected)
                verify_dependencies(deps)
                payload.parent.mkdir(parents=True, exist_ok=True)
                stage.rename(payload)
        else:
            manifest = verify_files(payload)
            if manifest['fingerprint'] != fingerprint:
                raise ValueError('Delivery identity collision')
        if prepare is None:
            from .prepare import build_preparation
            prepare = build_preparation
        prep = prepare(root, payload / 'source-context.json', policy, payload, publish=False)
        inputs = json.loads((payload / 'source-context.json').read_bytes())['inputs']
        combined = policy.get('page', {}).get('layout', 'combined') == 'combined'
        result = dict(
            preparation=prep.relative_to(root).as_posix(),
            review_page=(prep / 'review.html').relative_to(root).as_posix(),
            board_review_page=(prep / ('review.html' if combined else 'board-review.html')).relative_to(root).as_posix(),
            review_fingerprint=json.loads((prep / 'review-context.json').read_bytes()).get('review_fingerprint'),
            manifest_sha256=sha(prep / 'manifest.json'),
            delivery=payload.relative_to(root).as_posix(),
            delivery_manifest_sha256=sha(payload / 'manifest.json'),
            source=selected, source_id=cfg['review_id'],
            downloads={role: inputs[role] for role in policy.get('downloads', [])},
            board_sha256=inputs['board']['sha256'],
            schematic_sha256=inputs['schematic']['sha256'],
            delivery_contract_version=1, release_id=None,
            release_built=False, manufacturing_approved=False,
            review_layout='combined' if combined else 'split',
            review_aliases=[(prep / alias).relative_to(root).as_posix()
                            for alias in policy.get('page', {}).get('aliases', ('board-review.html',))
                            if (prep / alias).exists() and (prep / alias) != (prep / 'review.html')])
        if previous:
            prior = json.loads(previous)
            if prior.get('board_sha256') == result['board_sha256'] \
                    and prior.get('schematic_sha256') == result['schematic_sha256']:
                result['review_aliases'] = sorted(set(result['review_aliases']
                                                      + [prior['review_page'], prior['board_review_page']]
                                                      + prior.get('review_aliases', []))
                                                  - {result['review_page']})
        verify_delivery(root, result)
        require_record(root, selected)
        load_source(root, source)
        verify_dependencies(deps)
        if publish:
            publish_review(root, pointer_path, result, previous)
        return result

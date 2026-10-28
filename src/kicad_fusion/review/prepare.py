"""Preparation builder: turn a bound delivery context into an immutable review.

The preparation folder is the unit of review: ``review-context.json`` (what the
review *is*), ``gate-status.json`` (what every policy check concluded, or
explicitly did not), ``review.html`` (the rendered review), alias pages, the
findings reports the policy named, and a ``manifest.json`` hashing every byte.
Statuses come only from declared check modes -- ``fresh_drc``/``fresh_gate``
re-run the KiCad gate, ``reuse_evidence`` binds a declared input JSON,
``manual`` stays ``pending``; nothing here can upgrade an unmet policy check
to ``passed``.
"""
import hashlib
import json
import os
from pathlib import Path

from ..fab import gate as fab_gate
from . import page as page_mod
from . import state as state_mod
from .tasks import TaskStore

STATUSES = ('passed', 'failed', 'blocked', 'pending', 'not_verified')


def _evidence_check(root, check, inputs):
    role = check.get('role')
    rec = inputs.get(role)
    if rec is None:
        raise ValueError('reuse_evidence check names an undeclared input role: ' + str(role))
    data = json.loads(Path(rec['path']).read_bytes())
    status = data.get('status')
    if status not in STATUSES:
        raise ValueError('Evidence evidence for ' + check['id'] + ' declares no valid status')
    return {'status': status, 'finding': data.get('finding', '')}


def _fresh_check(context_inputs, check):
    board_path = context_inputs.get('board', {}).get('path')
    if not board_path:
        raise ValueError('fresh checks need a bound board input')
    raise ValueError('fresh_drc/fresh_gate require the KiCad engine runner; '
                     'bind prepared evidence or run under kfr review refresh with KiCad available')


def run_checks(root, context_inputs, policy, runner=None):
    rows = []
    for check in policy.get('checks', []):
        mode = check.get('mode', 'manual')
        row = {'id': check['id'], 'gate': check['gate'], 'title': check.get('description', check['id'])}
        if mode == 'manual':
            row['status'] = 'pending'
            row['finding'] = 'Declared manual; no evidence supplied'
        elif mode == 'reuse_evidence':
            row.update(_evidence_check(root, check, context_inputs))
        elif runner is not None:
            row.update(runner(context_inputs, check))
        else:
            row.update(_fresh_check(context_inputs, check))
        if row['status'] not in STATUSES:
            raise ValueError('Check runner returned an invalid status for ' + check['id'])
        rows.append(row)
    return rows


def _findings_reports(root, prep, context_inputs, policy, board_sha256):
    names = []
    for role in policy.get('findings_roles', []):
        rec = context_inputs.get(role)
        if rec is None:
            raise ValueError('findings role not among the declared inputs: ' + role)
        path = Path(rec['path'])
        report = json.loads(path.read_bytes())
        if report.get('board_sha256') != board_sha256:
            raise ValueError('Findings report belongs to another board: ' + rec['path'])
        report.setdefault('review_id', None)
        if report['review_id'] is None:
            from .tasks import review_id
            report.pop('review_id')
            report['review_id'] = review_id(report)
        TaskStore.validate(report)
        name = role + '-findings.json'
        (prep / name).write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        names.append(name)
    return names


def _views3d_files(root, prep, context_inputs, policy, board_sha256):
    """Engine 3D evidence, a policy-declared input: rendered views plus the GLB model.

    Views are rendered once by the engine (``pcb render`` output is not byte
    deterministic) and then bound by hash, exactly like findings: the role's
    JSON lists each view with its root-relative path and sha256, and this
    re-checks every byte before the page may link it.  An optional ``model``
    entry carries the engine's GLB export for the interactive viewer and is
    re-checked the same way: a moved byte cancels the build, never the page.
    Returns ``{'views': [...], 'model': {...} | None}``.
    """
    role = policy.get('page', {}).get('views3d_role')
    if not role:
        return {'views': [], 'model': None}
    rec = context_inputs.get(role)
    if rec is None:
        raise ValueError('views3d role not among the declared inputs: ' + role)
    doc = json.loads(Path(rec['path']).read_bytes())
    if doc.get('schema_version') != 1:
        raise ValueError('views3d input declares no schema_version 1: ' + rec['path'])
    if doc.get('board_sha256') != board_sha256:
        raise ValueError('views3d views belong to another board: ' + rec['path'])
    depth = len(prep.relative_to(root).parts)
    views = []
    for v in doc.get('views', []):
        path = (root / v['path']).resolve()
        path.relative_to(root)
        if hashlib.sha256(path.read_bytes()).hexdigest() != v.get('sha256'):
            raise ValueError('views3d file hash moved: ' + v['path'])
        views.append({'id': v['id'], 'label': v.get('label', v['id']),
                      'sha256': v['sha256'], 'href': ('../' * depth) + v['path']})
    model = None
    m = doc.get('model')
    if m is not None:
        path = (root / m['path']).resolve()
        path.relative_to(root)
        if hashlib.sha256(path.read_bytes()).hexdigest() != m.get('sha256'):
            raise ValueError('views3d model hash moved: ' + m['path'])
        model = {'sha256': m['sha256'], 'href': ('../' * depth) + m['path'],
                 'name': Path(m['path']).name, 'note': m.get('note', '')}
    return {'views': views, 'model': model}


def build_preparation(root, context_path, policy, payload, publish=False, runner=None):
    root = Path(root).resolve()
    context = json.loads(Path(context_path).read_bytes())
    fingerprint = policy.get('pointer', 'preparation') + ':' + context['review_id']
    prep_id = context['review_id'] + '-PREP'
    payload_manifest = json.loads((Path(payload) / 'manifest.json').read_bytes())
    prep = root / 'preparations' / (prep_id + '-' + payload_manifest['fingerprint'][:12])
    context_inputs = {role: {'path': str((root / rec['path']).resolve()), 'sha256': rec['sha256']}
                      for role, rec in context['inputs'].items()}
    checks = run_checks(root, context_inputs, policy, runner=runner)
    prep.mkdir(parents=True, exist_ok=True)
    board_sha = context['inputs'].get('board', {}).get('sha256', '0' * 64)
    findings_names = _findings_reports(root, prep, context_inputs, policy, board_sha)
    workflow = state_mod.describe(
        dict(id=context['review_id'], fingerprint=payload_manifest['fingerprint'],
             inputs={role: {'sha256': rec['sha256']} for role, rec in context['inputs'].items()},
             automation=context.get('automation', {}),
             remaining_integration=context.get('remaining_integration', [])),
        checks, policy.get('gates'))
    findings = []
    for name in findings_names:
        report = json.loads((prep / name).read_bytes())
        findings.append(report)
    downloads = {role: context['inputs'][role] for role in policy.get('downloads', [])}
    board_blob = None
    board_path = context_inputs.get('board', {}).get('path', '')
    if policy.get('page', {}).get('board_view', True) and str(board_path).endswith('.kicad_pcb'):
        from . import boarddata
        board_blob = boarddata.board_view_blob(Path(board_path))
    findings_review = page_mod.merged_findings(findings, board_sha)
    views3d = _views3d_files(root, prep, context_inputs, policy, board_sha)
    if board_blob is not None and findings_review is not None:
        ox, oy = board_blob['origin']
        for f in findings_review['findings']:
            # Findings bounds are authored in board coordinates; the page draws in board-origin space.
            b = f.get('bounds')
            if b and f.get('bounds_space') != 'origin':
                f['bounds'] = [b[0] - ox, b[1] - oy, b[2] - ox, b[3] - oy]
                f['bounds_space'] = 'origin'
    alias_names = [a for a in policy.get('page', {}).get('aliases', ('board-review.html',)) if a != 'review.html']
    source = dict(review_id=context['review_id'], kind=context['kind'], title=context.get('title'),
                  scope=context.get('scope', ''), fingerprint=payload_manifest['fingerprint'],
                  service='review-server')
    review_context = dict(
        schema_version=1, kind='review_context', review_id=context['review_id'],
        fingerprint=payload_manifest['fingerprint'], review_fingerprint=payload_manifest['fingerprint'],
        inputs=context['inputs'], findings=findings_names,
        scope=context.get('scope', ''), missing_inputs=context.get('missing_inputs', []),
        automation=context.get('automation', {}),
        remaining_integration=context.get('remaining_integration', []))
    data = page_mod.payload(root, prep, source, workflow, checks, findings,
                            context.get('missing_inputs', []), downloads,
                            board=board_blob, findings_review=findings_review,
                            views3d=views3d)
    page_mod.write(root, prep, data, alias_names=alias_names)
    layout = policy.get('page', {}).get('layout', 'combined')
    if layout != 'combined' and 'board-review.html' not in alias_names:
        stub = ('<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=review.html">'
                '<p><a href="review.html">Open the current review</a></p>')
        (prep / 'board-review.html').write_text(stub, encoding='utf-8')
    (prep / 'gate-status.json').write_text(json.dumps(
        [dict(c) for c in checks], indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    (prep / 'review-context.json').write_text(json.dumps(review_context, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    (prep / 'release-workflow.json').write_text(json.dumps(workflow, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    from . import preflight
    checks_record = preflight.initial(context, policy, payload_manifest['fingerprint'])
    checks_record['page_sha256'] = hashlib.sha256((prep / 'review.html').read_bytes()).hexdigest()
    (prep / 'review-build-checks.json').write_text(
        json.dumps(checks_record, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    manifest = dict(schema_version=1, kind='preparation',
                    files={p.relative_to(prep).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                           for p in sorted(prep.rglob('*'))
                           if p.is_file() and p.name != 'manifest.json'},
                    combined_review=True)
    (prep / 'manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return prep

"""Preparation builder: turn a bound delivery context into an immutable review.

The preparation folder is the unit of review: ``review-context.json`` (what the
review *is*), ``gate-status.json`` (what every policy check concluded, or
explicitly did not), ``review.html`` (the rendered review), alias pages, the
findings reports the policy named, and a ``manifest.json`` hashing every byte.
Statuses come only from declared check modes -- ``fresh_drc``/``fresh_gate``
re-run the KiCad gate, ``reuse_evidence`` binds a declared input JSON,
``fresh_identity`` re-hashes every declared input against its pin (the
"Source and identity" gate's check: the binding proof, as a check row),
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


def _identity_check(root, context_inputs):
    """Re-hash every declared input against its pin, at build time.

    The 'Source and identity' gate was defined with no check mode that could
    verify it (measured 2026-11-02: G0 sat pending forever with zero checks),
    yet identity is the one thing this pipeline already proves, by hash binding.
    This is that proof as a check row: any delivered copy whose sha256 moved
    from its record is a failed gate, not a pass."""
    import hashlib
    from pathlib import Path as _Path
    if not context_inputs:
        raise ValueError('fresh_identity needs declared inputs')
    moved = []
    for role in sorted(context_inputs):
        rec = context_inputs[role]
        actual = hashlib.sha256(_Path(rec['path']).read_bytes()).hexdigest()
        if actual != rec['sha256']:
            moved.append(role)
    if moved:
        return {'status': 'failed',
                'finding': '%d input(s) no longer hash-bound: %s' % (len(moved), ', '.join(moved))}
    return {'status': 'passed',
            'finding': '%d declared input(s) hash-bound at build time' % len(context_inputs)}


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
        elif mode == 'fresh_identity':
            row.update(_identity_check(root, context_inputs))
        elif runner is not None:
            row.update(runner(context_inputs, check))
        else:
            row.update(_fresh_check(context_inputs, check))
        if row['status'] not in STATUSES:
            raise ValueError('Check runner returned an invalid status for ' + check['id'])
        rows.append(row)
    return rows


LEDGER_FILE = 'product-ledger.json'


def _feature(row):
    return {key: row[key] for key in ('id', 'area', 'statement', 'priority', 'status',
                                      'status_text') if key in row}


def ledger_view(policy, ledger_path=None):
    """Opt-in product-ledger rows per gate (``page.ledger``; ``docs/plan.md`` Phase 9).

    ``page.ledger`` is ``true`` when the policy's gate ids are the ledger's own
    (G0-G6), or ``{"gates": {"<policy gate id>": "<ledger gate>" | [...]}}`` to
    map them explicitly.  Returns ``None`` when the policy does not opt in, else
    ``(checks, per_gate, unmapped)``:

    - ``checks``: one ``not_verified`` row per MUST feature of a mapped ledger
      gate that this checkout has not built, under the policy gate -- a gate
      cannot read as passed while a requirement it carries is unbuilt;
    - ``per_gate``: ``{policy gate: {'ledger_gates': [...], 'features': [...]}}``;
    - ``unmapped``: ledger gates no policy gate maps, with their features --
      listed, never dropped.
    """
    spec = policy.get('page', {}).get('ledger')
    if not spec:
        return None
    from .. import ledger as ledger_mod
    ledger = ledger_mod.load(ledger_path) if ledger_path is not None else ledger_mod.load()
    policy_gates = [g['id'] for g in policy.get('gates', [])]
    if spec is True:
        mapping = {g: [g] for g in policy_gates if g in ledger_mod.GATES}
    elif isinstance(spec, dict) and set(spec) <= {'gates'} \
            and isinstance(spec.get('gates'), dict):
        mapping = {g: ([v] if isinstance(v, str) else list(v))
                   for g, v in spec['gates'].items()}
    else:
        raise ValueError('page.ledger must be true or {"gates": {policy gate: ledger gate}}')
    claimed = {}
    for gate, targets in mapping.items():
        if gate not in policy_gates:
            raise ValueError('page.ledger maps an undeclared policy gate: ' + str(gate))
        for target in targets:
            if target not in ledger_mod.GATES:
                raise ValueError('page.ledger names an unknown ledger gate: ' + str(target))
            if target in claimed:
                raise ValueError('ledger gate %s is mapped by both %s and %s'
                                 % (target, claimed[target], gate))
            claimed[target] = gate
    grouped = ledger_mod.by_gate(ledger)
    titles = {g['id']: g['title'] for g in ledger['gates']}
    checks, per_gate = [], {}
    for gate in policy_gates:
        targets = mapping.get(gate, [])
        rows = [row for target in targets for row in grouped[target]]
        per_gate[gate] = {'ledger_gates': targets, 'features': [_feature(r) for r in rows]}
        for row in rows:
            if row['priority'] == 'MUST' and row['status'] != 'done':
                checks.append({'id': 'ledger:' + row['id'], 'gate': gate,
                               'title': row['id'] + ' · ' + row['statement'],
                               'status': 'not_verified', 'source': 'product_ledger',
                               'finding': 'Required by the product ledger; not built in this '
                                          'toolchain: ' + row['status_text']})
    unmapped = [{'id': g, 'title': titles[g], 'features': [_feature(r) for r in grouped[g]]}
                for g in ledger_mod.GATES if g not in claimed and grouped[g]]
    return checks, per_gate, unmapped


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
    """Engine 3D evidence, a policy-declared input: the interactive GLB model.

    The still-rendered view PNGs of the first 3D evidence are retired
    (2026-10-31): the GLB viewer supersedes them, and a bound still nobody
    displays is exactly the kind of stale evidence a preparation must not
    carry.  A views3d record that still lists rendered views fails the build
    loudly; its producer must regenerate the record.  The ``model`` entry
    carries the engine's GLB export and is hash- and board-bound like every
    evidence input: a moved byte cancels the build, never the page.
    Returns ``{'views': [], 'model': {...} | None, 'families': {ref: family} | None}``.
    """
    role = policy.get('page', {}).get('views3d_role')
    if not role:
        return {'views': [], 'model': None, 'families': None}
    rec = context_inputs.get(role)
    if rec is None:
        raise ValueError('views3d role not among the declared inputs: ' + role)
    doc = json.loads(Path(rec['path']).read_bytes())
    if doc.get('schema_version') != 1:
        raise ValueError('views3d input declares no schema_version 1: ' + rec['path'])
    if doc.get('board_sha256') != board_sha256:
        raise ValueError('views3d views belong to another board: ' + rec['path'])
    if doc.get('views'):
        raise ValueError('retired rendered views still bound in ' + rec['path']
                         + ': regenerate the views3d record; the GLB viewer supersedes them')
    depth = len(prep.relative_to(root).parts)
    views = []
    model_rec = doc.get('model')
    if model_rec is None:
        return {'views': [], 'model': None, 'families': None}
    path = (root / model_rec['path']).resolve()
    path.relative_to(root)
    if hashlib.sha256(path.read_bytes()).hexdigest() != model_rec.get('sha256'):
        raise ValueError('views3d model hash moved: ' + model_rec['path'])
    model = {'sha256': model_rec['sha256'], 'href': ('../' * depth) + model_rec['path'],
             'name': Path(model_rec['path']).name, 'note': model_rec.get('note', '')}
    # The rendered-coverage numbers ride with the model: the viewer's panel
    # states honestly how many placements the current model set renders (the
    # law: a board whose parts did not render is never silently shown done).
    coverage = doc.get('coverage') or {}
    # The reference -> family map is optional (an older record has none) but,
    # when present, bound like every evidence input: a moved byte cancels the
    # build.  The page embeds it, so the viewer rotates every instance of a
    # model from one selection without any extra fetch surface.
    families = None
    fam_rec = doc.get('families')
    if fam_rec is not None:
        fam_path = (root / fam_rec['path']).resolve()
        fam_path.relative_to(root)
        if hashlib.sha256(fam_path.read_bytes()).hexdigest() != fam_rec.get('sha256'):
            raise ValueError('views3d families hash moved: ' + fam_rec['path'])
        fam_doc = json.loads(fam_path.read_bytes())
        if fam_doc.get('schema_version') != 1:
            raise ValueError('views3d families file declares no schema_version 1: ' + fam_rec['path'])
        if fam_doc.get('model_sha256') != model_rec.get('sha256'):
            raise ValueError('views3d families file was built against another GLB: ' + fam_rec['path'])
        families = {'refs': fam_doc.get('families') or {},
                    'board_pivots': fam_doc.get('board_pivots') or {},
                    'board_origins': fam_doc.get('board_origins') or {}}
    provenance={}
    if doc.get('source_kind')=='step_assembly':
        for role in ('source_step','alignment'):
            bound=doc.get(role) or {};name=bound.get('path')
            if not name:raise ValueError('STEP views3d missing '+role)
            linked=(root/name).resolve();linked.relative_to(root)
            if hashlib.sha256(linked.read_bytes()).hexdigest()!=bound.get('sha256'):
                raise ValueError('STEP views3d '+role+' hash moved: '+name)
            provenance[role]={'href':('../'*depth)+name,'sha256':bound['sha256'],'name':Path(name).name}
        proof=json.loads((root/doc['alignment']['path']).read_bytes())
        if (proof.get('board_sha256')!=board_sha256 or proof.get('model_sha256')!=model_rec['sha256']
                or proof.get('step_sha256')!=doc['source_step']['sha256']):
            raise ValueError('STEP alignment evidence belongs to different inputs')
        provenance['source_kind']='step_assembly'
    return {'views': views, 'model': model, 'families': families, **provenance,
            'coverage': coverage,
            'rows': doc.get('rows') or []}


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
    ledger = ledger_view(policy)
    if ledger is not None:
        checks = checks + ledger[0]
    prep.mkdir(parents=True, exist_ok=True)
    board_sha = context['inputs'].get('board', {}).get('sha256', '0' * 64)
    findings_names = _findings_reports(root, prep, context_inputs, policy, board_sha)
    from . import drc_findings
    native_names, native_downloads = drc_findings.persist(
        root, prep, checks, context_inputs.get('board', {}).get('path'), board_sha)
    findings_names.extend(native_names)
    workflow = state_mod.describe(
        dict(id=context['review_id'], fingerprint=payload_manifest['fingerprint'],
             inputs={role: {'sha256': rec['sha256']} for role, rec in context['inputs'].items()},
             automation=context.get('automation', {}),
             remaining_integration=context.get('remaining_integration', [])),
        checks, policy.get('gates'))
    if ledger is not None:
        # The ledger the gates were judged against travels with the review:
        # copied into the preparation, so its manifest -- and every later
        # ``kfr review verify`` -- re-checks these exact bytes.
        from .. import ledger as ledger_mod
        (prep / LEDGER_FILE).write_bytes(ledger_mod.LEDGER.read_bytes())
        for gate in workflow['gates']:
            gate.update(ledger[1].get(gate['id'], {'ledger_gates': [], 'features': []}))
        workflow['ledger'] = {'file': LEDGER_FILE, 'sha256': ledger_mod.sha256(),
                              'unmapped': ledger[2]}
    findings = []
    for name in findings_names:
        report = json.loads((prep / name).read_bytes())
        findings.append(report)
    downloads = {role: context['inputs'][role] for role in policy.get('downloads', [])}
    downloads.update(native_downloads)
    board_blob = None
    board_path = context_inputs.get('board', {}).get('path', '')
    views3d = _views3d_files(root, prep, context_inputs, policy, board_sha)
    if policy.get('page', {}).get('board_view', True) and str(board_path).endswith('.kicad_pcb'):
        from . import boarddata
        projections={r['reference']:[[(float(x),-float(y)) for x,y in ring] for ring in r['body_outline_step_mm']]
                     for r in (views3d or {}).get('rows',[]) if r.get('body_outline_step_mm')}
        board_blob = boarddata.board_view_blob(Path(board_path),body_projections=projections,
            body_layer_fallback=policy.get('page', {}).get('body_layer_fallback'))
        # The blob's identity: every page consumer (COMPONENT_REVIEW binding,
        # the 3D rotation card's BOARD3D_DATA) binds to this sha like the
        # pointer's download binding does.
        board_blob['board_sha256'] = board_sha
    findings_review = page_mod.merged_findings(findings, board_sha)
    if board_blob is not None and findings_review is not None:
        ox, oy = board_blob['origin']
        for f in findings_review['findings']:
            # Findings bounds are authored in board coordinates; the page draws in board-origin space.
            b = f.get('bounds')
            if b and f.get('bounds_space') != 'origin':
                f['bounds'] = [b[0] - ox, b[1] - oy, b[2] - ox, b[3] - oy]
                if f.get('location'):
                    f['location'] = dict(f['location'])
                    if f['location'].get('bounds'):
                        f['location']['bounds'] = list(f['bounds'])
                    if f['location'].get('markers'):
                        f['location']['markers'] = [dict(m, x=m['x']-ox, y=m['y']-oy)
                                                     for m in f['location']['markers']]
                f['bounds_space'] = 'origin'
        # The projection changed the merged review's bytes, so its self-hash
        # must be recomputed: the task store validates review_id against the
        # content (measured: a routing_detour with top-level bounds made the
        # successor registration fail "Invalid review fingerprint").
        from .tasks import review_id as _review_id
        findings_review['review_id'] = _review_id(findings_review)
    alias_names = [a for a in policy.get('page', {}).get('aliases', ('board-review.html',)) if a != 'review.html']
    kicad_review_doc = None
    kicad_rec = context_inputs.get('kicad_review')
    if kicad_rec is not None:
        from . import kicad_review
        doc = json.loads(Path(kicad_rec['path']).read_bytes())
        manifest, prefix = kicad_review.verify_doc(
            root, doc,
            board_sha=context['inputs']['board']['sha256'],
            schematic_sha=context['inputs']['schematic']['sha256'])
        kicad_review_doc = {'archive': doc['archive'],
                            'project': manifest['project'],
                            'identity': doc.get('identity', {}),
                            'proofs': doc.get('proofs', {}),
                            'proofed': bool(doc.get('proofs')),
                            'source_id': doc.get('source_id', context['review_id'])}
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
                            views3d=views3d, kicad_review=kicad_review_doc)
    work_role = policy.get('page', {}).get('work_update_role')
    if work_role:
        from . import work_update
        rec = context_inputs.get(work_role)
        if rec is None:
            raise ValueError('Work-update role is not a declared input')
        update = work_update.load(root, Path(rec['path']), context['review_id'],
                                  {'board_sha256': board_sha,
                                   'schematic_sha256': context['inputs']['schematic']['sha256']})
        work_update.validate_findings(update, findings_review or {'findings': []})
        data['work_update'] = update
    if policy.get('page', {}).get('release_steps'):
        review_context['release_steps'] = list(policy['page']['release_steps'])
    data['checklist_context'] = review_context
    schematic_role = policy.get('page', {}).get('schematic_role')
    if schematic_role:
        from . import schematic as schematic_review
        rec = context_inputs.get(schematic_role)
        if rec is None:
            raise ValueError('Schematic review role is not a declared input')
        data['schematic_review'] = schematic_review.load(
            root, rec['path'], context['inputs']['schematic']['sha256'])
        from . import schematic_workspace
        schematic_workspace.write(root, prep, data)
        data['schematic_workspace_href'] = 'schematic-review.html'
    workbench_href = None
    if policy.get('page', {}).get('workbench'):
        # Opt-in second page of this preparation; written before the manifest
        # so it is hash-bound like every other file here.
        from . import workbench
        workbench.write(root, prep, data, workbench.model(context_inputs, policy, data))
        workbench_href = workbench.PAGE_NAME
    page_mod.write(root, prep, data, alias_names=alias_names, workbench_href=workbench_href)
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

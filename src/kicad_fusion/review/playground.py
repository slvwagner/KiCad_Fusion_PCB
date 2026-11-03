"""Derive a data-only review playground from an electronics project.

The playground is an **evidence directory**, never a tool directory.  Its only
contents are the electronics inputs (a KiCad project, optionally the Fusion
archive), the derived board/package/3D/findings evidence, and the generated
review delivery.  Every JSON structure in it -- the source contract, the
policy, the findings envelope, the provenance manifest -- is written by this
module.  A scan at the end refuses if any executable/script file leaked into the
playground, so "data on the drive, tooling in the repo" is enforced rather than
stated.

Inputs are data and stay unmodified.  ``strip_copper`` derives a second board
inside the playground; the source project is never edited.  The review itself
is built by the same ``review.build`` / ``review.prepare`` path as any other
review, so a playground cannot invent a weaker verdict.
"""

import hashlib
import math
import json
import re
import shutil
from pathlib import Path

# What counts as electronics data when a project is copied.  Anything else in
# the source tree (scripts, logs, notes, caches) is deliberately not carried:
# the playground must not become a second tool directory.
ELECTRONICS_SUFFIXES = {
    '.kicad_pro', '.kicad_pcb', '.kicad_sch', '.kicad_sym', '.kicad_mod',
    '.kicad_dru', '.kicad_wks', '.sch', '.step', '.stp', '.wrl',
}
ELECTRONICS_NAMES = {'fp-lib-table', 'sym-lib-table', 'pad-projection.json'}
TOOLING_SUFFIXES = {
    '.py', '.js', '.mjs', '.cjs', '.ts', '.sh', '.ps1', '.bat', '.cmd',
    '.rb', '.pl', '.jar', '.exe', '.dll',
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _empty_root(root):
    root = Path(root).resolve()
    if root.exists() and any(root.iterdir()):
        raise ValueError('The playground root must be new or empty: ' + str(root))
    root.mkdir(parents=True, exist_ok=True)
    return root


def copy_electronics(source, target):
    """Copy only electronics files; return the relative names copied.

    This is the data/tooling boundary in one function.  A project's scripts,
    logs and caches are not electronics data and do not travel.
    """
    source, target = Path(source).resolve(), Path(target).resolve()
    copied = []
    for path in sorted(source.rglob('*')):
        if not path.is_file():
            continue
        if path.suffix.lower() not in ELECTRONICS_SUFFIXES \
                and path.name not in ELECTRONICS_NAMES:
            continue
        relative = path.relative_to(source)
        out = target / relative
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, out)
        if sha(out) != sha(path):
            raise ValueError('Copied electronics file changed: ' + relative.as_posix())
        copied.append(relative.as_posix())
    return copied


def project_entrypoints(project):
    """(board, root schematic, project file) from a KiCad project directory."""
    project = Path(project).resolve()
    boards = sorted(project.glob('*.kicad_pcb'))
    pros = sorted(project.glob('*.kicad_pro'))
    if len(boards) != 1:
        raise ValueError('The project must carry exactly one board; got %d: %s'
                         % (len(boards), ', '.join(p.name for p in boards)))
    if len(pros) != 1:
        raise ValueError('The project must carry exactly one .kicad_pro; got %d: %s'
                         % (len(pros), ', '.join(p.name for p in pros)))
    board, pro = boards[0], pros[0]
    root_schematic = pro.with_suffix('.kicad_sch')
    if not root_schematic.is_file():
        candidates = sorted(project.glob('*.kicad_sch'))
        if not candidates:
            raise ValueError('The project carries no root .kicad_sch')
        root_schematic = candidates[0]
    return board, root_schematic, pro


def scan_tooling(root):
    """Relative script/executable files in the playground.  Empty is the law."""
    root = Path(root).resolve()
    found = []
    for path in sorted(root.rglob('*')):
        if path.is_file() and path.suffix.lower() in TOOLING_SUFFIXES:
            found.append(path.relative_to(root).as_posix())
    return found


def _slug(value):
    keep = ''.join(c.lower() if c.isalnum() else '-' for c in value)
    return '-'.join(part for part in keep.split('-') if part)


def _write_json(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=False) + '\n',
                          encoding='utf-8')


def _findings_report(board_sha, scope):
    from .. import env
    try:
        engine = 'KiCad ' + env.kicad_version()
    except Exception:
        engine = 'KiCad (version not reported)'
    report = {'schema_version': 1, 'board_sha256': board_sha, 'engine': engine,
              'findings': [], 'input_hashes': {}, 'scope': scope}
    from .tasks import review_id
    report['review_id'] = review_id(report)
    return report


def _policy(board_view=True):
    """The generic playground policy; no board name, rule or threshold."""
    return {
        'schema_version': 1,
        'gates': [
            {'id': 'R0', 'title': 'Source and identity'},
            {'id': 'R1', 'title': 'Routing state'},
        ],
        'checks': [
            {'id': 'source_identity', 'gate': 'R0', 'mode': 'fresh_identity',
             'description': 'every declared input re-hashed against its pin at build time'},
            {'id': 'kicad_drc', 'gate': 'R1', 'mode': 'fresh_drc',
             'description': 'engine DRC on the review board'},
        ],
        'findings_roles': ['findings'],
        'downloads': ['board', 'schematic', 'kicad_package'],
        'page': {'layout': 'combined', 'aliases': ['board-review.html'],
                 'views3d_role': 'views3d'},
        'pointer': 'releases/current-review.json',
        'stale_prefixes': ['preparations/'],
    }


def _publish(root, review_project, review_board, review_schematic, *, review_id,
             title, scope, findings_report, config, evidence_dir,
             source_schematic_sha=None):
    """Package, bind and publish one review revision of a playground.

    Shared by :func:`derive` and :func:`rebind`, so a re-bound playground is
    built by exactly the path that built the first one.  Every revision gets
    its own ``evidence_dir``: an earlier revision's package and findings are
    the bytes its delivery was bound to, and are never overwritten.
    """
    from . import board3d, build as review_build, checks, kicad_package, prepare as review_prepare

    evidence = root / evidence_dir
    evidence.mkdir(parents=True, exist_ok=True)
    package_doc, _package_audit = kicad_package.build(
        root, review_project,
        out_zip=evidence_dir + '/kicad_package.zip',
        doc_path=evidence_dir + '/kicad-review.json',
        source_id=review_id,
        derived_from_schematic_sha=source_schematic_sha)

    board_rel = review_board.relative_to(root).as_posix()
    schematic_rel = review_schematic.relative_to(root).as_posix()
    findings_rel = evidence_dir + '/findings.json'
    _write_json(root / findings_rel, findings_report)

    policy = _policy()
    if config.get('no_3d'):
        policy['page'].pop('views3d_role', None)
    _write_json(root / 'review-policy.json', policy)

    inputs = {
        'board': {'path': board_rel, 'sha256': sha(review_board)},
        'schematic': {'path': schematic_rel, 'sha256': sha(review_schematic)},
        'kicad_package': {'path': package_doc['archive']['path'],
                          'sha256': package_doc['archive']['sha256']},
        'kicad_review': {'path': evidence_dir + '/kicad-review.json',
                         'sha256': sha(root / evidence_dir / 'kicad-review.json')},
        'findings': {'path': findings_rel,
                     'sha256': sha(root / findings_rel)},
    }
    contract = {
        'schema_version': 1, 'review_id': review_id, 'kind': 'trial',
        'title': title, 'scope': scope, 'missing_inputs': [],
        'inputs': inputs,
        'evidence_binding': {'board_sha256': inputs['board']['sha256'],
                             'schematic_sha256': inputs['schematic']['sha256']},
        'policy': {'path': 'review-policy.json',
                   'sha256': sha(root / 'review-policy.json')},
    }
    _write_json(root / 'review-source.json', contract)

    views3d = None
    if not config.get('no_3d'):
        try:
            record = board3d.build(root, board_path=str(review_board),
                                   source_name='review-source.json')
            views3d = {'rows': len(record['rows']),
                       'model': record.get('model')}
        except Exception as error:  # no 3D models is a state, not a dead page
            views3d = {'error': str(error)}
            _write_json(evidence / 'views3d-error.json', {'error': str(error)})
            policy['page'].pop('views3d_role', None)
            _write_json(root / 'review-policy.json', policy)
            contract = json.loads((root / 'review-source.json').read_text(encoding='utf-8'))
            contract['policy']['sha256'] = sha(root / 'review-policy.json')
            _write_json(root / 'review-source.json', contract)

    result = review_build.build(
        root, 'review-source.json',
        publish=not config.get('no_publish', False),
        prepare=lambda r, c, p, pl, publish=False: review_prepare.build_preparation(
            r, c, p, pl, publish=publish, runner=checks.kicad_runner))
    return inputs, views3d, result


_NET_IN_ITEM = re.compile(r'\[([^\]]+)\]')


# KiCad writes "PTH pad 6 [...] of J4" and "Pad 6 [...] of J1 on B.Cu".
_PAD_IN_ITEM = re.compile(r'\bpad (\S+) \[[^\]]*\] of (\S+)', re.IGNORECASE)
_LAYER_IN_ITEM = re.compile(r'\bon ([FB])\.Cu\b')
# The page's connection legend: gold = diagnostic line between points (not a
# route), red = inspected endpoints, blue = the pads; bodies are drawn dashed.
_AIR_WIRE = '#ffd17b'
_END = '#ff5d7a'
_PAD = '#80baff'


def open_connection_findings(drc, board_sha, scope, board=None):
    """A ``native_open`` findings envelope for every open connection of a DRC report.

    One finding per ``unconnected_items`` row, drawn the way the page draws
    connection findings: each pad marked with its real land shape
    (``lands``), each component it belongs to outlined (``bodies``), and a
    straight gold air-wire between the two ends (``route_svg``) -- a
    diagnostic line, never a route to apply.  Geometry is in the 2D view's
    frame (board millimetres shifted by the blob's ``origin``); raw engine
    coordinates land off the board.  A zone item carries no usable position
    -- the engine reports the zone's anchor, not the island -- so a
    zone-to-zone row is listed without geometry rather than drawn at a
    made-up point.  The list is the engine's, and its cap is reported.
    """
    from .boarddata import board_view_blob, pad_marks
    rows = drc.get('unconnected_items') or []
    blob = board_view_blob(board) if board is not None else None
    origin = blob['origin'] if blob else (0.0, 0.0)
    components = {c['reference']: c for c in (blob or {}).get('components', [])}
    wanted = {(m.group(2), m.group(1)) for row in rows for i in row.get('items') or []
              for m in [_PAD_IN_ITEM.search(i.get('description', ''))] if m}
    marks = pad_marks(board, wanted, origin) if board is not None else {}
    findings = []
    for index, row in enumerate(rows, 1):
        items = row.get('items') or []
        names = [i.get('description', '') for i in items]
        nets = sorted({n for d in names for n in _NET_IN_ITEM.findall(d)})
        ends, lands, refs, layers = [], [], [], set()
        for item in items:
            text = item.get('description', '')
            if text.startswith('Zone '):
                continue
            pad = _PAD_IN_ITEM.search(text)
            mark = marks.get((pad.group(2), pad.group(1))) if pad else None
            if mark:
                ends.append(tuple(mark['center']))
                lands.append({'reference': pad.group(2), 'pad': pad.group(1),
                              'svg': '<g fill="%s" fill-opacity=".35" stroke="%s" '
                                     'stroke-width=".12">%s</g>' % (_PAD, _PAD, mark['svg'])})
                refs.append(pad.group(2))
                layers.update({'top': 'F.Cu', 'bottom': 'B.Cu'}[f] for f in mark['faces'])
            else:
                ends.append((round(item['pos']['x'] - origin[0], 4),
                             round(item['pos']['y'] - origin[1], 4)))
            layer = _LAYER_IN_ITEM.search(text)
            if layer:
                layers.add(layer.group(1) + '.Cu')
        refs = sorted(set(refs), key=refs.index)
        finding = {
            'id': 'open-%02d-%s' % (index, _slug(' '.join(nets)) or 'net'),
            'title': 'Open connection: ' + (', '.join(nets) or 'unnamed net'),
            'kind': 'native_open',
            'severity': 'error',
            'status': 'open',
            'references': refs,
            'description': ' -> '.join(names) + ('' if ends else
                ' (zone island: the engine reports no position for the island)'),
            'score': None,
        }
        if ends:
            bodies = []
            boxes = [p for p in ends]
            for ref in refs:
                comp = components.get(ref)
                if not comp:
                    continue
                b = comp['bounds']
                boxes += [(b[0], b[1]), (b[2], b[3])]
                bodies.append({'reference': ref, 'svg':
                    '<rect x="%.3f" y="%.3f" width="%.3f" height="%.3f" fill="none" '
                    'stroke="%s" stroke-width=".18" stroke-dasharray=".6 .35"/>'
                    % (b[0] - .3, b[1] - .3, b[2] - b[0] + .6, b[3] - b[1] + .6, _PAD)})
            line = ''
            if len(ends) == 2:
                (x1, y1), (x2, y2) = ends
                line = ('<line x1="%.3f" y1="%.3f" x2="%.3f" y2="%.3f" stroke="%s" '
                        'stroke-width=".3" stroke-dasharray="1 .6" stroke-linecap="round"/>'
                        % (x1, y1, x2, y2, _AIR_WIRE))
            dots = ''.join('<circle cx="%.3f" cy="%.3f" r=".35" fill="%s"/>' % (x, y, _END)
                           for x, y in ends)
            xs = [p[0] for p in boxes]
            ys = [p[1] for p in boxes]
            finding.update({
                'location': {'side': 'top', 'both_faces': True,
                             'bounds': [min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1]},
                'connection': {'layers': sorted(layers) or ['copper'],
                               'air_wire_mm': round(math.dist(*ends), 3) if len(ends) == 2 else None,
                               'endpoints': [list(p) for p in ends]},
                'route_svg': line + dots,
                'lands': lands,
                'bodies': bodies,
            })
        findings.append(finding)
    report = {'schema_version': 1, 'board_sha256': board_sha,
              'engine': 'KiCad ' + str(drc.get('kicad_version') or '(version not reported)'),
              'findings': findings, 'input_hashes': {}, 'scope': scope,
              'list_capped': len(rows) >= 499}
    from .tasks import review_id
    report['review_id'] = review_id(report)
    return report


def rebind(config):
    """Re-publish an existing playground against a project inside it.

    The routing stage writes its accepted board into a project directory in
    the playground (``project-routed/``); this binds the review to that
    project as a new revision -- its own evidence directory, a fresh engine
    DRC on the exact review board, the open connections as findings -- and
    publishes through the same :func:`_publish` path as :func:`derive`.
    Earlier revisions' evidence and deliveries are left as they are.
    """
    from ..fab import gate
    root = Path(config['root']).resolve()
    manifest_path = root / 'playground.json'
    if not manifest_path.is_file():
        raise ValueError('Not a playground (no playground.json): ' + str(root))
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    project = (root / config['rebind']).resolve()
    if root not in project.parents:
        raise ValueError('The rebound project must live inside the playground')
    board, schematic, _pro = project_entrypoints(project)
    stage = _slug(project.name)
    # Each rebind is its own revision directory: an earlier revision's
    # evidence is what its delivery was bound to and is never overwritten.
    number = len(manifest.get('revisions') or []) + 1
    evidence_dir = 'evidence/%s-r%d' % (stage, number)
    if (root / evidence_dir).exists():
        raise ValueError('Revision evidence already exists: ' + evidence_dir)
    (root / evidence_dir).mkdir(parents=True)
    drc_path = root / evidence_dir / 'drc.json'
    gate.run_drc(board, drc_path, refill_zones=True)
    if not drc_path.is_file():
        raise ValueError('DRC wrote no report for ' + str(board))
    drc = json.loads(drc_path.read_text(encoding='utf-8'))
    routing = None
    if config.get('routing'):
        routing_path = (root / config['routing']).resolve()
        routing_doc = json.loads(routing_path.read_text(encoding='utf-8'))
        if (routing_doc.get('output') or {}).get('sha256') != sha(board):
            raise ValueError('The routing report does not name the rebound board')
        routing = {'path': routing_path.relative_to(root).as_posix(),
                   'sha256': sha(routing_path), 'verdict': routing_doc.get('verdict')}
    opens = len(drc.get('unconnected_items') or [])
    review_id = config.get('review_id') or manifest['review_id']
    title = config.get('title') or (board.stem + ' — routed review playground')
    scope = config.get('scope') or (
        'Routed revision of the playground: the general router re-routed the stripped '
        'board under the two-truths gate. %d open connection(s) remain and are listed '
        'as findings; routing is not complete and nothing here is fabrication-ready.'
        % opens)
    findings = open_connection_findings(drc, sha(board), scope, board=board)
    inputs, views3d, result = _publish(
        root, project, board, schematic, review_id=review_id, title=title,
        scope=scope, findings_report=findings, config=config,
        evidence_dir=evidence_dir)
    tooling = scan_tooling(root)
    if tooling:
        raise ValueError('The playground must hold data only; tooling files found: '
                         + ', '.join(tooling))
    revision = {'stage': stage, 'board': inputs['board'], 'schematic': inputs['schematic'],
                'kicad_package': inputs['kicad_package'], 'routing': routing,
                'drc': {'path': drc_path.relative_to(root).as_posix(), 'sha256': sha(drc_path),
                        'unconnected': opens,
                        'violations': len(drc.get('violations') or [])},
                'views3d': views3d, 'review': result}
    manifest.setdefault('revisions', []).append(revision)
    manifest.update(board=inputs['board'], schematic=inputs['schematic'],
                    kicad_package=inputs['kicad_package'], views3d=views3d, review=result,
                    tooling_files=tooling,
                    data_files=sum(1 for p in root.rglob('*') if p.is_file()))
    _write_json(manifest_path, manifest)
    return revision


def derive(config):
    """Build a data-only playground; return its provenance and review result."""
    from ..autoroute import boards as autoroute_boards

    root = _empty_root(config['root'])
    project_input = config.get('project')
    fusion_input = config.get('fusion')
    if not project_input and not fusion_input:
        raise ValueError('A playground needs a --project or a --fusion input')
    if project_input:
        source = Path(project_input).resolve()
        if not source.is_dir():
            raise ValueError('The source project is not a directory: ' + str(source))
        project = root / 'project'
        copied = copy_electronics(source, project)
    else:
        # Fusion-only: compose the repository's own converter rather than
        # re-implementing it.  Its output is a normal KiCad project, so every
        # later step is identical to the project-input path.
        import argparse
        from .. import cli
        archive = Path(fusion_input).resolve()
        if not archive.is_file():
            raise ValueError('The Fusion archive is missing: ' + str(archive))
        project = root / 'project'
        project.parent.mkdir(parents=True, exist_ok=True)
        code = cli._convert(argparse.Namespace(
            archive=str(archive), outdir=str(project), name=None,
            parity=False, schematic_only=False))
        if code != 0:
            raise ValueError('Fusion conversion failed with exit ' + str(code))
        source = project
        copied = [p.relative_to(project).as_posix() for p in sorted(project.rglob('*'))
                  if p.is_file()]
    board, schematic, pro = project_entrypoints(project)

    fusion = None
    if fusion_input:
        fusion_source = Path(fusion_input).resolve()
        if not fusion_source.is_file():
            raise ValueError('The Fusion archive is missing: ' + str(fusion_source))
        fusion = root / 'input' / fusion_source.name
        fusion.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(fusion_source, fusion)
        fusion = {'path': fusion.relative_to(root).as_posix(), 'sha256': sha(fusion)}

    review_id = config.get('review_id') or (_slug(pro.stem) + '-playground')
    title = config.get('title') or (pro.stem + ' — review playground')
    bare = bool(config.get('strip_copper'))
    scope = config.get('scope') or (
        'Derived playground for the review and routing stage. '
        + ('All routed copper and copper pours have been removed; the review board '
           'is the bare starting point. ' if bare else '')
        + 'The source project and Fusion archive are immutable inputs.')

    review_project = project
    review_board, review_schematic = board, schematic
    strip_report = None
    if bare:
        review_project = root / 'project-bare'
        copy_electronics(source, review_project)
        target = review_project / board.name
        temp = review_project / ('.stripped-' + board.name)
        strip_report = autoroute_boards.strip_copper(target, temp)
        temp.replace(target)
        review_board = target
        _write_json(root / 'evidence' / 'strip-copper.json', strip_report)

    source_schematic_sha = None
    override = config.get('schematic')
    if override:
        origin = Path(override)
        if not origin.is_absolute():
            origin = source / origin
        if not origin.is_file():
            raise ValueError('The schematic override is missing: ' + str(origin))
        destination = review_project / origin.name
        shutil.copyfile(origin, destination)
        review_schematic = destination
        source_schematic_sha = sha(destination)

    inputs, views3d, result = _publish(
        root, review_project, review_board, review_schematic,
        review_id=review_id, title=title, scope=scope,
        findings_report=_findings_report(sha(review_board), scope),
        config=config, evidence_dir='evidence',
        source_schematic_sha=source_schematic_sha)

    tooling = scan_tooling(root)
    if tooling:
        raise ValueError('The playground must hold data only; tooling files found: '
                         + ', '.join(tooling))
    data_files = [p.relative_to(root).as_posix() for p in sorted(root.rglob('*'))
                  if p.is_file()]
    manifest = {
        'schema_version': 1,
        'review_id': review_id,
        'source_project': str(source),
        'source_files': copied,
        'fusion': fusion,
        'strip_copper': strip_report,
        'board': inputs['board'],
        'schematic': inputs['schematic'],
        'kicad_package': inputs['kicad_package'],
        'views3d': views3d,
        'review': result,
        'tooling_files': tooling,
        'data_files': len(data_files),
    }
    _write_json(root / 'playground.json', manifest)
    return manifest

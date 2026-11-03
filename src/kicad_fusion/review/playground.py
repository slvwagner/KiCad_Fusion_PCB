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
import json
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


def derive(config):
    """Build a data-only playground; return its provenance and review result."""
    from ..autoroute import boards as autoroute_boards
    from . import board3d, build as review_build, checks, kicad_package, prepare as review_prepare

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

    evidence = root / 'evidence'
    evidence.mkdir(parents=True, exist_ok=True)
    package_doc, package_audit = kicad_package.build(
        root, review_project,
        out_zip='evidence/kicad_package.zip',
        doc_path='evidence/kicad-review.json',
        source_id=review_id,
        derived_from_schematic_sha=source_schematic_sha)

    board_rel = review_board.relative_to(root).as_posix()
    schematic_rel = review_schematic.relative_to(root).as_posix()
    findings_rel = 'evidence/findings.json'
    _write_json(root / findings_rel,
                _findings_report(sha(review_board), scope))

    policy = _policy()
    if config.get('no_3d'):
        policy['page'].pop('views3d_role', None)
    _write_json(root / 'review-policy.json', policy)

    inputs = {
        'board': {'path': board_rel, 'sha256': sha(review_board)},
        'schematic': {'path': schematic_rel, 'sha256': sha(review_schematic)},
        'kicad_package': {'path': package_doc['archive']['path'],
                          'sha256': package_doc['archive']['sha256']},
        'kicad_review': {'path': 'evidence/kicad-review.json',
                         'sha256': sha(root / 'evidence/kicad-review.json')},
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
            _write_json(root / 'evidence' / 'views3d-error.json',
                        {'error': str(error)})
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

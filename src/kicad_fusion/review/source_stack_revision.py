"""Publish a revision whose board carries the design's own layer stack from its Fusion source.

A board converted before the importer carried the source stack over (or one read back from
KiCad on top of such a board) keeps KiCad's default stack and thickness. This writes the
Fusion design's layer stack table into the review's current board, layer for layer
(``board_thickness.with_source_stack``; the board thickness follows from it), as an ordinary
revision: a schematic revision with no change, a board revision folder whose board differs only
in its stack (``stack_board``: no net re-derived, no copper touched, DRC without refill), and the
publication -- checked and recorded like every other revision.

The source stack is preserved. A fabricator's confirmation of that stack is a
separate fact and stays ``not_verified``; no owner approval is inferred.

    python -m kicad_fusion.review.source_stack_revision --root ROOT --design input/DESIGN.f3z [--id NAME] [--publish]

Exit codes: 0 verified, 5 findings, 6 not verified, 2 refused or failed.
"""
import argparse
import json
from pathlib import Path
import sys
import time

from .. import env
from . import build as delivery
from .schematic_revision import sha


def stack_board(root, revision, design, output):
    """A board revision folder (``board-revision-report.json`` + ``project/``, the form
    ``schematic_revision`` takes with ``board_from_revision``) whose board is ``revision``'s with
    the design's layer stack and nothing else: no net is re-derived and no copper is touched
    (the general ``board_revision`` re-derives pad nets from the netlist, which on an imported
    project with hierarchical net names cut half the tracks). DRC runs without a refill."""
    from ..emit.fusion import FusionArchive
    from ..emit.linked_import import _run
    from ..fab import gate
    from ..autoroute import boards
    from .. import board_thickness
    from .playground import copy_electronics, project_entrypoints
    output = Path(output)
    if output.exists():
        raise ValueError('Output must be new')
    output.mkdir(parents=True)
    project = output / 'project'
    copy_electronics(Path(revision) / 'project', project)
    board, _sch, pro = project_entrypoints(project)
    original_project = pro.read_bytes()
    with FusionArchive(design) as archive:
        source_board = archive.board_bytes()
    before = board.read_bytes()
    text, record = board_thickness.with_source_stack(board.read_text(encoding='utf-8'), source_board)
    board.write_text(text, encoding='utf-8')
    record['design'] = dict(path=Path(design).resolve().relative_to(Path(root).resolve()).as_posix(), sha256=sha(design))
    drc_exit = _run([env.kicad_cli(), 'pcb', 'drc', '--schematic-parity', '--format', 'json', '--severity-all',
          '--exit-code-violations', '-o', output / 'drc.json', board], output / 'drc.log')
    if pro.read_bytes() != original_project:
        pro.write_bytes(original_project)
    report = dict(input_revision=str(Path(revision).resolve()), board_sha256=sha(board), board_sha256_before=sha_bytes(before),
                  project_rules_unchanged=sha(pro) == sha(Path(revision) / 'project' / pro.name),
                  added=[], removed=[], unconnected=boards.unconnected_count(board), routing='unchanged',
                  fusion='not_verified', fabrication='not_verified', source_stack=record,
                  drc_exit_code=drc_exit, drc=gate.parse_drc_report(output / 'drc.json'))
    if not report['project_rules_unchanged']:
        raise ValueError('Project rules changed')
    (output / 'source-stack.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
    (output / 'board-revision-report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


def sha_bytes(data):
    import hashlib
    return hashlib.sha256(data).hexdigest()


def run(root, design, name=None, publish=False):
    from . import schematic_revision
    root = Path(root).resolve(); design = Path(design)
    design = (root / design).resolve() if not design.is_absolute() else design.resolve()
    rel = design.relative_to(root).as_posix()
    cfg = json.loads((root / 'review-source.json').read_bytes())
    schematic = delivery.require_record(root, cfg['inputs']['schematic'])
    if cfg['inputs'].get('schematic_revision_plan'):
        sheet = json.loads(delivery.require_record(root, cfg['inputs']['schematic_revision_plan']).read_bytes())['sheet']
    else:
        sheet = schematic.name
    name = name or 'stack-' + time.strftime('%Y%m%d-%H%M%S')
    work = root / 'revisions' / name
    work.mkdir(parents=True, exist_ok=False)
    engineering = dict(change='board layer stack and thickness from %s sha256 %s' % (rel, sha(design)),
                       not_verified='fabricator confirmation of the stack')
    recipe = dict(id=name, review_title='Layer stack from %s' % design.name,
                  source=dict(path='review-source.json', sha256=sha(root / 'review-source.json')),
                  expected_version=env.kicad_version(), sheet=sheet, sheet_sha256=sha(schematic.parent / sheet),
                  parts=[], terminal_moves=[], net_prefix='', connector_contract={}, engineering=engineering)
    plans = root / 'spec' / 'revisions'; plans.mkdir(parents=True, exist_ok=True)
    recipe_path = plans / (name + '.json')
    recipe_path.write_text(json.dumps(recipe, indent=2), encoding='utf-8')
    built = work / 'schematic'
    schematic_revision.build(root, recipe_path, built.relative_to(root))
    board_out = (work / 'board').relative_to(root)
    report = dict(id=name, design=dict(path=rel, sha256=sha(design)),
                  board=stack_board(root, built, design, root / board_out))
    report['exit_code'] = result_code(report)
    recipe['board_from_revision'] = board_out.as_posix()
    recipe_path.write_text(json.dumps(recipe, indent=2), encoding='utf-8')
    if publish:
        out = work / 'published'
        schematic_revision.build(root, recipe_path, out.relative_to(root))
        report['publication'] = schematic_revision.publish(root, out.relative_to(root))
    (work / 'source-stack-report.json').write_text(json.dumps(report, indent=2, default=str), encoding='utf-8')
    return report


def result_code(report):
    """Preserve native findings and distinguish an artifact from verified output."""
    board = report['board']
    drc = board.get('drc', {})
    if (board.get('drc_exit_code') == 5 or drc.get('violations')
            or drc.get('unconnected_items') or drc.get('schematic_parity')):
        return 5
    if (board.get('drc_exit_code') != 0 or not drc.get('ok')
            or board.get('fusion') != 'verified' or board.get('fabrication') != 'verified'):
        return 6
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--root', required=True); ap.add_argument('--design', required=True)
    ap.add_argument('--id'); ap.add_argument('--publish', action='store_true')
    a = ap.parse_args(argv)
    try:
        report = run(a.root, a.design, a.id, a.publish)
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps({'error': str(error)})); return 2
    print(json.dumps(report, indent=2, default=str))
    return result_code(report)


if __name__ == '__main__':
    sys.exit(main())

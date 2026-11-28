"""Publish a revision whose KiCad project carries the component models of a source STEP assembly.

The 3D bodies a design has in Fusion reach KiCad only if the KiCad project holds them: each
part's own product is extracted from the supplied STEP assembly (``assembly_models.attach``:
placement checked against the board, one rigid frame shift of the whole board allowed and
reported, the product written with its attributes into ``<project>/models/``), and each
footprint names its model by ``${KIPRJMOD}/models/...``. The models then travel with the project
everywhere the project goes: the KiCad package, and the ground-truth revision, which pins every
model inside the project (``ir.design_truth.project_files``).

Like ``source_stack_revision`` this is an ordinary revision: a schematic revision with no change,
a board revision folder whose board differs only by the model assignments (no net re-derived, no
copper touched, DRC without refill), and the publication. A footprint that already has a model is
refused rather than overwritten. Model qualification (manufacturer data, seat, enclosure fit) is a
separate fact and stays ``not_verified``.

    python -m kicad_fusion.review.model_revision --root ROOT --step input/ASSEMBLY.step [--id NAME] [--publish]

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
from .source_stack_revision import result_code, sha_bytes


def models_board(root, revision, step, output):
    """A board revision folder whose board is ``revision``'s with the STEP assembly's models
    attached, and nothing else changed."""
    from ..emit.linked_import import _run
    from ..fab import gate
    from ..autoroute import boards
    from .assembly_models import attach
    from .playground import copy_electronics, project_entrypoints
    output = Path(output)
    if output.exists():
        raise ValueError('Output must be new')
    output.mkdir(parents=True)
    project = output / 'project'
    copy_electronics(Path(revision) / 'project', project)
    board, _sch, pro = project_entrypoints(project)
    original_project = pro.read_bytes()
    before = board.read_bytes()
    record = attach(board, step, output / 'models-report.json')
    record['step'] = dict(path=Path(step).resolve().relative_to(Path(root).resolve()).as_posix(), sha256=sha(step))
    drc_exit = _run([env.kicad_cli(), 'pcb', 'drc', '--schematic-parity', '--format', 'json', '--severity-all',
                     '--exit-code-violations', '-o', output / 'drc.json', board], output / 'drc.log')
    if pro.read_bytes() != original_project:
        pro.write_bytes(original_project)
    report = dict(input_revision=str(Path(revision).resolve()), board_sha256=sha(board), board_sha256_before=sha_bytes(before),
                  project_rules_unchanged=sha(pro) == sha(Path(revision) / 'project' / pro.name),
                  added=[], removed=[], unconnected=boards.unconnected_count(board), routing='unchanged',
                  fusion='not_verified', fabrication='not_verified', model_qualification='not_verified',
                  models=record, drc_exit_code=drc_exit, drc=gate.parse_drc_report(output / 'drc.json'))
    if not report['project_rules_unchanged']:
        raise ValueError('Project rules changed')
    (output / 'board-revision-report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


def run(root, step, name=None, publish=False):
    from . import schematic_revision
    root = Path(root).resolve(); step = Path(step)
    step = (root / step).resolve() if not step.is_absolute() else step.resolve()
    rel = step.relative_to(root).as_posix()
    cfg = json.loads((root / 'review-source.json').read_bytes())
    schematic = delivery.require_record(root, cfg['inputs']['schematic'])
    if cfg['inputs'].get('schematic_revision_plan'):
        sheet = json.loads(delivery.require_record(root, cfg['inputs']['schematic_revision_plan']).read_bytes())['sheet']
    else:
        sheet = schematic.name
    name = name or 'models-' + time.strftime('%Y%m%d-%H%M%S')
    work = root / 'revisions' / name
    work.mkdir(parents=True, exist_ok=False)
    engineering = dict(change='component models from %s sha256 %s into the KiCad project' % (rel, sha(step)),
                       not_verified='model qualification and enclosure fit')
    recipe = dict(id=name, review_title='3D models from %s' % step.name,
                  source=dict(path='review-source.json', sha256=sha(root / 'review-source.json')),
                  expected_version=env.kicad_version(), sheet=sheet, sheet_sha256=sha(schematic.parent / sheet),
                  parts=[], terminal_moves=[], net_prefix='', connector_contract={}, engineering=engineering)
    plans = root / 'spec' / 'revisions'; plans.mkdir(parents=True, exist_ok=True)
    recipe_path = plans / (name + '.json')
    recipe_path.write_text(json.dumps(recipe, indent=2), encoding='utf-8')
    built = work / 'schematic'
    schematic_revision.build(root, recipe_path, built.relative_to(root))
    board_out = (work / 'board').relative_to(root)
    report = dict(id=name, step=dict(path=rel, sha256=sha(step)),
                  board=models_board(root, built, step, root / board_out))
    report['exit_code'] = result_code(report)
    recipe['board_from_revision'] = board_out.as_posix()
    recipe_path.write_text(json.dumps(recipe, indent=2), encoding='utf-8')
    if publish:
        out = work / 'published'
        schematic_revision.build(root, recipe_path, out.relative_to(root))
        report['publication'] = schematic_revision.publish(root, out.relative_to(root))
    (work / 'model-revision-report.json').write_text(json.dumps(report, indent=2, default=str), encoding='utf-8')
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--root', required=True); ap.add_argument('--step', required=True)
    ap.add_argument('--id'); ap.add_argument('--publish', action='store_true')
    a = ap.parse_args(argv)
    try:
        report = run(a.root, a.step, a.id, a.publish)
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps({'error': str(error)})); return 2
    print(json.dumps(report, indent=2, default=str))
    return result_code(report)


if __name__ == '__main__':
    sys.exit(main())

"""Read the owner's saved KiCad edits back into the review: one command, no hand-made recipe.

The review page opens KiCad on an editable copy of the published package
(``.tools/kicad-workspaces/<archive sha256>/``, ``kicad_review.open_project``). This finds the
copies the owner saved into, and for the one made from the package the review currently
binds:

1. captures it as hash-bound evidence (``roundtrip.intake.capture``: baseline package and every
   saved file, re-read after copying so a file saved during capture is refused);
2. writes a revision whose project is the owner's saved files (``project_from_readback``);
   the native netlist and DRC run on them and are reported, nothing is re-declared;
3. refills every pour of a saved board before checking it (a board saved after moving tracks
   without a refill carries a stale fill that overlaps them -- the fill is derived from the
   copper, the copper itself is not touched), runs the bound board checks again when the
   board changed, and publishes.

``--refill-only`` republishes the current review with all pours refilled and nothing else
changed (for a board that was published with a stale fill).

Copies are looked up under ``.tools/kicad-workspaces/``; the package each was made from is
found among the review's KiCad packages (``fusion-exports/*/Current-KiCad-project.zip``,
``revisions/*/KiCad-project.zip``) by its sha256.

Edits saved into a copy of an OLDER package are not applied: the review moved on since that
copy was made, and laying old files over newer ones would undo the newer work without a word.
They are listed with their files and times so the owner sees exactly where they are.

    python -m kicad_fusion.review.kicad_readback --root ROOT [--publish] [--id NAME] [--refill-only]

Exit codes: 0 published or nothing saved, 5 saved edits only in older copies (listed),
2 refused or failed.
"""
import argparse
import json
from pathlib import Path
import sys
import time

from .. import env
from . import build as delivery
from .schematic_revision import sha


def workspaces(root):
    """Every editable copy with what was saved into it since it was made."""
    from ..roundtrip import readback
    root = Path(root).resolve()
    out = []
    for marker in sorted((root / '.tools' / 'kicad-workspaces').glob('*/workspace-source.json')):
        info = json.loads(marker.read_bytes())
        base = marker.parent
        project = base / info['project']
        # the package the review binds first (a playground keeps it under deliveries/), then
        # the export and revision packages by hash
        source = root / 'review-source.json'
        bound = json.loads(source.read_bytes()).get('inputs', {}).get('kicad_package') if source.is_file() else None
        archive = None
        if bound and bound.get('sha256') == info['archive_sha256']:
            candidate = delivery.local(root, bound['path'])
            archive = candidate if candidate.is_file() and sha(candidate) == info['archive_sha256'] else None
        archive = archive or next((p for p in root.glob('fusion-exports/*/Current-KiCad-project.zip')
                                   if sha(p) == info['archive_sha256']), None)
        if archive is None:
            for p in root.glob('revisions/*/KiCad-project.zip'):
                if sha(p) == info['archive_sha256']:
                    archive = p; break
        row = dict(archive_sha256=info['archive_sha256'], workspace=project.parent, archive=archive, changed=None)
        if archive is not None and project.parent.exists():
            report, *_ = readback.inspect(archive, project.parent)
            row['changed'] = [f['path'] for f in report['files']]
            row['saved'] = time.strftime('%Y-%m-%d %H:%M', time.localtime(max(
                (project.parent / f).stat().st_mtime for f in row['changed']))) if row['changed'] else None
        out.append(row)
    return out


def run(root, name=None, publish=False):
    from ..roundtrip import intake
    from . import schematic_revision
    from .fusion_readback import rerun_board_checks
    root = Path(root).resolve()
    cfg = json.loads((root / 'review-source.json').read_bytes())
    current = cfg['inputs']['kicad_package']['sha256']
    rows = workspaces(root)
    edited = [r for r in rows if r['changed']]
    mine = [r for r in edited if r['archive_sha256'] == current]
    older = [dict(saved=r.get('saved'), files=r['changed'], workspace=str(r['workspace'])) for r in edited if r['archive_sha256'] != current]
    if not mine:
        return dict(changed=False, older_copies_with_saved_edits=older,
                    reason='no saved KiCad edits in the copy of the current package')
    row = mine[0]
    name = name or 'kr-' + time.strftime('%Y%m%d-%H%M%S')
    folder = root / 'evidence' / ('readback-' + name)
    receipt, report = intake.capture(row['archive'], row['workspace'], folder)
    schematic = delivery.require_record(root, cfg['inputs']['schematic'])
    # the baseline sheet: the previous revision's, or -- on a review with no revision yet (a fresh
    # playground) -- the bound root schematic; the read-back replaces the saved files either way
    if cfg['inputs'].get('schematic_revision_plan'):
        sheet = json.loads(delivery.require_record(root, cfg['inputs']['schematic_revision_plan']).read_bytes())['sheet']
    else:
        sheet = schematic.name
    recipe = dict(id=name, review_title='KiCad read-back %s' % row.get('saved'),
                  source=dict(path='review-source.json', sha256=sha(root / 'review-source.json')),
                  expected_version=env.kicad_version(), sheet=sheet,
                  sheet_sha256=sha(schematic.parent / sheet), parts=[], terminal_moves=[],
                  net_prefix='', connector_contract={}, project_from_readback=folder.relative_to(root).as_posix(),
                  engineering=dict(decision='Owner KiCad edits read back automatically',
                                   change='saved files: ' + ', '.join(report['files'][i]['path'] for i in range(len(report['files']))),
                                   not_verified='as the previous revision'))
    if cfg['inputs'].get('model_map'):
        recipe['model_links'] = cfg['inputs']['model_map']['path']
    plans = root / 'spec' / 'revisions'; plans.mkdir(parents=True, exist_ok=True)
    recipe_path = plans / (name + '.json')
    recipe_path.write_text(json.dumps(recipe, indent=2), encoding='utf-8')
    result = dict(id=name, saved_files=[f['path'] for f in report['files']], findings=len(report['findings']),
                  older_copies_with_saved_edits=older)
    if any(f['path'].endswith('.kicad_pcb') for f in report['files']):
        trial = (root / 'revisions' / (name + '-trial')).relative_to(root)
        schematic_revision.build(root, recipe_path, trial)
        board_dir = root / trial
        (board_dir / 'project').mkdir(exist_ok=True)
        recipe['rebind_evidence'] = rerun_board_checks(root, cfg, board_dir, name)
        recipe_path.write_text(json.dumps(recipe, indent=2), encoding='utf-8')
    if publish:
        out = (root / 'revisions' / (name + '-published')).relative_to(root)
        schematic_revision.build(root, recipe_path, out)
        result['publication'] = schematic_revision.publish(root, out)
    return result


def refill(root, name=None):
    """Republish the current review with every pour refilled; nothing else changes (``refill_zones``)."""
    from . import schematic_revision
    root = Path(root).resolve()
    cfg = json.loads((root / 'review-source.json').read_bytes())
    prev = json.loads(delivery.require_record(root, cfg['inputs']['schematic_revision_plan']).read_bytes())
    schematic = delivery.require_record(root, cfg['inputs']['schematic'])
    name = name or 'refill-' + time.strftime('%Y%m%d-%H%M%S')
    recipe = dict(id=name, review_title='Pours refilled', source=dict(path='review-source.json', sha256=sha(root / 'review-source.json')),
                  expected_version=env.kicad_version(), sheet=prev['sheet'], sheet_sha256=sha(schematic.parent / prev['sheet']),
                  objects=[], parts=[], terminal_moves=[], net_prefix='', connector_contract={}, refill_zones=True,
                  engineering=dict(decision='Pour fill is derived from the copper; refilled', change='zone fills only', not_verified='as before'))
    plans = root / 'spec' / 'revisions'; plans.mkdir(parents=True, exist_ok=True)
    path = plans / (name + '.json'); path.write_text(json.dumps(recipe, indent=2), encoding='utf-8')
    # The refilled board is a new board file; publish runs the bound board checks on it.
    out = (root / 'revisions' / (name + '-published')).relative_to(root)
    schematic_revision.build(root, path, out)
    return dict(id=name, publication=schematic_revision.publish(root, out))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--root', required=True); ap.add_argument('--id'); ap.add_argument('--publish', action='store_true')
    ap.add_argument('--refill-only', action='store_true', help='republish the current review with all pours refilled')
    a = ap.parse_args(argv)
    try:
        report = refill(a.root, a.id) if a.refill_only else run(a.root, a.id, a.publish)
        print(json.dumps(report, indent=2, default=str))
        return 5 if (not report.get('publication') and report.get('older_copies_with_saved_edits')) else 0
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())

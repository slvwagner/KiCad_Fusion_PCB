"""Declared board edits on the current review, published as a revision: placement locks.

A part whose position is fixed by a mechanical constraint (a connector mating with a housing,
a mounting hole) is locked so it cannot be moved by accident -- in KiCad (``(locked yes)``) and,
through the export, in Fusion (``locked="yes"``). This writes a board revision that changes only
the declared locks (``board_revision`` ``locks``), pairs it with a schematic revision that
changes nothing, checks both and publishes. The reason is recorded with the revision.

    python -m kicad_fusion.review.board_edit --root ROOT --lock J1 J2 [--unlock U3] --reason TEXT [--id NAME]

Exit codes: 0 published, 2 refused or failed.
"""
import argparse
import json
import re
from pathlib import Path
import sys
import time

from .. import env
from . import build as delivery
from .schematic_revision import sha


def run(root, lock=(), unlock=(), reason='', name=None):
    from . import schematic_revision, board_revision
    root = Path(root).resolve()
    if not lock and not unlock:
        raise ValueError('Nothing to change: name parts with --lock or --unlock')
    if set(lock) & set(unlock):
        raise ValueError('A part cannot be locked and unlocked at once')
    if not reason.strip():
        raise ValueError('A lock change needs a reason (--reason)')
    name = name or 'board-edit-' + time.strftime('%Y%m%d-%H%M%S')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}', name) or '..' in name:
        raise ValueError('The revision id must be a plain name (letters, digits, . _ -): ' + repr(name))
    cfg = json.loads((root / 'review-source.json').read_bytes())
    prev = json.loads(delivery.require_record(root, cfg['inputs']['schematic_revision_plan']).read_bytes())
    schematic = delivery.require_record(root, cfg['inputs']['schematic'])
    locks = {r: True for r in lock} | {r: False for r in unlock}
    plans = root / 'spec' / 'revisions'; plans.mkdir(parents=True, exist_ok=True)
    work = root / 'revisions' / name
    recipe = dict(id=name, review_title='Placement locks: ' + ', '.join('%s %s' % (r, 'locked' if v else 'unlocked') for r, v in sorted(locks.items())),
                  source=dict(path='review-source.json', sha256=sha(root / 'review-source.json')),
                  expected_version=env.kicad_version(), sheet=prev['sheet'], sheet_sha256=sha(schematic.parent / prev['sheet']),
                  objects=[], parts=[], terminal_moves=[], net_prefix='', connector_contract={},
                  engineering=dict(decision=reason, change='placement locks only', not_verified='as before'))
    recipe_path = plans / (name + '.json'); recipe_path.write_text(json.dumps(recipe, indent=2), encoding='utf-8')
    schematic_revision.build(root, recipe_path, (work / 'schematic').relative_to(root))
    board_plan = dict(id=name + '-board', placements={}, net_renames={}, removals=[], locks=locks,
                      engineering=dict(decision=reason, change='placement locks: ' + json.dumps(locks), not_verified='as before'))
    board_plan_path = plans / (name + '-board.json'); board_plan_path.write_text(json.dumps(board_plan, indent=2), encoding='utf-8')
    board_out = (work / 'board').relative_to(root)
    report = dict(id=name, locks=locks, board=board_revision.build(root, (work / 'schematic').relative_to(root), board_plan_path, board_out))
    recipe['board_from_revision'] = board_out.as_posix()
    recipe_path.write_text(json.dumps(recipe, indent=2), encoding='utf-8')
    out = (work / 'published').relative_to(root)
    schematic_revision.build(root, recipe_path, out)
    report['publication'] = schematic_revision.publish(root, out)
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--root', required=True); ap.add_argument('--id')
    ap.add_argument('--lock', nargs='*', default=[]); ap.add_argument('--unlock', nargs='*', default=[])
    ap.add_argument('--reason', required=True)
    a = ap.parse_args(argv)
    try:
        report = run(a.root, a.lock, a.unlock, a.reason, a.id)
        print(json.dumps(report, indent=2, default=str))
        return 0
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())

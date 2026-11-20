"""Remove redundant same-net copper loops, one gated branch at a time.

A redundant loop (``verify.route_quality``) is two copper paths joining the
same points -- measured on a routed board where a native route was laid
beside an old power stub, doubling it into a U.  Deleting one branch of a
cycle keeps the net connected by construction, but the engine is still the
judge: a candidate is kept only if opens do not rise, no non-silk DRC object
appears, no net's copper clusters open, and the loop count falls.  Branches
are tried longest first (the most copper saved); the input is never written.
"""

import json
import shutil
from pathlib import Path

from . import boards, campaign
from .. import telemetry


def loop_nets(loops, protected=()):
    """The nets whose loops this pass may cut: every net with a loop but the protected ones."""
    protected = set(protected)
    return sorted({l['net'] for l in loops} - protected)


@telemetry.routing_pass('autoroute.remove_loops')
def remove(board_path, work, out_board, profile=None, min_branch_mm=1.0, protected=()):
    """Delete redundant loop branches with the gate; return ``(code, report)``.

    ``protected`` -- nets whose copper is not cut even where it loops (of two
    parallel branches of a pair net, the coupled one could be the one deleted).
    """
    from ..review.playground import copy_electronics
    from ..verify import copper, route_quality
    board_path, work, out_board = Path(board_path), Path(work), Path(out_board)
    work.mkdir(parents=True, exist_ok=True)
    current = work / 'input' / board_path.name
    copy_electronics(board_path.parent, current.parent)
    state = _measure(current)
    loops_before = route_quality.analyze(copper.read_copper(current))['totals']['redundant_loops']
    report = {'schema_version': 1, 'input': {'path': str(board_path),
              'sha256': campaign.sha(board_path)}, 'baseline': state,
              'loops_before': loops_before, 'attempts': []}
    loops = loops_before
    nets = loop_nets(route_quality.analyze(copper.read_copper(current))['loops'], protected)
    for net in nets:
        for loop in route_quality.loop_branches(copper.read_copper(current), net):
            real = [b for b in loop['branches'] if b['length_mm'] >= min_branch_mm and b['uuids']]
            if len(real) < 2:
                continue                  # a pad-internal artifact, not doubled copper
            for branch in real:
                index = len(report['attempts'])
                trial_dir = work / ('try-%02d' % index)
                copy_electronics(current.parent, trial_dir)
                trial = trial_dir / board_path.name
                uuids = trial_dir / 'uuids.json'
                uuids.write_text(json.dumps(branch['uuids']), encoding='utf-8')
                boards._run_worker('clean-dangling', current, trial, uuids)
                after = _measure(trial)
                clusters = boards.clusters_differ(boards.net_clusters(current),
                                                  boards.net_clusters(trial))
                loops_after = route_quality.analyze(copper.read_copper(trial))['totals']['redundant_loops']
                clauses = {'opens_not_increased': after['unconnected'] <= state['unconnected'],
                           'non_silk_held': after['non_silk'] <= state['non_silk'],
                           'no_net_opened': not clusters['opened'] and not clusters['only_before'],
                           'loops_fell': loops_after < loops}
                accepted = all(clauses.values())
                report['attempts'].append({'net': net, 'branch_mm': branch['length_mm'],
                                           'segments': len(branch['uuids']), 'after': after,
                                           'clauses': clauses, 'accepted': accepted})
                if accepted:
                    current, state, loops = trial, after, loops_after
                    break
    report['final'] = state
    report['loops_after'] = loops
    report['kept_links'] = sum(1 for a in report['attempts'] if a['accepted'])
    if report['kept_links']:
        out_board.parent.mkdir(parents=True, exist_ok=True)
        campaign.write_output(current, out_board)
        report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
    report['verdict'] = 'improved' if report['kept_links'] else 'no_loop_removed'
    (work / 'loops.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                     encoding='utf-8')
    return 0, report


def _measure(board):
    verdict = boards.refill_and_count(board)
    drc = campaign._drc(board, Path(board).parent / 'drc.json')
    return {'unconnected': verdict['unconnected'], 'non_silk': campaign.non_silk(drc),
            'drc_objects': len(drc.get('violations') or [])}

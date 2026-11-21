"""Join a net's stranded fill islands with contact vias, each one gated.

The repository-side form of the trial's contact-via stitcher (archived,
hash-pinned: ``vendor/trial-tooling-20261102.zip``, ``files/place3/
stitch_via.py``; see ``vendor/PROVENANCE.md``).  Its measured law
(``docs/findings.md``): a same-net fill island fenced in on both faces is
repaired by one via inside the island whose other side lands in the net's
other-layer fill -- no track, so no corridor to collide.

What the trial hardcoded (one island's coordinates, the via shape, the
clearances, the shapely site model) is here the engine's own fills and the
board's project rules: ``worker.op_contact_via_sites`` proposes the
best-margin site per island, and every via is accepted only by the same
two-truths gate as a routing pass -- the engine's unconnected count strictly
falls, non-silk DRC objects do not rise, no net's copper clusters open.  A
redundant via into an island that was already joined cannot lower the count
and is refused, so trying every island is safe.  The input is never written.
"""

import json
import shutil
from pathlib import Path

from . import AutorouteError, boards, campaign
from .. import telemetry


@telemetry.routing_pass('autoroute.contact_via_stitch')
def stitch(board_path, work, out_board, net=None, max_vias=8, jobs=None):
    """Gate-accept contact vias for ``net``'s islands; return ``(code, report)``.

    Exit 0 when the board ends with no opens, 5 otherwise (including "no via
    helped").  ``out_board`` is written only when at least one via is kept.

    Sites are tried ``jobs`` at a time (default :data:`SITE_JOBS`), each in
    its own folder; the first accepted site *in site order* is kept, so the
    result is the one the one-at-a-time search gives (measured: a stitch
    inside one routing candidate tried 12 to 21 sites at about 10 s each,
    one after another, and took 82 to 192 s).
    """
    if net is None:
        # The most-poured net, read from the board -- not a name assumed.
        from . import stack
        poured = stack.poured_nets(board_path)
        if not poured:
            raise AutorouteError('the board has no poured net to stitch')
        net = poured[0]
    from ..review.playground import copy_electronics
    board_path, work, out_board = Path(board_path), Path(work), Path(out_board)
    if out_board.resolve() == board_path.resolve():
        raise AutorouteError('the stitched board must not overwrite its input')
    rules = campaign.project_rules(board_path)
    via = (rules['via_diameter'], rules['via_drill'])
    work.mkdir(parents=True, exist_ok=True)
    current = work / 'input' / board_path.name
    copy_electronics(board_path.parent, current.parent)
    report = {'schema_version': 1, 'net': net, 'rules': rules,
              'input': {'path': str(board_path), 'sha256': campaign.sha(board_path)},
              'attempts': []}
    state = _measure(current, work / 'input-drc.json')
    report['baseline'] = state
    tried = set()
    kept = 0
    jobs = max(1, int(jobs or SITE_JOBS))
    while kept < max_vias and state['unconnected']:
        sites = boards._run_worker('contact-via-sites', current, net, via[0], via[1],
                                   rules['hole_to_hole'])['sites']
        fresh = [s for s in sorted(sites, key=lambda s: (s['area_mm2'], s.get('rank', 0)))
                 if s['x'] is not None and (round(s['x'], 2), round(s['y'], 2)) not in tried]
        accepted = False
        # the starting board of this round does not change while its sites
        # are tried: its clusters are read once, not once per site
        current_clusters = boards.net_clusters(current)

        def attempt(index, site, current=current, state=state, current_clusters=current_clusters):
            trial = work / ('try-%02d' % index) / board_path.name
            copy_electronics(current.parent, trial.parent)
            boards._run_worker('add-via', current, trial, net, site['x'], site['y'], *via)
            after = _measure(trial, trial.parent / 'drc.json')
            clusters = boards.clusters_differ(current_clusters, boards.net_clusters(trial))
            clauses = {'unconnected_falls': after['unconnected'] < state['unconnected'],
                       'non_silk_held': after['non_silk'] <= state['non_silk'],
                       'no_net_opened': not clusters['opened'] and not clusters['only_before']}
            return {'site': site, 'after': after, 'clauses': clauses,
                    'accepted': all(clauses.values()), 'board': str(trial),
                    'sha256': campaign.sha(trial)}

        for start in range(0, len(fresh), jobs):
            batch = fresh[start:start + jobs]
            first = len(report['attempts'])
            if jobs > 1 and len(batch) > 1:
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=len(batch)) as pool:
                    rows = list(pool.map(lambda a: attempt(*a),
                                         [(first + i, site) for i, site in enumerate(batch)]))
            else:
                rows = [attempt(first + i, site) for i, site in enumerate(batch)]
            for row in rows:
                # tried = judged on this round's board; a site after the
                # winner was judged against a board that is no longer current
                # and must be tried again on the new one, as one at a time does
                tried.add((round(row['site']['x'], 2), round(row['site']['y'], 2)))
                report['attempts'].append(row)
                if row['accepted']:
                    current, state, accepted = Path(row['board']), row['after'], True
                    kept += 1
                    break
            if accepted:
                break
        if not accepted:
            break
    report['final'] = state
    report['kept_vias'] = kept
    if kept:
        out_board.parent.mkdir(parents=True, exist_ok=True)
        campaign.write_output(current, out_board)
        report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
    report['verdict'] = ('complete' if not state['unconnected'] else
                         'improved' if kept else 'no_via_helped')
    (work / 'stitch.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                      encoding='utf-8')
    return (0 if not state['unconnected'] else 5), report


# Sites tried side by side.  Not more: a stitch also runs inside each of the
# link closer's parallel candidates, and every site trial starts engine
# processes of its own.
SITE_JOBS = 4


def _measure(board, drc_path):
    verdict = boards.refill_and_count(board)
    drc = campaign._drc(board, drc_path)
    return {'unconnected': verdict['unconnected'], 'non_silk': campaign.non_silk(drc),
            'drc_objects': len(drc.get('violations') or [])}

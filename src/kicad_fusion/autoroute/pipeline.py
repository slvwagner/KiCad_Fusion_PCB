"""The whole routing chain as one command: bare board in, gated board out.

Each step is an existing gated pass; this module only orders them, carries
the accepted board (with its project and libraries) from step to step, and
republishes the review after every accepted step when given a playground:

1. general-router passes on a growing pass schedule, stopping when a pass
   no longer lowers the opens (``campaign.route``);
2. contact vias for stranded pour islands (``contact_via.stitch``);
3. KiCad's own push-and-shove router for each remaining link
   (``pns.close``);
4. one rip-up per net still open (``pns.rip_and_route``);
5. route quality: redundant loops removed (``loops.remove``) and detours
   re-routed shorter with vias (``pns.shorten``).

Nothing here judges a board: every step carries its own gate, and a step
that does not improve leaves the board as it was.  The measured order and
its reasons are in ``docs/findings.md`` (2026-11-03 sections).
"""

import json
import shutil
from pathlib import Path

from . import boards, campaign, contact_via, loops, pns


def _carry(previous, produced, folder):
    """The accepted board beside a copy of its project and libraries."""
    from ..review.playground import copy_board_project
    folder = Path(folder)
    copy_board_project(previous, folder)
    target = folder / Path(previous).name
    shutil.copyfile(produced, target)
    return target


def run(board, work, profile, publish_root=None, distro=pns.DEFAULT_DISTRO, log=print):
    """Route ``board`` through the chain; return the summary dict."""
    from ..review import playground
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    current = Path(board)
    steps = []

    def step(name, fn, *args, **kwargs):
        nonlocal current
        folder = work / ('%02d-%s' % (len(steps) + 1, name))
        out = folder / 'accepted' / current.name
        try:
            _code, report = fn(current, folder, out, *args, **kwargs)
        except Exception as error:
            # One step failing (a worker timeout, a refused input) is that
            # step's verdict, not the end of the chain: the board it was given
            # stays the input of the next step (measured: a pour-stitch site
            # search timeout ended a six-layer chain after its first step).
            report = {'verdict': 'failed', 'error': '%s: %s' % (type(error).__name__,
                                                               str(error)[:300])}
        accepted = bool(report.get('output'))
        if accepted:
            current = _carry(current, report['output']['path'], folder / 'board')
            if publish_root:
                playground.promote(publish_root, current, folder)
        opens = boards.unconnected_count(current)
        steps.append({'step': name, 'verdict': report.get('verdict'), 'accepted': accepted,
                      'opens': opens, **({'error': report['error']} if report.get('error') else {})})
        log(json.dumps(steps[-1]))
        return accepted, opens

    opens = boards.unconnected_count(current)
    if opens and profile.get('bundle', True):
        # signal groups first, as a designer does: each group's nets run as
        # one parallel bundle (autoroute/bundle.py); the general passes then
        # route the rest around protected bundles
        from . import bundle
        _, opens = step('bundle', bundle.route, profile)
    for passes in profile.get('pass_schedule', [8, 20, 50]):
        if not opens:
            break
        accepted, after = step('freerouting-%d' % passes, campaign.route,
                               dict(profile, passes=passes))
        if not accepted or after >= opens:
            opens = after
            break
        opens = after
    from . import stack
    poured = stack.ground_nets(profile, current)
    ground = poured[0] if poured else None
    if opens and ground:
        _, opens = step('stitch', contact_via.stitch, net=ground)
    if opens:
        _, opens = step('native-links', pns.close, profile, distro=distro)
    if opens:
        from ..fab import gate
        report_path = work / 'open-nets-drc.json'
        gate.run_drc(current, report_path, refill_zones=True)
        rows = json.loads(report_path.read_text(encoding='utf-8')).get('unconnected_items') or []
        nets = sorted({n for row in rows for n in pns._PAD.findall(json.dumps(row))
                       for n in [n[1]]})
        if not nets:
            # rows with no pad (a gap between two track pieces) are not the
            # rip-up's -- it reroutes pad pairs; the maze closer joins any two
            # copper ends (measured: a lone track-to-track +24V gap left open)
            from . import links
            _, opens = step('maze-links', links.close, profile)
        for net in nets:
            if not opens:
                break
            try:
                _, opens = step('ripup-' + net.replace('+', 'p').replace('/', '-'),
                                pns.rip_and_route, profile, net, distro=distro)
            except Exception as error:      # a net with no pad pair: listed, not fatal
                steps.append({'step': 'ripup-' + net, 'error': str(error)})
    step('remove-loops', loops.remove)
    step('shorten', pns.shorten, profile, distro=distro)
    summary = {'schema_version': 1, 'input': str(board), 'output': str(current),
               'opens': boards.unconnected_count(current), 'steps': steps}
    (work / 'pipeline.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    return summary

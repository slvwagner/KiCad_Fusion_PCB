"""Match the two lengths of a routed differential pair with meanders.

The adapter's ``tune`` operation (``native/pns``) drives KiCad's own
``MEANDER_PLACER``; this module chooses where and how much, and judges the
result.  The shorter net is lengthened to the longer one's length.

* **Which length.**  KiCad has more than one figure for a net, and the copper
  centreline is yet another (``docs/findings.md``).  A length rule is judged
  by the matched-length DRC's figure -- route, vias and pad-to-die, paths
  inside pads straightened -- so that is the one matched
  (``rule_length_nm`` from the adapter, which refuses a net that is not one
  routed piece).  The placer is steered to it: a first call aims at the
  target, the result is measured, and a second call from the same input
  corrects by the measured offset.  That correction needs the first call to
  end tuned; when it does not, the stretch is simply not a candidate.
* **Where.**  By default only on straight track of the shorter net that is
  *not* coupled: meanders there cost the pair nothing.
* **Design decisions, not defaults.**  ``max_skew_mm`` -- how close is close
  enough -- must be given.  ``max_coupled_span_mm`` is 0 unless given: a pair
  coupled end to end has no uncoupled room, and compensating its skew then
  means meandering a span of the *coupled* track at the breakout end (what
  KiCad's skew tuner does).  That gives up coupling along the span, so it
  happens only when the caller allows a span, and never beyond it.

A candidate must pass the gate (:func:`judge`): the two rule lengths within
``max_skew_mm``; no length or skew DRC violation left on the pair; the
partner's length and every other net's copper unchanged (multiset); the net's
end points unchanged; coupling lost within its budget; the gain in KiCad's
figure equal to the centreline's gain measured here (two instruments); no
new open item, no new non-silkscreen violation, no net's copper split.  The
result is plain tracks, not a tuning pattern KiCad can re-edit.

    python -m kicad_fusion.autoroute.tuning <board> <work> <out_board> --max-skew-mm X [--net NAME] [--max-coupled-span-mm Y]

Exit 0 matched (or already within the limit: nothing written), 5 no candidate
passed, 6 a candidate's length could not be confirmed, 2 tooling or bad input.
"""

import json
import math
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

from . import AutorouteError, boards, campaign, diffpair, stack

USAGE = ('python -m kicad_fusion.autoroute.tuning <board> <work> <out_board> '
         '--max-skew-mm X [--net NAME] [--max-coupled-span-mm Y]')
# Search choices of this tool, not rules of any board:
MIN_STRETCH_MM = 2.0          # shortest uncoupled run worth a try
INSET_MM = 0.3                # meanders start and end this far inside a stretch
PIECE_MM = 0.5                # resolution of the coupled/uncoupled cut along a track
SPANS_MM = (4.0, 6.0, 8.0, 12.0)        # coupled-track spans tried, shortest first
AMPLITUDES_MM = (1.0, 2.0, 3.0, 5.0)    # meander amplitudes tried in order
# Measurement resolutions:
LENGTH_AGREEMENT_MM = 0.01    # KiCad's gain vs the centreline's gain
COUPLING_RESOLUTION_MM = 0.2  # two samples of the 0.1 mm coupling measure
LENGTH_VIOLATIONS = ('length_out_of_range', 'skew_out_of_range')


def _wires(board, net):
    from ..verify import copper
    return [o for o in copper.read_copper(board) if o['kind'] == 'wire' and o.get('net') == net]


def centreline(board, net):
    """Sum of the net's track lengths in mm -- measured here, not by KiCad."""
    return sum(math.dist(o['start'], o['end']) for o in _wires(board, net))


def net_ends(board, net):
    """The net's free track ends (points used by exactly one track), rounded to 1 um."""
    count = Counter()
    for o in _wires(board, net):
        for p in (o['start'], o['end']):
            count[(round(p[0], 3), round(p[1], 3))] += 1
    return {p for p, n in count.items() if n == 1}


def other_copper(board, nets):
    """Multiset of every wire and via that is *not* on ``nets``."""
    from ..verify import copper
    from . import fastfail
    return Counter(fastfail._key(o) for o in copper.read_copper(board)
                   if o['kind'] in ('wire', 'via') and o.get('net') not in nets)


def uncoupled_stretches(board, net, other, pitch, min_mm=MIN_STRETCH_MM, inset=INSET_MM):
    """The longest uncoupled run of each straight track of ``net``, longest first.

    A track is cut into ``PIECE_MM`` pieces; a piece with anything of
    ``other`` at ``pitch`` beside it is coupled (a leg can still run beside
    its partner where it leaves the pair).  Each result is
    ``{'length_mm', 'start', 'end', 'layer'}`` on one track, with start and
    end ``inset`` inside the uncoupled run.
    """
    partner = _wires(board, other)
    out = []
    for o in _wires(board, net):
        a, b = tuple(o['start']), tuple(o['end'])
        length = math.dist(a, b)
        if length < min_mm:
            continue
        pieces = max(1, int(length / PIECE_MM))
        at = lambda k: (a[0] + (b[0] - a[0]) * k / pieces, a[1] + (b[1] - a[1]) * k / pieces)
        free = [diffpair.coupled_part({'start': at(k), 'end': at(k + 1), 'layer': o['layer']},
                                      partner, pitch) == 0 for k in range(pieces)]
        best, run_start = None, None
        for k, is_free in enumerate(free + [False]):
            if is_free and run_start is None:
                run_start = k
            elif not is_free and run_start is not None:
                if best is None or k - run_start > best[1] - best[0]:
                    best = (run_start, k)
                run_start = None
        if best is None:
            continue
        run = (best[1] - best[0]) * length / pieces
        if run < min_mm or run <= 2 * inset:
            continue
        t0 = best[0] / pieces + inset / length
        t1 = best[1] / pieces - inset / length
        out.append({'length_mm': round(run, 3), 'layer': o['layer'],
                    'start': (a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0),
                    'end': (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)})
    return sorted(out, key=lambda s: -s['length_mm'])


def coupled_spans(board, net, far_point, max_span_mm, spans_mm=SPANS_MM, inset=INSET_MM):
    """Spans of the straight track of ``net`` nearest ``far_point``, shortest first, none over ``max_span_mm``.

    Skew is compensated where it arises, at the breakout end.  The spans grow
    only as far as needed -- the first that tunes is the shortest -- and never
    past what the caller allows.  Each is ``{'length_mm', 'start', 'end',
    'layer', 'coupled': True}``, laid from the track's end nearer ``far_point``.
    """
    usable = [s for s in spans_mm if s <= max_span_mm + 1e-9]
    if not usable:
        return []
    tracks = [o for o in _wires(board, net) if math.dist(o['start'], o['end']) >= usable[0] + 2 * inset]
    if not tracks:
        return []
    mid = lambda o: ((o['start'][0] + o['end'][0]) / 2, (o['start'][1] + o['end'][1]) / 2)
    track = min(tracks, key=lambda o: math.dist(mid(o), far_point))
    a, b = tuple(track['start']), tuple(track['end'])
    if math.dist(b, far_point) < math.dist(a, far_point):
        a, b = b, a                               # a is the end nearer the far point
    length = math.dist(a, b)
    out = []
    for span in usable:
        span = min(span, length - 2 * inset)
        if out and span <= out[-1]['length_mm']:
            break
        t0, t1 = inset / length, (inset + span) / length
        out.append({'length_mm': round(span, 3), 'layer': track['layer'], 'coupled': True,
                    'start': (a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0),
                    'end': (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)})
    return out


def _call(board_path, trial_dir, request):
    """One adapter call in its own copy: ``(exit_code, report, candidate_path)``.

    0 = tuned and written, 3 = not tuned / nothing routed.  Anything else --
    a refusal, a crash, a timeout, a window -- is a tooling failure and raises.
    """
    from ..review.playground import copy_electronics
    from . import pns
    if trial_dir.exists():
        shutil.rmtree(trial_dir)
    copy_electronics(Path(board_path).parent, trial_dir)
    path = trial_dir / 'request.json'
    path.write_text(json.dumps(dict(request, operation='tune'), indent=2), encoding='utf-8')
    candidate = trial_dir / ('candidate-' + Path(board_path).name)
    # an output folder of an earlier pass can carry that pass's candidate file;
    # in this private copy it is only in the way
    candidate.unlink(missing_ok=True)
    shutil.copyfile(Path(board_path).with_suffix('.kicad_pro'), candidate.with_suffix('.kicad_pro'))
    try:
        code, run = pns.route(trial_dir / Path(board_path).name, path, candidate, trial_dir / 'run.json')
    except subprocess.TimeoutExpired:
        raise AutorouteError('the adapter timed out in %s' % trial_dir.name)
    if code not in (0, 3):
        raise AutorouteError('the adapter failed in %s (exit %s): %s'
                             % (trial_dir.name, code, str(run.get('error') or '')[-300:]))
    return code, run, candidate


def measure(board_path, work, net, other):
    """``{net: mm, other: mm}`` in the length rule's convention; nothing is routed.

    The adapter refuses a net that is not fully routed (exit 2): the figure
    would be one island's length, not the net's.
    """
    _code, run, _cand = _call(board_path, Path(work) / 'measure', {'net': net, 'report_nets': [other],
                                                                  'measure_only': True})
    lengths = (run.get('rule_length_nm') or {}).get('before')
    if not run.get('measure_only') or not lengths or min(lengths.values()) <= 0:
        raise AutorouteError('the adapter gave no lengths')
    return {name: value / 1e6 for name, value in lengths.items()}


def length_violations(violations, nets):
    """The length and skew DRC violations in a :func:`diffpair.violation_items` multiset that name ``nets``."""
    return [key for key in violations.elements()
            if key[0] in LENGTH_VIOLATIONS and diffpair._nets_of([key[1]]) & set(nets)]


def judge(facts, max_skew_mm):
    """The gate's clauses from one candidate's measured ``facts``; all must be true."""
    return {
        'skew_within_limit': abs(facts['target_mm'] - facts['tuned_mm']) <= max_skew_mm,
        # KiCad's own DRC as a judge that did not make the copper: where the
        # board has length or skew rules for the pair, none may still fire
        'no_length_violation_left': not facts['length_violations'],
        'partner_length_unchanged': abs(facts['partner_after_mm'] - facts['partner_before_mm']) < 1e-6,
        'other_copper_unchanged': facts['other_copper_same'],
        'ends_unchanged': facts['ends_same'],
        # an uncoupled stretch may cost no coupling; a span of coupled track
        # costs at most itself -- both to the coupling measure's resolution
        'coupling_loss_bounded': (facts['coupled_before_mm'] - facts['coupled_after_mm']
                                  <= facts['coupling_budget_mm'] + COUPLING_RESOLUTION_MM),
        # two instruments: KiCad's gain and the centreline's gain measured
        # here describe the same new copper, outside the pads
        'length_gain_confirmed': abs(facts['rule_gain_mm'] - facts['centreline_gain_mm']) <= LENGTH_AGREEMENT_MM,
        'opens_not_risen': facts['after']['unconnected'] <= facts['before']['unconnected'],
        'non_silk_held': facts['after']['non_silk'] <= facts['before']['non_silk'],
        'no_new_open': None if facts['new_opens'] is None else not facts['new_opens'],
        'no_new_violation': not facts['new_violations'],
        'no_net_opened': not facts['clusters']['opened'] and not facts['clusters']['only_before'],
    }


def outcome(entries, won):
    """``(exit_code, verdict)``; 6 when a kept candidate has a clause that could not be
    verified, or when the only thing wrong with a candidate was an unconfirmed length.

    Tooling failures never reach here: :func:`_call` raises on them.
    """
    if won and won.get('unverified'):
        return 6, 'matched_not_verified'
    if won:
        return 0, 'matched'
    for e in entries:
        failed = [k for k, v in (e.get('clauses') or {}).items() if v is False]
        if failed == ['length_gain_confirmed']:
            return 6, 'not_verified'
    return 5, 'no_candidate_passed'


def tune_stretch(board_path, work, trial, stretch, amplitude, short, long_, target, max_skew_mm):
    """Up to two adapter calls on one stretch: ``(code, run, candidate, attempts)``.

    The second call re-aims from the same input by the first's measured
    offset; the result returned is always the last call's own.
    """
    window = max_skew_mm / 2.0                # the placer's own window, tighter than the limit
    aim, attempts = target, {}
    code, run, candidate = 3, {}, None
    for attempt in ('a', 'b'):
        request = {'net': short, 'report_nets': [long_], 'layer': stretch['layer'],
                   'start_nm': [int(round(v * 1e6)) for v in stretch['start']],
                   'end_nm': [int(round(v * 1e6)) for v in stretch['end']],
                   'max_amplitude_nm': int(round(amplitude * 1e6)),
                   'target_length_nm': {'min': int(round((aim - window) * 1e6)),
                                        'opt': int(round(aim * 1e6)),
                                        'max': int(round((aim + window) * 1e6))}}
        code, run, candidate = _call(board_path, Path(work) / (trial + attempt), request)
        attempts[attempt] = {'exit': code, 'status': run.get('status'), 'aim_mm': round(aim, 4)}
        if code != 0:
            break
        tuned = run['rule_length_nm']['after'][short] / 1e6
        attempts[attempt]['rule_length_mm'] = round(tuned, 4)
        if abs(target - tuned) <= max_skew_mm:
            break
        aim = aim + (target - tuned)
    return code, run, candidate, attempts


def match_pair(board_path, work, out_board, max_skew_mm, net=None, max_coupled_span_mm=0.0):
    """Lengthen the shorter net of one routed pair to the longer one; ``(code, report)``."""
    from . import pns
    board_path, work, out_board = Path(board_path).resolve(), Path(work).resolve(), Path(out_board).resolve()
    if out_board == board_path:
        raise AutorouteError('the input board is never written')
    if not max_skew_mm or max_skew_mm <= 0:
        raise AutorouteError('max_skew_mm must be a positive design value; there is no default')
    if max_coupled_span_mm < 0:
        raise AutorouteError('max_coupled_span_mm cannot be negative')
    project = board_path.parent
    if work == project or project in work.parents:
        raise AutorouteError('work %s must not be, or sit inside, the project %s' % (work, project))
    if out_board.exists():
        raise AutorouteError('output exists: %s' % out_board)
    pairs, by_net = diffpair.find_pairs(board_path)
    if net:
        pairs = [p for p in pairs if net in p]
    if not pairs:
        raise AutorouteError('no point-to-point differential pair' + (' with net ' + net if net else ''))
    work.mkdir(parents=True, exist_ok=True)
    geometry = diffpair.plan(pairs[0][0], pairs[0][1], by_net, stack.copper_layers(board_path))
    sizes = diffpair.router_sizes(board_path, geometry, geometry['layers'][0], work)
    pitch = sizes['width'] + sizes['gap']
    lengths = measure(board_path, work, pairs[0][0], pairs[0][1])
    short, long_ = sorted(pairs[0], key=lambda n: lengths[n])
    target = lengths[long_]
    report = {'schema_version': 1, 'input': {'path': str(board_path), 'sha256': campaign.sha(board_path)},
              'pair': list(pairs[0]), 'tuned_net': short, 'max_skew_mm': max_skew_mm,
              'max_coupled_span_mm': max_coupled_span_mm,
              'rule_length_mm': {'before': {k: round(v, 4) for k, v in lengths.items()}},
              'sizes_mm': sizes, 'tries': [], 'output': None}
    state, base_drc = pns._measure(board_path)
    base_violations = diffpair.violation_items(base_drc)
    base_counts = diffpair.open_counts(board_path, work / 'opens-base')
    report['before'] = state
    if target - lengths[short] <= max_skew_mm and not length_violations(base_violations, pairs[0]):
        report['verdict'] = 'already_matched'
        (work / 'tuning.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        return 0, report
    stretches = (uncoupled_stretches(board_path, short, long_, pitch)[:3]
                 + coupled_spans(board_path, short, geometry['far_mid'], max_coupled_span_mm))
    report['stretches'] = stretches
    before = {'clusters': boards.net_clusters(board_path), 'other': other_copper(board_path, {short}),
              'ends': net_ends(board_path, short), 'centre': centreline(board_path, short),
              'coupled': diffpair.coupling(board_path, short, long_, pitch)['coupled_mm']}
    won, index = None, 0
    for stretch in stretches:
        for amplitude in AMPLITUDES_MM:
            index += 1
            entry = {'trial': 'try-%02d' % index, 'stretch_mm': stretch['length_mm'], 'amplitude_mm': amplitude,
                     'coupled_stretch': bool(stretch.get('coupled'))}
            code, run, candidate, entry['attempts'] = tune_stretch(
                board_path, work, entry['trial'], stretch, amplitude, short, long_, target, max_skew_mm)
            entry['exit'] = code
            if code == 0 and candidate.is_file():
                after, drc = pns._measure(candidate)
                rule = run['rule_length_nm']
                violations = diffpair.violation_items(drc)
                facts = {'target_mm': target, 'tuned_mm': rule['after'][short] / 1e6,
                         'partner_before_mm': rule['before'][long_] / 1e6,
                         'partner_after_mm': rule['after'][long_] / 1e6,
                         'rule_gain_mm': (rule['after'][short] - rule['before'][short]) / 1e6,
                         'centreline_gain_mm': centreline(candidate, short) - before['centre'],
                         'other_copper_same': other_copper(candidate, {short}) == before['other'],
                         'ends_same': net_ends(candidate, short) == before['ends'],
                         'coupled_before_mm': before['coupled'],
                         'coupling_budget_mm': stretch['length_mm'] if stretch.get('coupled') else 0.0,
                         'coupled_after_mm': diffpair.coupling(candidate, short, long_, pitch)['coupled_mm'],
                         'before': state, 'after': after,
                         'length_violations': length_violations(violations, pairs[0]),
                         'new_opens': diffpair.new_opens(
                             base_drc, drc, entry, base_counts,
                             diffpair.open_counts(candidate, work / (entry['trial'] + '-opens'))),
                         'new_violations': violations - base_violations,
                         'clusters': boards.clusters_differ(before['clusters'], boards.net_clusters(candidate))}
                clauses = judge(facts, max_skew_mm)
                accepted, unverified = diffpair.verdict_of(clauses)
                entry.update(clauses=clauses, accepted=accepted, unverified=unverified, after=after,
                             skew_mm=round(abs(target - facts['tuned_mm']), 4),
                             rule_length_mm={short: round(facts['tuned_mm'], 4),
                                             long_: round(facts['partner_after_mm'], 4)},
                             rule_gain_mm=round(facts['rule_gain_mm'], 4),
                             centreline_gain_mm=round(facts['centreline_gain_mm'], 4),
                             coupled_mm=[facts['coupled_before_mm'], facts['coupled_after_mm']],
                             new_violations=[[k[0]] + list(k[1]) for k in facts['new_violations'].elements()][:5],
                             board=str(candidate), sha256=campaign.sha(candidate))
            report['tries'].append(entry)
            if entry.get('accepted'):
                won = entry
                break
        if won:
            break
    if won:
        campaign.write_output(Path(won['board']), out_board)
        report['kept'] = won['trial']
        report['rule_length_mm']['after'] = won['rule_length_mm']
        report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
    code, report['verdict'] = outcome(report['tries'], won)
    (work / 'tuning.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return code, report


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    options = {}
    for flag in ('--net', '--max-skew-mm', '--max-coupled-span-mm'):
        if flag in argv:
            at = argv.index(flag)
            if at + 1 >= len(argv):
                print(USAGE, file=sys.stderr)
                return 2
            options[flag] = argv[at + 1]
            argv = argv[:at] + argv[at + 2:]
    if len(argv) != 3 or '--max-skew-mm' not in options:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        code, report = match_pair(argv[0], argv[1], argv[2], float(options['--max-skew-mm']),
                                  options.get('--net'), float(options.get('--max-coupled-span-mm', 0.0)))
    except Exception as error:                       # tooling or bad input: exit 2, named
        print(json.dumps({'error': '%s: %s' % (type(error).__name__, error)}), file=sys.stderr)
        return 2
    print(json.dumps({k: report.get(k) for k in ('pair', 'tuned_net', 'verdict', 'kept', 'rule_length_mm',
                                                 'max_skew_mm', 'max_coupled_span_mm', 'output')}, indent=2))
    return code


if __name__ == '__main__':
    sys.exit(main())

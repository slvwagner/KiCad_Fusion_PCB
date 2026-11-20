"""Does the native pre-check change what the link closer produces?  A measuring instrument.

Runs ``pns.close`` twice on copies of one board -- once with the native
pre-check, once without -- and compares the outcome: the links accepted, the
open count, and the final board's copper as a multiset.  The pre-check may
only save time; a different board is a finding.

    python -m kicad_fusion.autoroute.precheck_trial <board> <profile.json> <work>

Exit 0 same result, 5 a different result (or the pre-check's own audit found a
differing verdict), 6 the pre-check was not used so nothing was shown, 2 tooling.  Writes
``<work>/precheck-trial.json`` with both timings and how each candidate was
judged.
"""

import json
import sys
import time
from collections import Counter
from pathlib import Path

from . import AutorouteError, campaign, pns


def _copper(board):
    from ..verify import copper
    from . import fastfail
    return Counter(fastfail._key(o) for o in copper.read_copper(board) if o['kind'] in ('wire', 'via'))


def summarise(report, seconds):
    tries = [t for link in report.get('links') or [] for t in link.get('tries') or []]
    judged = Counter(t.get('checked_by', 'not judged') for t in tries)
    confirmed = [t['native_check'].get('agrees') for t in tries
                 if isinstance(t.get('native_check'), dict) and 'agrees' in t['native_check']]
    return {'seconds': round(seconds, 1), 'verdict': report.get('verdict'),
            'final': report.get('final'), 'kept_links': report.get('kept_links'),
            'accepted': [(link['net'], link.get('accepted')) for link in report.get('links') or []],
            'candidates': len(tries), 'judged_by': dict(judged),
            'native_then_engine': len(confirmed), 'native_and_engine_agreed': sum(1 for a in confirmed if a),
            'native_check': report.get('native_check'),
            'output_sha256': (report.get('output') or {}).get('sha256')}


def compare(board, profile, work, protected=()):
    """Run the link closer with and without the pre-check; return the comparison."""
    board, work = Path(board).resolve(), Path(work).resolve()
    if work == board.parent or board.parent in work.parents:
        raise AutorouteError('work must not be, or sit inside, the board\'s folder')
    result = {'schema_version': 1, 'input': {'path': str(board), 'sha256': campaign.sha(board)}, 'runs': {}}
    outputs = {}
    for name, enabled in (('with_precheck', True), ('without_precheck', False)):
        search = dict(profile.get('search') or {}, native_precheck=enabled)
        folder = work / name
        out = folder / 'out' / board.name
        began = time.perf_counter()
        _code, report = pns.close.__wrapped__(board, folder, out, dict(profile, search=search), protected=protected)
        result['runs'][name] = summarise(report, time.perf_counter() - began)
        result['runs'][name]['precheck_used'] = report.get('native_precheck')
        outputs[name] = out if out.is_file() else None
    a, b = result['runs']['with_precheck'], result['runs']['without_precheck']
    same_copper = (outputs['with_precheck'] is None and outputs['without_precheck'] is None) or (
        None not in outputs.values() and _copper(outputs['with_precheck']) == _copper(outputs['without_precheck']))
    result['same'] = {'accepted_links': a['accepted'] == b['accepted'], 'final': a['final'] == b['final'],
                      'copper': same_copper}
    # "same" proves something only when the pre-check was really used and its
    # own audit found no differing verdict
    exercised = bool(a.get('precheck_used')) and (a.get('native_check') or {}).get('refused', 0) > 0
    audit_clean = (a.get('native_check') or {}).get('disagreed', 1) == 0
    result['precheck_exercised'], result['audit_clean'] = exercised, audit_clean
    result['status'] = ('differs' if not all(result['same'].values()) or not audit_clean
                        else 'same' if exercised else 'not_verified')
    result['speedup'] = round(b['seconds'] / a['seconds'], 2) if a['seconds'] else None
    work.mkdir(parents=True, exist_ok=True)
    (work / 'precheck-trial.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return result


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[7].strip(), file=sys.stderr)
        return 2
    try:
        result = compare(argv[0], campaign.load_profile(argv[1]), argv[2])
    except Exception as error:                       # tooling: exit 2, named
        print(json.dumps({'error': '%s: %s' % (type(error).__name__, error)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return {'same': 0, 'differs': 5, 'not_verified': 6}[result['status']]


if __name__ == '__main__':
    sys.exit(main())

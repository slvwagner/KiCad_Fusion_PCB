"""Where does one candidate check spend its time?  A measuring instrument.

A routing candidate is judged by several separate engine processes
(``pns._measure`` and ``boards.net_clusters``): a worker that refills the
pours and counts opens, kicad-cli's DRC with a refill, and a worker that
reads the copper clusters.  This times each on a private
copy of a board, so the cost of a check is a measurement, not an assumption,
and a faster check can be compared against it.

    python -m kicad_fusion.autoroute.check_timing <board> <work> [--repeat N]

Writes ``<work>/check-timing.json`` and prints it.  The input is never written.
"""

import json
import shutil
import sys
import time
from pathlib import Path

from . import AutorouteError, boards, campaign


def calls():
    """The engine calls of one candidate check, in order: ``[(label, fn(board, folder))]``."""
    return [
        ('worker: refill and count opens', lambda b, d: boards.refill_and_count(b)),
        ('kicad-cli DRC with refill', lambda b, d: campaign._drc(b, d / 'drc-refill.json')),
        ('worker: copper clusters', lambda b, d: boards.net_clusters(b)),
    ]


def former_calls():
    """Calls a check used to make and no longer does, kept for comparison.

    ``boards.verify`` ran a second DRC whose result no gate read (measured:
    4.0 of 14.8 s per check on a six-layer board); the gates now call
    ``boards.refill_and_count``.
    """
    from ..fab import gate
    return [('kicad-cli DRC (dropped: result was unused)', lambda b, d: gate.run_drc(b, d / 'drc-plain.json'))]


def measure(board, work, repeat=1, extra=()):
    """Time every call ``repeat`` times on a copy of ``board``; return the report.

    ``extra`` -- more ``(label, fn(board, folder))`` rows to time beside them.
    """
    from ..review.playground import copy_electronics
    board, work = Path(board).resolve(), Path(work).resolve()
    if work == board.parent or board.parent in work.parents or work in board.parent.parents:
        raise AutorouteError('work must not be, hold or sit inside the board\'s folder')
    folder = work / 'copy'
    if folder.exists():
        shutil.rmtree(folder)
    copy_electronics(board.parent, folder)
    copy = folder / board.name
    rows = []
    for label, fn in list(calls()) + list(former_calls()) + list(extra):
        seconds = []
        for _ in range(repeat):
            began = time.perf_counter()
            fn(copy, folder)
            seconds.append(round(time.perf_counter() - began, 3))
        rows.append({'call': label, 'seconds': seconds, 'best': min(seconds)})
    report = {'schema_version': 1, 'board': {'path': str(board), 'sha256': campaign.sha(board)},
              'repeat': repeat, 'calls': rows,
              'check_total_best': round(sum(r['best'] for r in rows[:len(calls())]), 3)}
    work.mkdir(parents=True, exist_ok=True)
    (work / 'check-timing.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    repeat = 1
    if '--repeat' in argv:
        at = argv.index('--repeat')
        if at + 1 >= len(argv):
            print(__doc__.strip().splitlines()[-3].strip(), file=sys.stderr)
            return 2
        if not argv[at + 1].isdigit() or int(argv[at + 1]) < 1:
            print(__doc__.strip().splitlines()[-3].strip(), file=sys.stderr)
            return 2
        repeat = int(argv[at + 1])
        argv = argv[:at] + argv[at + 2:]
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[-3].strip(), file=sys.stderr)
        return 2
    try:
        report = measure(argv[0], argv[1], repeat)
    except Exception as error:                       # tooling: exit 2, named
        print(json.dumps({'error': '%s: %s' % (type(error).__name__, error)}), file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())

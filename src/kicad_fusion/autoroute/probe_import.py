"""Time one session import in the current process context (diagnostic).

``python -m kicad_fusion.autoroute.probe_import <board> <session> <out> <report.json> [seconds]``

Writes ``{"seconds": .., "ok": .., "error": ..}`` to the report.  Run once from a
normal shell and once from a hidden launch (``Start-Process -WindowStyle
Hidden``) to tell whether the launch context, not the data, makes the engine
wait (measured 2026-11-19: the same import finished in 7 s from a shell and
sat idle in a hidden chain).
"""

import json
import sys
import time
from pathlib import Path

from . import boards


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 4:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    board, ses, out, report = argv[:4]
    limit = float(argv[4]) if len(argv) > 4 else 180.0
    began = time.perf_counter()
    result = {'ok': False}
    try:
        detail = boards._run_worker('import', board, ses, out, timeout=limit)
        result.update(ok=True, phases=detail.get('seconds'))
    except Exception as error:                       # the probe reports, never hides
        result['error'] = type(error).__name__ + ': ' + str(error)[:200]
    result['seconds'] = round(time.perf_counter() - began, 1)
    Path(report).write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return 0 if result['ok'] else 5


if __name__ == '__main__':
    sys.exit(main())

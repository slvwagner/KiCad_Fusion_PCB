"""Measure a routing pass against the board it was given -- two measures.

Only one of them can be trusted for progress:

- **Engine connectivity count** (``GetConnectivity().GetUnconnectedCount``):
  uncapped, read before and after.  This is the number that moves.
- **DRC findings by type**: real per category, but the report's
  ``unconnected_items`` list is capped and reshuffles whenever any connection
  changes -- it sat at the cap across four different boards in the measured
  case.  The caps are flagged, never trusted: this report reuses
  ``fab.gate.parse_drc_report`` so its ``counts_reliable`` flag travels with
  the numbers.

And the report is bound to the board: the parsed report's ``source`` field must
name the board actually passed.  The source tool read whatever JSON was on
disk, so a failed DRC behind a stale report read as this run's findings --
measured defect, fixed here by refusing the mismatch.

Adapted from a measured pipeline; see vendor/PROVENANCE.md.
"""

import tempfile
from pathlib import Path

from . import AutorouteError
from ..fab import gate as gate_module
from .boards import unconnected_count


def measure_route(before_board, after_board, outdir=None, cli=None):
    """Measure ``after_board`` against ``before_board``; return the measures.

    Raises :class:`AutorouteError` when a DRC report names a different board
    than the one it was asked to check -- the report is evidence *about* its
    source, or it is not evidence.
    """
    before_board, after_board = str(before_board), str(after_board)
    first = unconnected_count(before_board)
    second = unconnected_count(after_board)

    def report_for(board, name):
        work = Path(outdir) if outdir else Path(tempfile.mkdtemp())
        out = work / f'{name}.json'
        gate_module.run_drc(board, out, cli=cli)
        if not out.is_file():
            raise AutorouteError(f'DRC produced no report for {board}')
        parsed = gate_module.parse_drc_report(out)
        source = parsed.get('source')
        if source != Path(board).name:
            raise AutorouteError(
                f'DRC report names {source!r}, not {Path(board).name!r}: '
                f'stale or mismatched evidence is refused')
        return parsed

    before = report_for(before_board, 'before')
    after = report_for(after_board, 'after')

    by_type = {}
    for kind in sorted({v['type'] for v in before['violations']}
                       | {v['type'] for v in after['violations']}):
        b = sum(1 for v in before['violations'] if v['type'] == kind)
        a = sum(1 for v in after['violations'] if v['type'] == kind)
        if a != b:
            by_type[kind] = {'before': b, 'after': a, 'delta': a - b}

    return {
        'engine_unconnected': {'before': first, 'after': second,
                               'delta': second - first},
        'drc_counts': {'before': before['count'], 'after': after['count']},
        'drc_by_type': by_type,
        'counts_reliable': {'before': before['counts_reliable'],
                            'after': after['counts_reliable']},
        'unconnected_list': {
            'before': before['unconnected_count'],
            'after': after['unconnected_count'],
            'note': 'the report list is capped and reshuffles; the engine '
                    'count above is the progress measure'},
    }

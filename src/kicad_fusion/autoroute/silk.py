"""Clear silkscreen DRC warnings by editing the silk, never the rules.

Measured on a routed playground board (2026-11-05): every remaining DRC
finding was silkscreen -- connector outline segments drawn straight through
their own pads (``silk_over_copper``, "Silkscreen clipped by solder mask"),
Value fields of neighbouring connectors colliding (``silk_overlap``) and one
clipped by the board edge (``silk_edge_clearance``).  The pass reads the
engine's own DRC report to name the footprints involved, then asks the worker
(KiCad's python) to

* clip those footprints' silk segments against their pads' mask openings,
  inflated by the board's silk clearance plus half the stroke, and
* move the named Value fields from silkscreen to the same side's Fab layer
  (the field is kept; only its layer changes).

No clearance, severity or constraint is touched.  The engine judges: the
candidate is kept only if silk findings fall, non-silk findings do not rise
and the unconnected count does not rise.  The input is never written.
"""

import json
import re
import shutil
from pathlib import Path

from . import boards, campaign
from .. import telemetry

_OWNER = re.compile(r'^(?:Segment|Arc|Circle|Polygon|Rectangle|Line) of (\S+) on [FB]\.Silkscreen')
_VALUE = re.compile(r'^Value field of (\S+)')


def plan_from_drc(report):
    """Footprints to trim and Value fields to move, read from a DRC report."""
    trim, values = set(), set()
    for violation in report.get('violations') or []:
        kind = str(violation.get('type', ''))
        if not kind.startswith('silk'):
            continue
        for item in violation.get('items') or []:
            text = str(item.get('description', ''))
            value = _VALUE.match(text)
            if value and kind in ('silk_overlap', 'silk_edge_clearance'):
                values.add(value.group(1))
            owner = _OWNER.match(text)
            if owner and kind == 'silk_over_copper':
                trim.add(owner.group(1))
    return {'trim_refs': sorted(trim), 'value_to_fab_refs': sorted(values)}


_LIB = re.compile(r'\(lib\s+\(name\s+"([^"]+)"\).*?\(uri\s+"([^"]+)"\)', re.S)


def project_libraries(project_dir):
    """Footprint libraries of ``project_dir``'s fp-lib-table that live inside it.

    Only ``${KIPRJMOD}`` entries qualify: a global or absolute library is
    shared with other projects and is never written by a board pass."""
    table = Path(project_dir) / 'fp-lib-table'
    if not table.is_file():
        return {}
    found = {}
    for name, uri in _LIB.findall(table.read_text(encoding='utf-8')):
        if uri.startswith('${KIPRJMOD}/'):
            path = (Path(project_dir) / uri[len('${KIPRJMOD}/'):]).resolve()
            if path.is_dir() and Path(project_dir).resolve() in path.parents:
                found[name] = str(path)
    return found


def silk_count(report):
    return sum(1 for v in report.get('violations') or []
               if str(v.get('type', '')).startswith('silk'))


def _measure(board):
    drc = campaign._drc(board, Path(board).parent / 'drc.json')
    return {'unconnected': boards.refill_and_count(board)['unconnected'],
            'non_silk': campaign.non_silk(drc), 'silk': silk_count(drc),
            'drc_objects': len(drc.get('violations') or [])}, drc


@telemetry.routing_pass('autoroute.silk_clear')
def clear(board_path, work, out_board):
    """Run one gated silk-clearing pass; return ``(code, report)``."""
    from ..review.playground import copy_electronics
    board_path, work, out_board = Path(board_path), Path(work), Path(out_board)
    work.mkdir(parents=True, exist_ok=True)
    current = work / 'input' / board_path.name
    copy_electronics(board_path.parent, current.parent)
    before, drc = _measure(current)
    plan = plan_from_drc(drc)
    report = {'schema_version': 1,
              'input': {'path': str(board_path), 'sha256': campaign.sha(board_path)},
              'baseline': before, 'plan': plan}
    if not plan['trim_refs'] and not plan['value_to_fab_refs']:
        report['verdict'] = 'nothing_to_clear'
    else:
        trial_dir = work / 'try-01'
        copy_electronics(current.parent, trial_dir)
        trial = trial_dir / board_path.name
        plan_path = trial_dir / 'silk-plan.json'
        plan_path.write_text(json.dumps(dict(plan, libraries=project_libraries(trial_dir)),
                                        indent=2), encoding='utf-8')
        report['edit'] = boards._run_worker('silk-clear', current, trial, plan_path)
        after, _ = _measure(trial)
        clauses = {'silk_fell': after['silk'] < before['silk'],
                   'non_silk_held': after['non_silk'] <= before['non_silk'],
                   'opens_not_increased': after['unconnected'] <= before['unconnected']}
        report.update(final=after, clauses=clauses)
        if all(clauses.values()):
            # the output is the whole project: the board and the library
            # entries written back with it must travel together
            copy_electronics(trial_dir, out_board.parent)
            if out_board.name != trial.name:
                shutil.copyfile(trial, out_board)
            report['output'] = {'path': str(out_board), 'sha256': campaign.sha(out_board)}
            report['verdict'] = 'improved'
        else:
            report['verdict'] = 'refused'
    (work / 'silk.json').write_text(json.dumps(report, indent=2, default=str) + '\n',
                                    encoding='utf-8')
    left = report.get('final', before) if report['verdict'] == 'improved' else before
    # findings that remain are reported, never folded into a pass (exit 5)
    return (0 if left['silk'] == 0 and left['non_silk'] == 0 else 5), report

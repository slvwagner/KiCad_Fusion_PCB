"""Worker for the filled-pour export — runs under KiCad's bundled python.

The host interpreter never imports pcbnew (the package's spawn pattern,
``autoroute/boards.py`` style): this script loads one board, exports the
SAVED zone fills — never computing a fill itself; the caller refills or
builds the exact candidate first and lets this read it — and writes the
result JSON to a file; stdout is unusable because pcbnew prints SWIG
teardown noise at interpreter exit.  Failures exit 3 with the message on
stderr.

Usage: ``fills_worker.py --result PATH board.kicad_pcb``
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path


def to_mm(nanometres):
    # pcbnew's internal unit is the nanometre
    return round(nanometres / 1e6, 6)


def chain_points(chain):
    return [[to_mm(chain.CPoint(i).x), to_mm(chain.CPoint(i).y)]
            for i in range(chain.PointCount())]


def op_fills(board_path):
    import pcbnew
    board = pcbnew.LoadBoard(str(board_path))
    islands = []
    rule_areas = 0
    for zone in board.Zones():
        if zone.GetIsRuleArea():
            rule_areas += 1
            continue
        for layer in zone.GetLayerSet().Seq():
            polys = zone.GetFilledPolysList(layer)
            for i in range(polys.OutlineCount()):
                islands.append({
                    'net': zone.GetNetname(),
                    'layer': pcbnew.LSET.Name(layer),
                    'outline': chain_points(polys.COutline(i)),
                    'holes': [chain_points(polys.CHole(i, j))
                              for j in range(polys.HoleCount(i))],
                })
    return {
        'schema_version': 1,
        'board_sha256': hashlib.sha256(Path(board_path).read_bytes()).hexdigest(),
        'kicad_version': str(pcbnew.GetBuildVersion()),
        'rule_areas': rule_areas,
        'islands': islands,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--result', type=Path, required=True)
    parser.add_argument('board', type=Path)
    args = parser.parse_args()
    try:
        payload = op_fills(args.board)
    except SystemExit as request:
        if request.code != 3:
            raise
        print(str(request), file=sys.stderr)
        raise
    except Exception as error:
        print('%s: %s' % (type(error).__name__, error), file=sys.stderr)
        raise SystemExit(3)
    args.result.write_text(json.dumps(payload) + '\n', encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
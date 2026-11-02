"""Fills as evidence: the refilled pours' actual islands, hash-bound.

Adopted from the predecessor repository's ``export_native_fills.py`` (see
``vendor/PROVENANCE.md``): one board's SAVED zone fills become a JSON
artifact — net, layer, outline and holes per island — that downstream
passes consume instead of re-deriving pour truth (the island graph, the
stitch reconciliation, the pour-preservation checks all read this).

Measured deltas from the source, deliberate:

- **Board coordinates are the truth here.** The source translated every
  point into its original EAGLE frame (position-derived offset y-negated).
  This port exports the board's own millimetres — the board it read from
  is the coordinate authority; no element-lookup offset can move it.
- **A zone fills several layers.** The source read ``zone.GetLayer()``
  (their zones were single-layer). Here every copper layer in
  ``GetLayerSet()`` with saved fill is exported, one island list each.
- **The binding is the board bytes themselves**, reported with the same
  sha twice (host-computed before the spawn, worker-computed after the
  load) so a moved file fails loudly — the source bound a conversion
  sidecar's hashes; there is no sidecar vocabulary in this repo.

Exit codes: 0 on an export; 2 on tooling failure (missing KiCad, refused
read — the source exited 2-class failures only through the harness; this
module's caller pattern is the worker's exit 3).
"""
import argparse
import hashlib
import json
import tempfile
from pathlib import Path

from .. import env

WORKER = Path(__file__).with_name('fills_worker.py')


def export(board_path, *, timeout=300):
    """The board's saved fills as a JSON-ready dict, or raise on failure.

    The report carries the board's sha256 once from the host (the bytes it
    hashed) and once from the worker (the bytes the engine loaded); a
    disagreeing pair is a refused export, never a silently shifted pour.
    """
    board_path = Path(board_path)
    host_sha = hashlib.sha256(board_path.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory(prefix='kfr-fills-') as temp:
        result = Path(temp) / 'fills.json'
        run = env.run_hidden(
            [str(env.kicad_python()), '-I', '-X', 'utf8', str(WORKER),
             '--result', str(result), str(board_path)],
            timeout=timeout)
        if run.returncode != 0:
            detail = run.stderr.strip() or run.stdout.strip()[-2000:]
            raise ValueError('fills worker failed with exit %d: %s'
                             % (run.returncode, detail or '(no engine output)'))
        payload = json.loads(result.read_text(encoding='utf-8'))
    if payload.get('board_sha256') != host_sha:
        raise ValueError('the board changed between the hash and the load '
                         '(host %s, engine %s)' % (host_sha[:12],
                                                   payload.get('board_sha256', '')[:12]))
    payload['board_sha256'] = host_sha   # one truth: the host's own bytes
    payload['boards_agree'] = True
    return payload


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('board', type=Path)
    ap.add_argument('--output', type=Path,
                    help='report path (default: stdout)')
    args = ap.parse_args(argv)
    try:
        payload = export(args.board)
    except (OSError, ValueError) as error:
        print(json.dumps({'error': str(error)}))
        return 2
    text = json.dumps(payload, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding='utf-8')
    else:
        print(text, end='')
    print('Exported %d filled islands (%d rule areas skipped).'
          % (len(payload['islands']), payload['rule_areas']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
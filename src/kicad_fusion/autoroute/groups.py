"""Signal groups: nets that travel together, read from the board.

A person routing a board does not route 40 nets; they route "the address bus
from the connector to the memory", "the encoder pair", "the LED row".  Nets
belong together when they join the **same set of components** -- that is the
whole definition here, and it needs no names: a bus is a bundle of nets with
one connection signature.  Names only *order* a group (``A0, A1 ... A10``
sort numerically), they never form one.

Poured nets (the ground and supply planes, :func:`stack.poured_nets`) and the
profile's power nets are not signals and never join a group.

For each group the module also states the **corridor**: the pin centroid at
each component and the straight line between them, the path a bundle should
follow.  The routing order inside a group is taken across that corridor, so
neighbouring pins get neighbouring tracks and the bundle does not cross
itself.

CLI: ``python -m kicad_fusion.autoroute.groups <board> [profile.json] [--through-series]``.
"""

import json
import math
import re
import sys
from pathlib import Path

from . import stack


def _natural(name):
    return [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', name)]


def pads_by_net(board):
    """``{net: [(ref, pad, x, y)]}`` from the board's footprints (sexpr model)."""
    from ..ir.sexpr import parse
    from .maze import BoardModel, Profile
    tree = parse(Path(board).read_text(encoding='utf-8'))
    p = Profile(track_width=0.2, clearance=0.2, hole_clearance=0.2,
                drill_clearance=0.2, via_drill=0.3, via_diameter=0.6)
    model = BoardModel(tree, {'Default': p})
    out = {}
    for pad in model.pads:
        if not pad.net or '.' not in pad.label:
            continue
        ref, num = pad.label.split('.', 1)
        out.setdefault(pad.net, []).append((ref, num, pad.x, pad.y))
    return out


def find(board, profile=None, min_size=2, max_refs=6, through_series=False, nets=None):
    """Groups of signal nets sharing one connection signature, largest first.

    ``max_refs`` -- a net touching more components than this is distribution
    (a supply rail, a reset line), not a bus member; on a board whose pours
    were stripped the ground net is otherwise just another "signal".

    ``through_series`` -- see through two-pad parts that sit *in* a signal
    (both pads on signal nets): ``U3 -R1- J5`` is one signal U3..J5.  The
    group then lists ``signals`` (the net chains) and ``series`` (the parts);
    the bundle router takes only plain groups.  Measured limit: a two-pin
    load connector between two drivers (a motor on two half-bridges) reads as
    a series part; listing those nets as the profile's ``power_nets`` keeps
    them out, as it should for load current anyway.
    """
    profile = profile or {}
    skip = set(stack.ground_nets(profile, board)) | set(profile.get('power_nets') or [])
    nets = nets if nets is not None else pads_by_net(board)
    signal = {n for n, pads in nets.items()
              if n not in skip and not n.startswith('unconnected-')
              and 2 <= len({p[0] for p in pads}) <= max_refs}
    chains = {n: {n} for n in signal}
    series = set()
    if through_series:
        by_ref = {}
        for n in signal:
            for ref, num, _x, _y in nets[n]:
                by_ref.setdefault(ref, set()).add((num, n))
        all_pads = {}
        for n, pads in nets.items():
            for ref, num, _x, _y in pads:
                all_pads.setdefault(ref, set()).add(num)
        parent = {n: n for n in signal}

        def root(n):
            while parent[n] != n:
                parent[n] = parent[parent[n]]
                n = parent[n]
            return n
        # A two-pad part on two signal nets is a *candidate*; a two-pin
        # connector carrying two signals looks the same.  It is series only
        # when its two sides lead to different components and at least one
        # side reaches a part that is not itself a candidate -- an endpoint
        # connector's sides lead to series parts or to one shared device.
        candidates = {ref: sorted({n for _num, n in pins}) for ref, pins in by_ref.items()
                      if len(all_pads.get(ref, ())) == 2 and len({n for _num, n in pins}) == 2}
        for ref, (a, b) in candidates.items():
            side_a = {p[0] for p in nets[a]} - {ref}
            side_b = {p[0] for p in nets[b]} - {ref}
            if side_a & side_b:
                continue
            if (side_a | side_b) <= set(candidates):
                continue
            parent[root(a)] = root(b)
            series.add(ref)
        chains = {}
        for n in signal:
            chains.setdefault(root(n), set()).add(n)
    by_sig = {}
    for chain in chains.values():
        refs = tuple(sorted({p[0] for n in chain for p in nets[n]} - series))
        if len(refs) < 2:
            continue
        by_sig.setdefault(refs, []).append(sorted(chain, key=_natural))
    groups = []
    for refs, members in by_sig.items():
        if len(members) < min_size:
            continue
        plain = all(len(c) == 1 for c in members)
        if plain:
            groups.append(_describe(refs, [c[0] for c in members], nets))
        else:
            parts = sorted({p[0] for c in members for n in c for p in nets[n]} & series,
                           key=_natural)
            members = sorted(members, key=lambda c: _natural(c[0]))
            groups.append({'refs': list(refs), 'signals': members, 'series': parts,
                           'nets': sorted((n for c in members for n in c), key=_natural)})
    groups.sort(key=lambda g: (-len(g.get('signals') or g['nets']), g['refs']))
    return groups


def _describe(refs, members, nets):
    centres = {}
    for ref in refs:
        pts = [(x, y) for n in members for r, _num, x, y in nets[n] if r == ref]
        centres[ref] = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    a, b = centres[refs[0]], centres[refs[-1]]
    # Order across the corridor: project each net's pin at the first
    # component onto the corridor's normal.
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length

    def across(net):
        pts = [(x, y) for r, _n, x, y in nets[net] if r == refs[0]]
        x, y = pts[0]
        return (x - a[0]) * nx + (y - a[1]) * ny

    order = sorted(members, key=across)
    return {'refs': list(refs), 'nets': sorted(members, key=_natural), 'order': order,
            'corridor': {'from': [round(v, 3) for v in a], 'to': [round(v, 3) for v in b],
                         'length_mm': round(length, 2)}}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(__doc__.strip().splitlines()[-1])
        return 2
    files = [a for a in argv[1:] if not a.startswith('--')]
    profile = json.loads(Path(files[0]).read_text(encoding='utf-8-sig')) if files else {}
    print(json.dumps(find(argv[0], profile, through_series='--through-series' in argv), indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())

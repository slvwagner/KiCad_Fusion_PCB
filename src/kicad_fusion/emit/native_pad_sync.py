"""Bring KiCad footprint pads in line with the owner's native (managed-library) packages.

When the owner's library is the reference for a part -- its package in the native template
(``emit.fusion_native_template``) is not what the KiCad footprint carries -- the KiCad board
follows the library: each pad whose position or size differs is rewritten from the native
package. Nothing else of the footprint is touched (graphics, courtyard, model), and no pad is
added, removed or renamed: a different pad set is refused.

The package-to-footprint frame is not assumed. It is measured per part from the export's own
package (``reference``: the same part as the exporter wrote it from this KiCad footprint):
every pad of that package must map onto the KiCad pad of the same name by one axis-sign
transform (x' = sx*x, y' = sy*y) with the KiCad pad angle equal to the package rotation plus
one constant offset; otherwise the part is refused. The native pads are then placed through
that transform. DRC of the result is the caller's (``review.board_revision``).
"""

import math

from ..ir.sexpr import children, child

EPS = 1e-4


def _package(board, element):
    libs = [l for l in board.findall('libraries/library')
            if l.get('name') == element.get('library') and l.get('urn', '') == element.get('library_urn', '')]
    if len(libs) != 1:
        raise ValueError('Library of %s absent or ambiguous' % element.get('name'))
    found = [p for p in libs[0].findall('packages/package') if p.get('name') == element.get('package')]
    if len(found) != 1:
        raise ValueError('Package of %s absent' % element.get('name'))
    return {p.get('name'): p for p in found[0] if p.tag in ('smd', 'pad')}


def _rot(p):
    r = (p.get('rot') or 'R0').replace('M', '').replace('S', '')
    return float(r.replace('R', '') or 0)


def _fmt(v):
    return ('%.6f' % v).rstrip('0').rstrip('.')


def plan(tree, native, reference, aliases=None):
    """Pad changes for every part whose native package differs from the export's package."""
    nb = native['brd'].find('drawing/board'); rb = reference['brd'].find('drawing/board')
    nel = {e.get('name'): e for e in nb.findall('elements/element')}
    rel = {e.get('name'): e for e in rb.findall('elements/element')}
    aliases = aliases or {}
    fps = {next(str(p[2]) for p in children(fp, 'property') if p[1] == 'Reference'): fp for fp in children(tree, 'footprint')}
    changes = []
    for ref, fp in sorted(fps.items()):
        name = aliases.get(ref, ref)
        if name not in nel or name not in rel:
            continue
        npads, rpads = _package(nb, nel[name]), _package(rb, rel[name])
        kpads = {str(p[1]): p for p in children(fp, 'pad')}
        if set(npads) != set(rpads) or set(rpads) != set(kpads):
            raise ValueError('Pad set of %s differs between the native package and the KiCad footprint' % ref)
        differing = [n for n in npads if any(npads[n].get(k) != rpads[n].get(k) for k in ('x', 'y', 'dx', 'dy', 'rot', 'diameter', 'drill'))]
        # a change of shape, corner roundness or copper layer is not carried by this sync:
        # it is refused rather than left behind while position and size are taken over
        unsupported = [(n, k) for n in npads for k in ('shape', 'roundness', 'layer')
                       if npads[n].get(k) != rpads[n].get(k)]
        if unsupported:
            raise ValueError('Pad %s of %s changes %s in the native package; this sync carries only position, '
                             'size and drill' % (unsupported[0][0], ref, unsupported[0][1]))
        if not differing:
            continue
        # measure the frame on the export's package, which this KiCad footprint produced
        sx = sy = None; offset = None
        for n, rp in rpads.items():
            k = child(kpads[n], 'at'); kx, ky = float(k[1]), float(k[2]); ka = float(k[3]) if len(k) > 3 else 0.0
            fx, fy = float(rp.get('x')), float(rp.get('y'))
            for axis, f, kv in (('x', fx, kx), ('y', fy, ky)):
                if abs(f) > EPS:
                    s = 1 if abs(kv - f) < EPS else -1 if abs(kv + f) < EPS else None
                    if s is None:
                        raise ValueError('No axis-sign frame for %s pad %s' % (ref, n))
                    if axis == 'x':
                        if sx not in (None, s): raise ValueError('Inconsistent x frame for %s' % ref)
                        sx = s
                    else:
                        if sy not in (None, s): raise ValueError('Inconsistent y frame for %s' % ref)
                        sy = s
                elif abs(kv) > EPS:
                    raise ValueError('Pad %s of %s off its package origin axis' % (n, ref))
            o = (ka - _rot(rp)) % 360
            if offset is not None and abs((o - offset + 180) % 360 - 180) > EPS:
                raise ValueError('Inconsistent pad angle frame for %s' % ref)
            offset = o
        sx, sy = sx or 1, sy or -1
        for n in differing:
            np_ = npads[n]
            changes.append(dict(reference=ref, pad=n,
                                at=[sx * float(np_.get('x')), sy * float(np_.get('y')), (_rot(np_) + offset) % 360],
                                size=[float(np_.get('dx') or np_.get('diameter')), float(np_.get('dy') or np_.get('diameter'))],
                                drill=float(np_.get('drill')) if np_.get('drill') else None,
                                before=[float(v) for v in child(kpads[n], 'at')[1:3]]))
    return changes


def apply(tree, changes):
    """Validate the whole batch before mutation; retain drill position metadata."""
    fps = {next(str(p[2]) for p in children(fp, 'property') if p[1] == 'Reference'): fp for fp in children(tree, 'footprint')}
    prepared = []
    for c in changes:
        pad = next(p for p in children(fps[c['reference']], 'pad') if str(p[1]) == c['pad'])
        at = child(pad, 'at')
        size = child(pad, 'size')
        if at is None or size is None:
            raise ValueError('Pad %s.%s lacks position or size' % (c['reference'], c['pad']))
        coords = [float(v) for v in c['at']]
        dimensions = [float(v) for v in c['size']]
        if len(coords) != 3 or len(dimensions) != 2 or not all(math.isfinite(v) for v in coords + dimensions) or min(dimensions) <= 0:
            raise ValueError('Pad change requires finite position and positive dimensions')
        at_values = [_fmt(coords[0]), _fmt(coords[1])] + ([_fmt(coords[2])] if abs(coords[2]) > EPS else [])
        size_values = [_fmt(v) for v in dimensions]
        drill = child(pad, 'drill')
        drill_value = None
        if c.get('drill') is not None:
            if drill is None:
                raise ValueError('Pad %s.%s gains a drill in the native package; a pad type change is not carried'
                                 % (c['reference'], c['pad']))
            if len(drill) < 2:
                raise ValueError('Pad %s.%s has no drill diameter' % (c['reference'], c['pad']))
            if 'oval' in [str(v) for v in drill[1:]]:
                raise ValueError('Pad %s.%s has an oval drill; a round native drill is a shape change, not carried'
                                 % (c['reference'], c['pad']))
            value = float(c['drill'])
            if not math.isfinite(value) or value <= 0:
                raise ValueError('Pad drill diameter must be finite and positive')
            drill_value = _fmt(value)
        elif drill is not None and 'drill' in c:
            raise ValueError('Pad %s.%s loses its drill in the native package; a pad type change is not carried'
                             % (c['reference'], c['pad']))
        prepared.append((at, at_values, size, size_values, drill, drill_value))
    for at, at_values, size, size_values, drill, drill_value in prepared:
        at[1:] = at_values
        size[1:] = size_values
        if drill_value is not None:
            drill[1] = drill_value  # retain (offset x y) and any other drill metadata
    return tree

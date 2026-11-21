"""Conservative import repairs: redundant circular bores and explicit thickness.

Keep all pads, drills, copper, rules and placements. Remove only board circles
duplicated by footprint Edge.Cuts, or footprint circles wholly inside a co-centred
round NPTH drill. Unknown shapes stay untouched. Corrections are opt-in inputs.
"""
import math
from .. import board_thickness
from ..ir.sexpr import Node, child, children, dumps, value


def _xy(node, tag):
    found = child(node, tag)
    return tuple(float(v) for v in found[1:3]) if found is not None else None


def _circle(node):
    if value(node, 'layer') != 'Edge.Cuts': return None
    center, end = _xy(node, 'center'), _xy(node, 'end')
    if center is None or end is None: return None
    return (*center, math.dist(center, end))


def repair(tree, *, dedupe_circles=False, remove_drill_overlays=False, thickness_mm=None):
    changes = []
    footprint_circles = []
    for fp in children(tree, 'footprint'):
        ref = next((str(p[2]) for p in children(fp, 'property') if p[1] == 'Reference'), '')
        at = child(fp, 'at'); x,y = map(float, at[1:3])
        angle = math.radians(float(at[3]) if len(at)>3 else 0)
        for circle in list(children(fp, 'fp_circle')):
            geometry = _circle(circle)
            if geometry is None: continue
            cx,cy,r = geometry
            covered = False
            if remove_drill_overlays:
                for pad in children(fp, 'pad'):
                    drill = child(pad, 'drill')
                    if len(pad)<4 or pad[2]!='np_thru_hole' or drill is None or len(drill)!=2: continue
                    pos = _xy(pad, 'at')
                    if pos is not None and math.dist((cx,cy),pos)<1e-7 and r <= float(drill[1])/2 + 1e-7:
                        fp.remove(circle)
                        changes.append(dict(kind='redundant_edge_circle_inside_npth', reference=ref,
                            uuid=value(circle,'uuid'), retained_drill_mm=float(drill[1]), radius_mm=r))
                        covered = True
                        break
            if not covered:
                footprint_circles.append((x+cx*math.cos(angle)+cy*math.sin(angle),
                    y-cx*math.sin(angle)+cy*math.cos(angle),r,ref))
    if dedupe_circles:
        for circle in list(children(tree,'gr_circle')):
            geometry = _circle(circle)
            if geometry is None: continue
            matches = [p for p in footprint_circles if max(abs(a-b) for a,b in zip(geometry,p[:3])) < 1e-7]
            if matches:
                tree.remove(circle)
                changes.append(dict(kind='duplicate_board_edge_circle', uuid=value(circle,'uuid'), retained_in=matches[0][3]))
    if thickness_mm is not None:
        # A number, never text and never a flag: ``True`` is finite and positive too.
        if isinstance(thickness_mm, bool) or not isinstance(thickness_mm, (int, float)): raise ValueError('Positive board thickness required')
        if not math.isfinite(thickness_mm) or thickness_mm<=0: raise ValueError('Positive board thickness required')
        general = child(tree,'general'); thickness = child(general,'thickness')
        before = float(thickness[1])
        # The engine works from a detailed stack when the board carries one, so a
        # general thickness set beside a stack that sums to another total would
        # be a value the 3D export and the fabrication outputs do not follow.
        # Nothing is scaled here: that case goes through
        # ``python -m kicad_fusion.board_thickness set`` with a dielectric plan.
        stack_sum = _stack_sum(tree)
        if stack_sum is not None and abs(stack_sum - thickness_mm) > board_thickness.TOLERANCE_MM:
            raise ValueError('Board stack sums to %s mm, not the requested %s mm; '
                             'set the thickness with a dielectric plan instead'
                             % (board_thickness.format_mm(stack_sum), board_thickness.format_mm(thickness_mm)))
        if before != thickness_mm:
            thickness[1] = str(thickness_mm)
            changes.append(dict(kind='source_board_thickness', before_mm=before, after_mm=thickness_mm))
    return changes


def _stack_sum(tree):
    """The total of the board's detailed stack, or ``None`` when it carries none."""
    setup = child(tree, 'setup')
    stackup = child(setup, 'stackup') if setup is not None else None
    if stackup is None:
        return None
    probe = Node(['kicad_pcb', Node(['setup', stackup])])
    return board_thickness.read(dumps(probe))['stackup']['sum_mm']

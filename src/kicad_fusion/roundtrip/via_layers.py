"""Verified Fusion useDiameter=13 via layer rules, without geometry dependencies.

Source and adaptations: vendor/PROVENANCE.md.
Outer diameters honor explicit size and annulus minima. Inner rings are computed
from drill/rules, not copied from the outer diameter. Keep the original rules.
"""
import math
def mm(value):
    if value.endswith('mm'): result = float(value[:-2])
    elif value.endswith('mil'): result = float(value[:-3]) * 0.0254
    else: raise ValueError('Unsupported native length unit: ' + value)
    if not math.isfinite(result) or result < 0: raise ValueError('Invalid native length')
    return result


def diameters(drill, explicit, rules):
    if rules.get('useDiameter', '13') != '13':
        raise ValueError('Unverified via layer useDiameter profile')
    result = {}
    for side in ('Outer', 'Inner'):
        ratio = float(rules['rvVia' + side])
        low, high = (mm(rules[k + side]) for k in ('rlMinVia', 'rlMaxVia'))
        if not all(math.isfinite(v) for v in (drill, explicit, ratio, low, high)) or not (drill > 0 and explicit > 0 and 0 <= low <= high and ratio >= 0):
            raise ValueError('Invalid via annular-ring parameters')
        calculated = drill + 2 * max(low, min(high, drill * ratio))
        result[side] = max(explicit, calculated) if side == 'Outer' else calculated
    return result

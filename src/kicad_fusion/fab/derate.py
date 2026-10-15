"""Turn board geometry into labelled ampacity and impedance estimates.

Ampacity and impedance are the two fabrication properties that *feel* computable
from a board and are not, because both depend on inputs a board file does not
carry.  Ampacity depends on the finished copper weight and the thermal environment;
impedance depends on the dielectric material and its exact thickness.  Both are
fixed by a fabricator, not by a designer, so both are estimates here -- and every
function says so, in its result and in its name, rather than presenting a number
as fact.

The formulas are the standard ones (IPC-2221 for current capacity, an IPC-2141
microstrip approximation for impedance).  They are recorded so a human can audit
the estimate, not so the gate can quietly upgrade it to a verification.  The gate
always reports these as ``not_verified`` regardless of how tidy the number looks,
because the inputs -- not the arithmetic -- are what is unverified.
"""

import math

__all__ = [
    'COPPER_OZ_TO_MM', 'MIL_PER_MM', 'MIL_PER_OZ',
    'copper_thickness_mm', 'trace_cross_section_mil2', 'trace_cross_section_mm2',
    'ampacity', 'microstrip_impedance',
]

# Nominal thickness of 1 oz/ft^2 copper, in millimetres, and the mil conversions
# the IPC formulas are written in.  These are physical constants of the formulas,
# not board-specific facts -- see tests/test_no_literals.py for why that matters.
COPPER_OZ_TO_MM = 0.035
MIL_PER_MM = 1.0 / 0.0254
MIL_PER_OZ = 1.378

# IPC-2221 current-capacity constants.  ``k`` differs for external (open-air) and
# internal (buried) traces; the exponents are shared.
_IPC2221_EXTERNAL_K = 0.048
_IPC2221_INTERNAL_K = 0.024
_IPC2221_DT_EXP = 0.44
_IPC2221_AREA_EXP = 0.725


def copper_thickness_mm(weight_oz=1.0):
    """Finished copper thickness for a copper weight, in millimetres."""
    return float(weight_oz) * COPPER_OZ_TO_MM


def trace_cross_section_mil2(width_mm, weight_oz=1.0):
    """A trace's cross-sectional area in square mils, as IPC-2221 wants it."""
    width_mil = float(width_mm) * MIL_PER_MM
    thickness_mil = float(weight_oz) * MIL_PER_OZ
    return width_mil * thickness_mil


def trace_cross_section_mm2(width_mm, weight_oz=1.0):
    """A trace's cross-sectional area in square millimetres."""
    return float(width_mm) * copper_thickness_mm(weight_oz)


def ampacity(width_mm, weight_oz=1.0, delta_t_c=10.0, internal=False):
    """An IPC-2221 current-capacity estimate for one trace.

    Returns a dict, not a bare number: the estimate is only meaningful next to its
    assumptions, and a bare ``amps`` would invite the reader to trust a number the
    module itself does not trust.  ``verified`` is always ``false`` because the
    copper weight and the temperature rise are assumed, not measured.
    """
    area_mil2 = trace_cross_section_mil2(width_mm, weight_oz)
    constant = _IPC2221_INTERNAL_K if internal else _IPC2221_EXTERNAL_K
    amps = constant * (float(delta_t_c) ** _IPC2221_DT_EXP) * (area_mil2 ** _IPC2221_AREA_EXP)
    return {
        'amps': round(amps, 3),
        'width_mm': float(width_mm),
        'weight_oz': float(weight_oz),
        'delta_t_c': float(delta_t_c),
        'internal': bool(internal),
        'formula': 'IPC-2221 I = k * dT^0.44 * A^0.725 (A in mil^2)',
        'verified': False,
        'note': 'copper weight and temperature rise are assumed, not measured',
    }


def microstrip_impedance(width_mm, height_mm, dielectric_constant=4.5, copper_oz=1.0):
    """A microstrip characteristic-impedance estimate, or ``None`` if undefined.

    ``height_mm`` is the dielectric thickness between the trace and its reference
    plane -- the one number a fabricator, and only a fabricator, can supply.  The
    formula is the IPC-2141 approximation for a surface trace on FR-4, which is
    accurate to a few percent *when the inputs are right* and nonsense when they
    are not; the result is labelled as the estimate it is.
    """
    width_mm = float(width_mm)
    height_mm = float(height_mm)
    if width_mm <= 0.0 or height_mm <= 0.0:
        return None
    copper = copper_thickness_mm(copper_oz)
    denominator = 0.8 * width_mm + copper
    if denominator <= 0.0:
        return None
    ratio = 5.98 * height_mm / denominator
    if ratio <= 0.0:
        return None
    ohms = (87.0 / math.sqrt(float(dielectric_constant) + 1.41)) * math.log(ratio)
    return {
        'ohms': round(ohms, 2),
        'width_mm': width_mm,
        'height_mm': height_mm,
        'dielectric_constant': float(dielectric_constant),
        'formula': 'IPC-2141 microstrip Z0 = 87/sqrt(er+1.41) * ln(5.98*h/(0.8*w+t))',
        'verified': False,
        'note': 'dielectric thickness and constant are assumed, not measured',
    }

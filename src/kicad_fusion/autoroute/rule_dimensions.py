"""Combine requested routing dimensions with explicit global project minima."""
import json
import math
from pathlib import Path


def effective_dimensions(board_path, defaults):
    """Preserve the caller's rules, raising sizes to any stated global minimum.

    Netclass dimensions are preferences, not substitutes for fabrication minima.
    Missing global dimensions add no floor here; native DRC still owns omitted
    native defaults and custom rules. No project settings are changed.
    """
    project = json.loads(Path(board_path).with_suffix('.kicad_pro').read_text(encoding='utf-8'))
    stated = project['board']['design_settings'].get('rules') or {}
    result = dict(defaults)
    for key, rule in (('track_width', 'min_track_width'),
                      ('via_drill', 'min_through_hole_diameter'),
                      ('via_diameter', 'min_via_diameter'),
                      ('via_annular_width', 'min_via_annular_width')):
        value = float(stated.get(rule, 0))
        if not math.isfinite(value) or value < 0:
            raise ValueError('Invalid project rule ' + rule)
        result[key] = max(float(result.get(key, 0)), value)
    result['via_diameter'] = max(result['via_diameter'],
                                 result['via_drill'] + 2 * result['via_annular_width'])
    return result


def check_annulus(drill, diameter, rules):
    """An explicitly enlarged drill must retain the project's annular width."""
    if diameter < drill + 2 * rules['via_annular_width'] - 1e-9:
        raise ValueError('Via annular width is below the project rule')

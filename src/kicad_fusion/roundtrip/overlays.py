"""Narrow KiCad-only overlays, retained in the portable return and its lineage.

Source and adaptation record: vendor/PROVENANCE.md.
None of these waive common-source or browser release checks.
"""
import copy
from .readback import child, children, atom, value, canonical, project_changes

PROJECTION_KINDS = frozenset(('projection_translation', 'projection_identity',
    'projection_zone_fill', 'projection_fab_fields', 'projection_drc_exclusions'))


def normalized_fields(node):
    fields = copy.deepcopy(children(node, 'property'))
    for field in fields:
        name = atom(field[1])
        if name == 'Value':
            field[2] = '"<value>"'
        if name in ('Reference', 'Value') and value(field, 'layer') in ('F.Fab', 'B.Fab'):
            field[:] = [v for v in field if not (isinstance(v, list) and v[0] in ('at', 'hide'))]
    return canonical(['fields', *fields])


def project_overlay(before, after):
    changes = project_changes(before, after)
    if not changes or any(v['path'] != '/board/design_settings/drc_exclusions' for v in changes):
        raise ValueError('Project design/rule changes need native reconciliation')
    for delta in changes:
        for side in ('before', 'after'):
            rows = delta[side]
            if not isinstance(rows, list) or any(not isinstance(r, list) or len(r) != 2 or
                    not all(isinstance(v, str) for v in r) or '|' not in r[0] for r in rows):
                raise ValueError('Unsupported KiCad DRC exclusion record')
    return changes


def board_overlay(finding):
    details = finding['details']; a = details.get('before_node'); z = details.get('after_node')
    fields = set(details.get('fields', {}))
    if a and z and finding['kind'] == 'board_zone' and fields == {'filled_polygon'}:
        return 'projection_zone_fill'
    if a and z and finding['kind'] == 'board_footprint' and fields == {'property'}:
        if normalized_fields(a) == normalized_fields(z):
            # A real Value edit remains physical, even when a Fab field also moved.
            if [(atom(f[1]), atom(f[2])) for f in children(a, 'property')] == [(atom(f[1]), atom(f[2])) for f in children(z, 'property')]:
                return 'projection_fab_fields'
    return None

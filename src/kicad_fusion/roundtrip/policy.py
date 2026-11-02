"""Explicit native layer and via constraints for a bounded reverse mapping.

These inputs describe the design's existing rules. They never modify them.
Numerical conversion tolerances belong to the measured converter, not to a
fabrication clearance. Source algorithm: vendor/PROVENANCE.md.
"""
import math


def native_canonical(node):
    return [node.tag, sorted(node.attrib.items()), (node.text or '').strip(),
            [native_canonical(c) for c in node]]


def validate_policy(policy):
    required = {'layers', 'through_via_extent', 'min_via_drill_mm', 'min_annular_ring_mm'}
    if set(policy) != required:
        raise ValueError('Return policy requires exactly: ' + ', '.join(sorted(required)))
    layers = policy['layers']
    if not isinstance(layers, dict) or not {'F.Cu', 'B.Cu'} <= layers.keys():
        raise ValueError('Layer map must include both copper faces')
    if len(set(layers.values())) != len(layers) or any(
            not isinstance(v, str) or not v.isdigit() for v in layers.values()):
        raise ValueError('Source layer IDs must be unique decimal strings')
    for key in ('min_via_drill_mm', 'min_annular_ring_mm'):
        value = policy[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError('Positive finite rule required: ' + key)
    extent = policy['through_via_extent']
    if not isinstance(extent, str) or len(extent.split('-')) != 2 or not all(v.isdigit() for v in extent.split('-')):
        raise ValueError('Explicit native through-via extent required')
    return dict(policy, layers=dict(layers))

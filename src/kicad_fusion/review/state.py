"""Release workflow state shared by the review page and command line.

Ported from the predecessor repository's workflow model (``vendor/PROVENANCE.md``).
Generalized: gate ids and titles are *policy data* (passed in by the caller from
the project's ``review-policy.json``), and the project-prose automation/scope
fields come from the context -- the code keeps only the fold rules and the
honesty invariants: a preparation workflow never declares a release, and a
blocked or pending check can never fold up into ``passed``.
"""
from collections import Counter


def _fold(gate, title, rows):
    counts = dict(Counter(c['status'] for c in rows))
    if not rows:
        state = 'pending'
    elif any(c['status'] == 'blocked' for c in rows):
        state = 'blocked'
    elif all(c['status'] == 'passed' for c in rows):
        state = 'passed'
    elif any(c['status'] == 'pending' for c in rows):
        state = 'pending'
    else:
        state = 'partial'
    return dict(id=gate, title=title, status=state, checks=len(rows), counts=counts,
                open_checks=[c['id'] for c in rows if c['status'] != 'passed'])


def describe(context, checks, gates=None):
    if context.get('release_id') is not None or context.get('manufacturing_approved'):
        raise ValueError('This workflow requires a preparation context, not an issued release')
    if gates is None:
        gates = [{'id': g, 'title': g} for g in dict.fromkeys(c.get('gate') for c in checks)]
    gate_rows = []
    for g in gates:
        rows = [c for c in checks if c.get('gate') == g['id']]
        gate_rows.append(_fold(g['id'], g.get('title', g['id']), rows))
    inputs = context.get('inputs', {})
    return dict(
        schema_version=1, kind='release_review_workflow', phase='Design review',
        source_id=context.get('source_snapshot', context.get('id', context.get('review_id'))),
        purpose='preparation_only',
        review_fingerprint=context.get('fingerprint'),
        source_hashes={role: inputs.get(role, {}).get('sha256') for role in ('board', 'schematic')},
        gates=gate_rows,
        next_gate=next((g['id'] for g in gate_rows if g['status'] != 'passed'), None),
        release_id=None, release_built=False, manufacturing_approved=False,
        automation=context.get('automation', {}),
        remaining_integration=list(context.get('remaining_integration', [])),
        scope='This page is the release-preparation review. Checkbox completion does not '
              'close gates, issue a release or approve manufacturing.')

"""Preflight record: which review build checks ran, and which honestly did not.

The ``review-build-checks.json`` record answers one question: was this
preparation verified, or only produced?  Each stage records an ``execution``
state -- ``executed`` (ran now), ``reused_hash_matched`` (bound to identical
input/tool fingerprints), ``not_supplied``, ``manual_pending``, or
``not_executed``.  ``automatic_passed`` is set only by the stage runner, and
``require_completed`` refuses a record that claims completion it cannot hash
back to its page -- an unrun or unverifiable stage is never a passed stage.
"""
import hashlib
import json
from pathlib import Path

EXECUTIONS = ('executed', 'reused_hash_matched', 'not_supplied', 'manual_pending', 'not_executed')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def initial(context, policy, fingerprint):
    stages = [dict(id='downloads', execution='executed',
                   description='Immutable input copies bound and manifest-hashed')]
    for check in policy.get('checks', []):
        mode = check.get('mode', 'manual')
        stages.append(dict(id=check['id'],
                           execution='manual_pending' if mode == 'manual' else 'executed',
                           description='Manual policy stage' if mode == 'manual'
                           else 'Executed by the preparation build'))
    stages += [dict(id='browser_review', execution='not_executed',
                    description='Isolated browser rendering of the page; run with the browser harness'),
               dict(id='browser_downloads', execution='not_executed',
                    description='Isolated browser download byte check')]
    return dict(schema_version=1, kind='review_build_checks',
                review_fingerprint=fingerprint,
                automatic_passed=False, manufacturing_approved=False,
                reuse_policy='Identical input/tool fingerprints reuse the frozen artifact. '
                             'A stage that did not run is recorded, never faked.',
                checks=stages)


def require_completed(folder):
    p = Path(folder) / 'review-build-checks.json'
    if not p.is_file():
        raise ValueError('Mandatory review build checks are missing')
    r = json.loads(p.read_bytes())
    if r.get('automatic_passed') is not True:
        raise ValueError('Mandatory review build checks did not pass')
    for stage in r.get('checks', []):
        if stage['execution'] not in ('executed', 'reused_hash_matched'):
            raise ValueError('Required stage incomplete: ' + stage['id'])
    page = Path(folder) / 'review.html'
    if r.get('page_sha256') != sha(page):
        raise ValueError('Review changed after build checks')
    return r

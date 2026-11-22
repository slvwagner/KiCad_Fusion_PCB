"""Refuse to publish a review built by older tools than the one already published.

Why it exists: measured 2026-11-22, a background job working on its own branch, cut
before the page chat existed, ran ``review refresh`` on the owner's project and
published its build over the live review; the page lost its chat ("not connected in
this version") while the owner was using it. Every checkout and worktree of the
repository can publish to the same project, so the publication records which tool
commit built it, and a later publication must come from a commit that contains that
one.

``releases/published-by.json`` (project data) holds the commit, whether the checkout
had uncommitted changes, and the branch. ``check`` compares with ``git merge-base
--is-ancestor``; worktrees share the object store, so the comparison works across
them. Where git cannot answer (no repository, unknown commit) the check reports that
plainly and does not refuse: it guards against an older branch, it is not a release
gate. ``--allow-older-tools`` on ``review refresh`` is the owner's override.
"""
import json
import subprocess
import time
from pathlib import Path

RECORD = Path('releases') / 'published-by.json'
REPO = Path(__file__).resolve().parents[3]


def _git(repo, *args):
    try:
        out = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None, None
    return out.returncode, out.stdout.strip()


def current(repo=REPO):
    """The commit, branch and dirty state of the checkout running this code, or None."""
    code, commit = _git(repo, 'rev-parse', 'HEAD')
    if code != 0 or not commit:
        return None
    _, branch = _git(repo, 'rev-parse', '--abbrev-ref', 'HEAD')
    _, status = _git(repo, 'status', '--porcelain', '--untracked-files=no')
    return {'commit': commit, 'branch': branch or '', 'dirty': bool(status)}


def check(root, repo=REPO):
    """``(allowed, message)`` for publishing into ``root`` from the checkout ``repo``."""
    record_path = Path(root) / RECORD
    if not record_path.exists():
        return True, 'first publication recorded by tool commit'
    try:
        previous = json.loads(record_path.read_text(encoding='utf-8'))['commit']
    except (OSError, ValueError, KeyError, TypeError):
        return True, 'the previous publication record is unreadable; not compared'
    now = current(repo)
    if now is None:
        return True, 'this checkout is not a git repository; tool commit not compared'
    code, _ = _git(repo, 'merge-base', '--is-ancestor', previous, now['commit'])
    if code == 0:
        return True, 'this checkout contains the tools of the current publication'
    if code == 1:
        return False, ('the published review was built by tool commit %s, which this checkout (%s on %s) '
                       'does not contain; publish from a checkout that includes it, or pass '
                       '--allow-older-tools if replacing it with older tools is intended'
                       % (previous[:12], now['commit'][:12], now['branch'] or 'detached HEAD'))
    return True, 'the previous tool commit %s is unknown here; not compared' % previous[:12]


def record(root, repo=REPO):
    """Write the publication record after a successful publish; returns it (or None)."""
    now = current(repo)
    if now is None:
        return None
    now['published_at'] = time.strftime('%Y-%m-%dT%H:%M:%S')
    path = Path(root) / RECORD
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(now, indent=1) + '\n', encoding='utf-8')
    return now

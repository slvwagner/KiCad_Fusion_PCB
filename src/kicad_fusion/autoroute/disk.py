"""Disk use of routing runs: drop rejected candidates' boards, stop before a full disk.

Measured: one six-layer link pass made 6448 candidate folders of about 25 MB
each (a full copy of the project per candidate) and filled a 2 TB drive; the
run then failed on a write, mid-candidate.  Only the accepted candidates'
boards are ever read again -- a rejected candidate is evidence through its
report rows and sha256, not through its board.

:func:`prune_trial` keeps a candidate folder's top-level ``.json`` files and
removes everything else.  :func:`require_space` raises before a step starts
when free space is below a floor, so a run stops cleanly (exit 2, a tooling
failure) instead of failing on a half-written file.
"""

import shutil
from pathlib import Path

from . import AutorouteError

# Free space a step needs before it starts.  A six-layer link batch writes
# about 25 MB per candidate and the stitch inside one candidate adds sites of
# the same size; 5 GB covers many batches with room for the engine's own files.
MIN_FREE_GB = 5.0


class DiskSpaceError(AutorouteError):
    """Free space below the floor: the run stops before writing more."""


def free_gb(path):
    """Free space, in GB, on the drive holding ``path`` (or its nearest existing parent)."""
    p = Path(path).resolve()
    while not p.exists() and p.parent != p:
        p = p.parent
    return shutil.disk_usage(p).free / 1e9


def require_space(path, min_gb=MIN_FREE_GB):
    """Raise :class:`DiskSpaceError` when ``path``'s drive has less than ``min_gb`` free."""
    free = free_gb(path)
    if free < float(min_gb):
        raise DiskSpaceError('only %.2f GB free on the drive of %s (floor %.1f GB); '
                             'stopped before writing more' % (free, path, float(min_gb)))
    return free


def prune_trial(folder):
    """Remove everything in ``folder`` except its top-level ``.json`` files; bytes freed."""
    folder = Path(folder)
    if not folder.is_dir():
        return 0
    freed = 0
    for item in folder.iterdir():
        if item.is_file() and item.suffix == '.json':
            continue
        if item.is_dir():
            freed += sum(f.stat().st_size for f in item.rglob('*') if f.is_file())
            shutil.rmtree(item, ignore_errors=True)
        else:
            freed += item.stat().st_size
            item.unlink()
    return freed


def keep_rejected(profile):
    """``search.keep_rejected_boards``: keep every candidate's board (off by default)."""
    return bool(((profile or {}).get('search') or {}).get('keep_rejected_boards'))


def min_free(profile):
    """``search.min_free_gb``, else :data:`MIN_FREE_GB`."""
    value = ((profile or {}).get('search') or {}).get('min_free_gb')
    return MIN_FREE_GB if value is None else float(value)

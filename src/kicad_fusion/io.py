"""Atomic replacement of generated files.

Adopted from the source project's ``hardware/tools/cad_io.py`` (see
``vendor/PROVENANCE.md``).  It is 38 lines, has no coupling to any board, and is
the best code in that repository relative to its size -- so it is taken as-is
rather than rewritten behind an adapter.

The behaviour that matters: writing is a temp file plus ``replace``, so a reader
never sees a half-written board; a target whose bytes already match is left
alone; and the loop asserts the target is unchanged from when we read it, so a
concurrent edit raises instead of being silently overwritten.  The Windows
retry exists because freshly generated files can be briefly locked by the
antivirus scanner, which a plain ``replace`` reports as ``EACCES``.
"""

import errno
import json
import os
import tempfile
import time
from pathlib import Path

__all__ = ['write_bytes', 'write_json']

_RETRYABLE = (errno.EACCES, errno.EINVAL, errno.EBUSY)
_ATTEMPTS = 5


def write_bytes(path, data):
    """Write ``data`` to ``path`` atomically, or leave it untouched if unchanged."""
    path = Path(path)
    previous = path.read_bytes() if path.exists() else None
    if previous == data:
        return
    descriptor, name = tempfile.mkstemp(prefix='.' + path.name + '.', suffix='.tmp', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data)
        for attempt in range(_ATTEMPTS):
            if (path.read_bytes() if path.exists() else None) != previous:
                raise RuntimeError(f'Concurrent edit: {path}')
            try:
                temporary.replace(path)
                break
            except OSError as error:
                if attempt == _ATTEMPTS - 1 or error.errno not in _RETRYABLE:
                    raise
                time.sleep(0.05 * (2 ** attempt))
    finally:
        temporary.unlink(missing_ok=True)


def write_json(path, payload):
    """Serialize ``payload`` as sorted, indented JSON and write it atomically.

    Sorted keys keep a manifest byte-stable across runs, which is what lets a
    report be compared by hash rather than by eye.
    """
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + '\n'
    write_bytes(path, text.encode('utf-8'))

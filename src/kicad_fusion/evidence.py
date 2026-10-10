"""Hash-binding, so a report can never be read against the wrong file.

Every claim this package makes is attached to the exact bytes it was made about.
A report names the sha256 of every input it depended on; anything consuming the
report re-checks those hashes first and refuses if any has moved.  The source
project's field manual states the rule twice -- *"Compare hashes, never
timestamps"* and *"Copying an unchanged, hash-matched file is not new
verification"* -- and this module is that rule as code.

Two details carried over because they were learned the hard way:

* The hash is checked **before and after** a check, not just before.  A cad file
  being rewritten while a checker reads it still parses and looks valid; only a
  second reading catches the torn input.
* A path outside the evidence root is refused rather than silently recorded.
  A binding is only meaningful if it names a file the report's author controlled.
"""

import hashlib
import json
from pathlib import Path

__all__ = ['digest', 'digest_bytes', 'bind', 'verify', 'check_unchanged', 'load',
           'EvidenceError']

_CHUNK = 1 << 20


class EvidenceError(RuntimeError):
    """Raised when a bound input has changed, or a binding is malformed."""


def digest_bytes(data):
    """The sha256 of ``data``, as lowercase hex."""
    return hashlib.sha256(data).hexdigest()


def digest(path):
    """The sha256 of a file's contents, read in chunks.

    Streamed rather than ``read_bytes()`` because a board file can be megabytes
    and we hash the same file more than once per run.
    """
    hasher = hashlib.sha256()
    with open(path, 'rb') as stream:
        while True:
            block = stream.read(_CHUNK)
            if not block:
                break
            hasher.update(block)
    return hasher.hexdigest()


def bind(root, paths):
    """Map each path to its sha256, keyed by its path relative to ``root``.

    Keys are relative and slash-separated so a manifest is portable and does not
    leak the machine's directory layout into a committed report.
    """
    root = Path(root).resolve()
    bindings = {}
    for path in paths:
        resolved = Path(path).resolve()
        try:
            key = resolved.relative_to(root).as_posix()
        except ValueError:
            raise EvidenceError(f'{resolved} is outside the evidence root {root}') from None
        bindings[key] = digest(resolved)
    return bindings


def verify(root, bindings):
    """Re-check every binding, raising :class:`EvidenceError` on the first change.

    Returns the names that were verified, so a caller can record that the check
    actually ran over something -- an empty verification is not a verification.
    """
    root = Path(root).resolve()
    checked = []
    for key in sorted(bindings):
        path = root / key
        if not path.exists():
            raise EvidenceError(f'bound input is missing: {key}')
        found = digest(path)
        expected = bindings[key]
        if found != expected:
            raise EvidenceError(
                f'bound input changed: {key}\n  recorded {expected}\n  found    {found}')
        checked.append(key)
    return checked


def check_unchanged(root, bindings, before):
    """Re-verify after a check has run, and report which bindings moved.

    ``before`` maps key to sha256 as captured at the start.  This is the
    torn-read guard: a file rewritten mid-check parses fine and lies.
    """
    root = Path(root).resolve()
    moved = []
    for key in sorted(set(bindings) & set(before)):
        path = root / key
        if not path.exists() or digest(path) != before[key]:
            moved.append(key)
    if moved:
        raise EvidenceError(f'inputs changed while the check was running: {", ".join(moved)}')
    return sorted(set(bindings) & set(before))


def load(manifest_path):
    """Read a manifest's ``bindings`` block, for a caller that has one on disk."""
    payload = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    if 'bindings' not in payload:
        raise EvidenceError(f'{manifest_path} has no "bindings" block')
    return payload['bindings']

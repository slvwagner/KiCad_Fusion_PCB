"""The external tools this checkout owns, and their hash check.

``toolchain.json`` (repository root) names each tool's official upstream
release URL and full sha256.  ``fetch`` downloads them into the gitignored
``.tools/toolchain/``; ``resolve`` returns their paths only after re-hashing
them -- a missing or changed file is a tooling failure (exit 2), never a run
on whatever happens to be on disk.  Nothing is taken from another project's
checkout: a tool this repository needs is a tool it fetches and pins itself.

An asset whose record says ``"tree": "wheel-record"`` is an unpacked Python
wheel: its ``install`` is the wheel's own ``RECORD`` (pinned by
``install_sha256``), and ``resolve_tree`` re-hashes every file that RECORD
names and refuses a file it does not name -- so one pinned hash covers the
whole tree, not just one entry file.

Usage: ``python -m kicad_fusion.toolchain fetch|verify [name ...]``
(no name: every unscoped tool).
"""

import base64
import csv
import hashlib
import json
import os
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class ToolchainError(RuntimeError):
    pass


def _record():
    default = REPO / 'toolchain.json'
    if not default.is_file(): default = Path(__file__).parent / 'resources' / 'toolchain.json'
    path = Path(os.environ.get('KFR_TOOLCHAIN_RECORD') or default)
    return json.loads(path.read_text(encoding='utf-8'))['assets']


def _home():
    default = REPO / '.tools' / 'toolchain' if (REPO / 'pyproject.toml').is_file() else Path.home() / '.kfr' / 'toolchain'
    return Path(os.environ.get('KFR_TOOLCHAIN_HOME') or default)


def sha(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def resolve(name):
    """Path of one recorded tool, re-hashed now; raises if absent or changed."""
    asset = _record()[name]
    path = _home() / asset['install']
    if not path.is_file():
        raise ToolchainError('%s is not installed at %s; run '
                             '"python -m kicad_fusion.toolchain fetch"' % (name, path))
    want = asset.get('install_sha256') or asset['sha256']
    got = sha(path)
    if got != want:
        raise ToolchainError('%s changed on disk: sha256 %s, recorded %s' % (name, got, want))
    return path


def resolve_tree(name):
    """Root folder of one recorded wheel tree, every file re-hashed now.

    The trust chain is ``toolchain.json`` -> the wheel's ``RECORD`` (through
    :func:`resolve`) -> each file RECORD names.  A file that is missing,
    changed, or present without being named raises; the bytecode caches the
    interpreter writes beside the sources are the one tolerated addition.
    """
    asset = _record()[name]
    if asset.get('tree') != 'wheel-record':
        raise ToolchainError('%s is not recorded as a wheel tree' % name)
    record = resolve(name)
    root = (_home() / asset['unpack']).resolve()
    named = set()
    with open(record, newline='', encoding='utf-8') as handle:
        for row in csv.reader(handle):
            if not row:
                continue
            relative, digest = row[0], row[1] if len(row) > 1 else ''
            path = (root / relative).resolve()
            if not path.is_relative_to(root):
                raise ToolchainError('%s names a file outside its folder: %s' % (name, relative))
            named.add(path)
            if not digest:
                continue        # RECORD's line for itself; resolve() pinned it
            kind, _, want = digest.partition('=')
            if kind != 'sha256':
                raise ToolchainError('%s records %s with an unsupported digest' % (name, relative))
            if not path.is_file():
                raise ToolchainError('%s is incomplete: %s is missing; move %s away and run '
                                     '"python -m kicad_fusion.toolchain fetch %s"'
                                     % (name, relative, root, name))
            got = base64.urlsafe_b64encode(bytes.fromhex(sha(path))).rstrip(b'=').decode()
            if got != want:
                raise ToolchainError('%s changed on disk: %s no longer matches its RECORD'
                                     % (name, relative))
    for path in root.rglob('*'):
        if path.is_dir() or '__pycache__' in path.parts:
            continue
        if path not in named:
            raise ToolchainError('%s changed on disk: %s is not named by its RECORD'
                                 % (name, path.relative_to(root).as_posix()))
    return root


def _checked(name):
    asset = _record()[name]
    return resolve_tree(name) if asset.get('tree') == 'wheel-record' else resolve(name)


def _selected(names):
    record = _record()
    unknown = [name for name in names or () if name not in record]
    if unknown:
        raise ToolchainError('not in toolchain.json: ' + ', '.join(unknown))
    # a scoped asset belongs to the module that builds or fetches it:
    # 'wsl' (autoroute.pns), 'windows-native*' (autoroute.pns_windows)
    scoped = [name for name in names or () if record[name].get('scope')]
    if scoped:
        raise ToolchainError('built or fetched by its own module, not here: ' + ', '.join(scoped))
    return {name: asset for name, asset in record.items()
            if not asset.get('scope') and (not names or name in names)}


def fetch(names=None):
    """Download the missing tools from their recorded URLs; verify, then install.

    ``names`` limits the run to those assets; without it every unscoped tool
    is fetched.
    """
    home = _home()
    home.mkdir(parents=True, exist_ok=True)
    done = {}
    for name, asset in _selected(names).items():
        target = home / asset['install']
        if target.is_file():
            done[name] = str(_checked(name))
            continue
        # the download lands beside its destination: a rename across drives fails
        with tempfile.TemporaryDirectory(dir=home) as tmp:
            download = Path(tmp) / Path(asset['url']).name
            urllib.request.urlretrieve(asset['url'], download)
            if sha(download) != asset['sha256']:
                raise ToolchainError('%s download does not match its recorded sha256' % name)
            if 'unpack' in asset:
                out = home / asset['unpack']
                out.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(download) as archive:
                    root = out.resolve()
                    for member in archive.namelist():
                        if not (root / member).resolve().is_relative_to(root):
                            raise ToolchainError('archive member escapes its folder: ' + member)
                    archive.extractall(out)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                download.replace(target)
        done[name] = str(_checked(name))
    return done


def verify(names=None):
    """Re-hash the installed tools against the record; raises on the first difference."""
    return {name: str(_checked(name)) for name in _selected(names)}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] not in ('fetch', 'verify') or any(a.startswith('-') for a in argv):
        print(' '.join(line.strip() for line in __doc__.strip().splitlines()[-2:]), file=sys.stderr)
        return 2
    try:
        result = (fetch if argv[0] == 'fetch' else verify)(argv[1:] or None)
    except (ToolchainError, OSError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

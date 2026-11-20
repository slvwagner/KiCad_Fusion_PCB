"""The external routing tools this checkout owns, and their hash check.

``toolchain.json`` (repository root) names each tool's official upstream
release URL and full sha256.  ``fetch`` downloads them into the gitignored
``.tools/toolchain/``; ``resolve`` returns their paths only after re-hashing
them -- a missing or changed file is a tooling failure (exit 2), never a run
on whatever happens to be on disk.  Nothing is taken from another project's
checkout: a tool this repository needs is a tool it fetches and pins itself.

Usage: ``python -m kicad_fusion.toolchain fetch|verify``.
"""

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
    path = Path(os.environ.get('KFR_TOOLCHAIN_RECORD') or REPO / 'toolchain.json')
    return json.loads(path.read_text(encoding='utf-8'))['assets']


def _home():
    return Path(os.environ.get('KFR_TOOLCHAIN_HOME') or REPO / '.tools' / 'toolchain')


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


def fetch():
    """Download every missing tool from its recorded URL; verify, then install."""
    home = _home()
    done = {}
    for name, asset in _record().items():
        if asset.get('scope'):
            # a scoped asset belongs to the module that builds or fetches it:
            # 'wsl' (autoroute.pns), 'windows-native*' (autoroute.pns_windows)
            continue
        target = home / asset['install']
        if target.is_file():
            done[name] = str(resolve(name))
            continue
        with tempfile.TemporaryDirectory(dir=home.parent if home.parent.exists() else None) as tmp:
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
        done[name] = str(resolve(name))
    return done


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv not in (['fetch'], ['verify']):
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    try:
        result = fetch() if argv == ['fetch'] else {n: str(resolve(n)) for n, a in _record().items() if not a.get('scope')}
    except (ToolchainError, OSError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

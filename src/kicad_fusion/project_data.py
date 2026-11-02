"""Enforce data-only external projects; archive historical tooling before retirement.

Generated HTML review documents are artifacts. Standalone scripts, executables
and Python bytecode are tooling and belong outside the project. No exclusions
can turn a positive inventory into a passing audit.
"""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

from .review.kicad_review import safe_member

CODE_SUFFIXES = {'.py', '.pyc', '.pyo', '.ps1', '.psm1', '.sh', '.bash', '.bat',
                 '.cmd', '.js', '.mjs', '.cjs', '.exe', '.dll'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inventory(root):
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError('Project root is not a directory')
    records = {}
    for path in sorted(root.rglob('*')):
        path.resolve().relative_to(root)
        if path.is_symlink():
            raise ValueError('Project contains a link: ' + str(path.relative_to(root)))
        if path.is_file() and path.suffix.lower() in CODE_SUFFIXES:
            raw = path.read_bytes()
            records[path.relative_to(root).as_posix()] = dict(sha256=sha(raw), bytes=len(raw))
    return records


def archive(root, output):
    root, output = Path(root).resolve(), Path(output).resolve()
    if output.is_relative_to(root) or output.exists():
        raise ValueError('Archive must be a new file outside the data project')
    files = inventory(root)
    if not files:
        raise ValueError('No project-local tooling to archive')
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as stream, zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, rec in files.items():
            data = (root / name).read_bytes()
            if sha(data) != rec['sha256']:
                raise ValueError('Script changed while archiving: ' + name)
            info = zipfile.ZipInfo('files/' + name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
        z.writestr(zipfile.ZipInfo('manifest.json', (1980, 1, 1, 0, 0, 0)),
                   json.dumps(dict(schema_version=1, files=files), sort_keys=True, indent=2))
    if inventory(root) != files:
        raise ValueError('Project tooling changed during archival; nothing retired')
    pin = sha(output.read_bytes())
    verify_archive(output, pin)
    return dict(archive=str(output), sha256=pin, files=files)


def verify_archive(path, pin):
    path = Path(path)
    if sha(path.read_bytes()) != pin:
        raise ValueError('Archive hash changed')
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if len(names) != len(set(names)):
            raise ValueError('Duplicate archive member')
        doc = json.loads(z.read('manifest.json'))
        files = doc['files']
        if doc.get('schema_version') != 1 or not files or set(names) != {'manifest.json'} | {'files/' + n for n in files}:
            raise ValueError('Archive manifest mismatch')
        for name, rec in files.items():
            safe_member(name)
            if Path(name).suffix.lower() not in CODE_SUFFIXES:
                raise ValueError('Archive contains a non-tooling retirement target')
            data = z.read('files/' + name)
            if sha(data) != rec['sha256'] or len(data) != rec['bytes']:
                raise ValueError('Archived script differs: ' + name)
    return files


def retire(root, archived, pin):
    root, archived = Path(root).resolve(), Path(archived).resolve()
    if archived.is_relative_to(root):
        raise ValueError('Recovery archive must stay outside the project')
    files = verify_archive(archived, pin)
    if inventory(root) != files:
        raise ValueError('Live tooling differs from archive; nothing retired')
    for name, rec in files.items():
        path = (root / name).resolve()
        path.relative_to(root)
        if sha(path.read_bytes()) != rec['sha256']:
            raise ValueError('Script changed during retirement: ' + name)
        path.unlink()  # Individual verified files only; never a recursive directory removal.
    remaining = inventory(root)
    return dict(retired=len(files), archive_sha256=pin, remaining=remaining)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='action', required=True)
    for action in ('audit', 'archive', 'retire'):
        cmd = sub.add_parser(action)
        cmd.add_argument('--root', type=Path, required=True)
        if action == 'archive': cmd.add_argument('--out', type=Path, required=True)
        if action == 'retire':
            cmd.add_argument('--archive', type=Path, required=True)
            cmd.add_argument('--sha256', required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == 'audit':
            records = inventory(args.root)
            result = dict(data_only=not records, tooling=records)
            code = 5 if records else 0
        elif args.action == 'archive':
            result = archive(args.root, args.out)
            code = 0
        else:
            result = retire(args.root, args.archive, args.sha256)
            code = 5 if result['remaining'] else 0
        print(json.dumps(result, indent=2))
        return code
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())

"""Build the review's portable KiCad package archive (row 1.6, builder half).

The launch button verifies the package in hand (``review/kicad_review.py``);
this module BUILDS one: a portable copy of the linked project (project
suffixes + library tables, fresh copies only — the sources are immutable and
the output directory must not exist yet), the family model set carried
alongside, one manifest inside the archive, and one linking document beside
the review that binds archive by hash and source design by sha256.

The live-update identity audit runs at BUILD time, in pure python over the
s-expression files (the verified law: KiCad 10's live updater keys a
footprint by ``/sheet-uuid/symbol-uuid``; a footprint with no usable board
path was the measured duplication disaster — the audit reports it before
anything ships). An audited False still builds the package: the panel
states the limit and the page never promises F8.
"""
from pathlib import Path
import argparse
import hashlib
import json
import zipfile

PROJECT_SUFFIXES = {'.kicad_pro', '.kicad_pcb', '.kicad_sch', '.kicad_sym',
                    '.kicad_mod', '.kicad_dru', '.kicad_wks'}
PROJECT_TABLES = ('fp-lib-table', 'sym-lib-table')


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _symbol_uuids(sch_path):
    """Root-level (not lib_symbols) symbol uuids of one schematic file."""
    from ..ir.sexpr import parse, children
    tree = parse(Path(sch_path).read_text(encoding='utf-8'))
    uuids = set()
    for node in children(tree, 'symbol'):
        for child in node:
            if isinstance(child, list) and child[0] == 'uuid':
                uuids.add(str(child[1]).strip('"'))
    return uuids


def identity_audit(board_path, project_dir):
    """Whether the board's footprint paths can resolve against the project.

    Schematic symbol uuids are collected from EVERY ``.kicad_sch`` under the
    project (a converted project's root carries sheets; the symbols live in
    the sheet files — measured). Board footprints carry a
    ``(path "/sheet/.../symbol")`` token; the live updater matches on it.
    Missing tokens (the measured conversion defect) or symbols absent from
    the project report False with the counts — an audit is a measurement,
    never a pass-by-default."""
    from ..ir.sexpr import parse, children

    board = parse(Path(board_path).read_text(encoding='utf-8'))
    fps = children(board, 'footprint')
    paths = []
    for fp in fps:
        tok = next((n for n in fp
                    if isinstance(n, list) and n[0] == 'path'), None)
        if tok is not None:
            paths.append(str(tok[1]).strip('"'))
    symbols = set()
    for sch in sorted(Path(project_dir).rglob('*.kicad_sch')):
        symbols |= _symbol_uuids(sch)
    unresolved = [p.rsplit('/', 1)[-1] for p in paths if p.rsplit('/', 1)[-1] not in symbols]
    return {
        'footprints': len(fps),
        'path_tokens': len(paths),
        'symbols': len(symbols),
        'unresolved': unresolved,
        'live_update_paths': bool(paths) and not unresolved
        and len(paths) == len(fps),
    }


def build(root, project_dir, *, out_zip, doc_path, models_dir=None, source_id='',
          derived_from_schematic_sha=None):
    """(doc, archive record): copy -> manifest -> zip -> linking document.

    The outputs must be new; nothing under the source project is touched."""
    root = Path(root).resolve()
    project_dir = Path(project_dir).resolve()
    out_zip = root / out_zip
    doc_path = root / doc_path
    if out_zip.exists() or doc_path.exists():
        raise ValueError('The package build outputs must be new: %s / %s'
                         % (out_zip.name, doc_path.name))
    copies = {}
    for path in sorted(project_dir.rglob('*')):
        if path.is_file() and (path.suffix.lower() in PROJECT_SUFFIXES
                               or path.name in PROJECT_TABLES):
            copies[path.relative_to(project_dir).as_posix()] = path
    if not any(name.endswith('.kicad_pcb') for name in copies) \
            or not any(name.endswith('.kicad_sch') for name in copies):
        raise ValueError('The project lacks a board or a schematic')
    if models_dir is not None:
        models_dir = Path(models_dir).resolve()
        for path in sorted(models_dir.rglob('*.step')):
            copies['models/' + path.name] = path
    # the prefix name comes from the project file that must exist
    pro_candidates = [rel for rel in copies if rel.endswith('.kicad_pro')]
    prefix = (pro_candidates[0] if pro_candidates else 'project').rsplit('.', 1)[0] + '/'
    blob = {'schema_version': 1, 'files': {}}
    # every member rides one prefix dir; the manifest law looks for
    # '<prefix>/project-manifest.json' exactly
    with zipfile.ZipFile(out_zip, 'w', zipfile.ZIP_DEFLATED) as z:
        for rel, path in copies.items():
            data = path.read_bytes()
            z.writestr(prefix + rel, data)
            blob['files'][rel] = sha_bytes(data)
    # resolve the entrypoints from the copies
    pcbs = [name for name in blob['files'] if name.endswith('.kicad_pcb')]
    sch_files = [name for name in blob['files'] if name.endswith('.kicad_sch')]
    pro = next((name for name in blob['files'] if name.endswith('.kicad_pro')), None)
    if len(pcbs) != 1:
        raise ValueError('The project must carry exactly one board; got %d: %s'
                         % (len(pcbs), ', '.join(pcbs)))
    # the root schematic: every project is a small sheet tree; the root is
    # the .kicad_sch no other file names as its sheet file
    referenced = set()
    for name in sch_files:
        from ..ir.sexpr import parse, children
        tree = parse((project_dir / name).read_text(encoding='utf-8'))
        for sheet in children(tree, 'sheet'):
            from ..ir.sexpr import child as _c
            props = [str(n[1:][0]) for n in sheet
                     if isinstance(n, list) and n[0] == 'property']
            for p in props:
                if p.strip('"').endswith('.kicad_sch'):
                    referenced.add(p.strip('"'))
            for atom in sheet:
                if isinstance(atom, str) and atom.endswith('.kicad_sch'):
                    referenced.add(atom)
    roots = [name for name in sch_files
             if Path(name).name not in referenced]
    if len(roots) != 1:
        raise ValueError('The project needs exactly one root schematic not '
                         'referenced as a sheet file; got %d of %d' % (len(roots), len(sch_files)))
    pcb, root_sch = pcbs[0], roots[0]
    board_sha = blob['files'][pcb]
    schematic_sha = blob['files'][root_sch]
    audit = identity_audit(project_dir / pcb, project_dir)
    blob.update({'project': pro, 'board': pcb, 'schematic': root_sch,
                 'board_sha256': board_sha, 'schematic_sha256': schematic_sha,
                 'derived_from_schematic_sha256': derived_from_schematic_sha,
                 'identity': audit})
    with zipfile.ZipFile(out_zip, 'a', zipfile.ZIP_STORED) as z:
        z.writestr(prefix + 'project-manifest.json',
                   json.dumps(blob, indent=1, sort_keys=True) + '\n')
    files_in_zip = {n for n in zipfile.ZipFile(out_zip).namelist()}
    if files_in_zip != {prefix + name for name in blob['files']} | {prefix + 'project-manifest.json'}:
        raise AssertionError('manifest file set drifted during build')
    archive_rec = {'path': out_zip.relative_to(root).as_posix(),
                   'sha256': sha_bytes(out_zip.read_bytes())}
    doc = {'schema_version': 1, 'archive': archive_rec,
           'source_id': source_id,
           'board_sha256': board_sha, 'schematic_sha256': schematic_sha,
           'derived_from_schematic_sha256': derived_from_schematic_sha,
           'identity': audit}
    doc_path.write_text(json.dumps(doc, indent=1, sort_keys=True) + '\n',
                        encoding='utf-8')
    return doc, audit


def main(argv=None):
    import os
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--project', required=True,
                    help='the project directory to package (copied, never touched)')
    ap.add_argument('--out-zip', required=True, help='the zip to write, root-relative')
    ap.add_argument('--doc', required=True, help='the linking document, root-relative')
    ap.add_argument('--models-dir', help='a family model directory to carry alongside')
    ap.add_argument('--source-id', default='')
    ap.add_argument('--root', default='.', help='everything root-relative mounts here')
    ap.add_argument('--source-schematic',
                    help='the pre-conversion schematic truth; its sha rides as '
                         'derived_from_schematic_sha256 so a review that binds it '
                         'can verify the package derives from its declared source')
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    derived = None
    if args.source_schematic:
        derived = sha_bytes((Path(args.root).resolve()
                             / args.source_schematic).resolve().read_bytes())
    try:
        doc, audit = build(root, Path(args.project), out_zip=args.out_zip,
                           doc_path=args.doc,
                           models_dir=args.models_dir,
                           derived_from_schematic_sha=derived,
                           source_id=args.source_id)
    except (OSError, ValueError, AssertionError) as error:
        print(json.dumps({'error': str(error)}))
        return 2
    print(json.dumps({'identity_audit': audit, 'archive': doc['archive']}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())


if __name__ == '__main__':
    raise SystemExit(main())
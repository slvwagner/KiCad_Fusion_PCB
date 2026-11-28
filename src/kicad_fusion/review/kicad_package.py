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
import re
import zipfile

PROJECT_SUFFIXES = {'.kicad_pro', '.kicad_pcb', '.kicad_sch', '.kicad_sym',
                    '.kicad_mod', '.kicad_dru', '.kicad_wks'}
PROJECT_TABLES = ('fp-lib-table', 'sym-lib-table')


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def identity_audit(board_path, project_dir):
    """Whether the board's footprint paths can resolve against the project.

    Schematic symbol uuids are collected from EVERY ``.kicad_sch`` under the
    project (a converted project's root carries sheets; the symbols live in
    the sheet files — measured). Board footprints carry a
    ``(path "/sheet/.../symbol")`` token; the live updater matches on it.
    Missing tokens (the measured conversion defect) or symbols absent from
    the project report False with the counts — an audit is a measurement,
    never a pass-by-default."""
    from .project_links import audit
    return audit(board_path, project_dir)


_MODEL = re.compile(r'\(model\s+"([^"]+)"')


def _model_paths(files):
    found = []
    for path in files:
        for text in _MODEL.findall(Path(path).read_text(encoding='utf-8', errors='replace')):
            if text not in found:
                found.append(text)
    return found


def _project_relative(project_dir, text):
    """The project-relative path a model reference names, or None when it lies outside the
    project: ``${KIPRJMOD}/x``, a plain relative ``x`` (KiCad resolves it from the project),
    or an absolute path inside the project. Another ``${VAR}`` (a KiCad library) is outside."""
    if text.startswith('${KIPRJMOD}/'):
        return text[len('${KIPRJMOD}/'):]
    if text.startswith('${'):
        return None
    path = Path(text)
    if not path.is_absolute():
        return path.as_posix()
    try:
        return path.resolve().relative_to(Path(project_dir).resolve()).as_posix()
    except ValueError:
        return None


def project_models(project_dir, files):
    """Project-relative paths of the 3D models ``files`` name inside the project (every path
    form KiCad accepts, not only ``${KIPRJMOD}``)."""
    found = []
    for text in _model_paths(files):
        rel = _project_relative(project_dir, text)
        if rel is not None and rel not in found:
            found.append(rel)
    return found


def external_models(project_dir, files):
    """Model references ``files`` make outside the project (library variables, absolute paths
    elsewhere): they cannot travel with it and are named, never silently dropped."""
    return [text for text in _model_paths(files) if _project_relative(project_dir, text) is None]


def build(root, project_dir, *, out_zip, doc_path, models_dir=None, source_id='',
          derived_from_schematic_sha=None, fusion_source=None, ground_truth=None):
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
                               or path.name in PROJECT_TABLES or path.name == 'pad-projection.json'):
            copies[path.relative_to(project_dir).as_posix()] = path
    if not any(name.endswith('.kicad_pcb') for name in copies) \
            or not any(name.endswith('.kicad_sch') for name in copies):
        raise ValueError('The project lacks a board or a schematic')
    if models_dir is not None:
        models_dir = Path(models_dir).resolve()
        for path in sorted(models_dir.rglob('*.step')):
            copies['models/' + path.name] = path
    # Every project-local 3D model the board or a project footprint names
    # travels with the project.  Measured 2026-11-05: packages carried the
    # board but not ``models/``, so KiCad's 3D view of the opened project
    # showed no components at all.
    missing_models = []
    for rel in project_models(project_dir, [p for n, p in copies.items()
                                            if n.endswith(('.kicad_pcb', '.kicad_mod'))]):
        path = (project_dir / rel).resolve()
        if path.is_file() and project_dir in path.parents:
            copies.setdefault(path.relative_to(project_dir).as_posix(), path)
        else:
            missing_models.append(rel)
    # the prefix name comes from the project file that must exist
    pro_candidates = [rel for rel in copies if rel.endswith('.kicad_pro')]
    prefix = (pro_candidates[0] if pro_candidates else 'project').rsplit('.', 1)[0] + '/'
    blob = {'schema_version': 1, 'files': {}}
    if ground_truth is not None:
        if set(ground_truth)!={'id','sha256'} or any(not re.fullmatch('[0-9a-f]{64}',v) for v in ground_truth.values()):
            raise ValueError('Ground-truth provenance requires exact revision and manifest hashes')
        blob['ground_truth']=dict(ground_truth)
    fusion_pin = None
    if fusion_source is not None:
        from ..ir.fusion import FusionArchive
        fusion_source=Path(fusion_source)
        fusion_pin=sha_bytes(fusion_source.read_bytes())
        with FusionArchive(fusion_source) as native:
            blob.update(fusion_board_sha256=sha_bytes(native.board_bytes()),fusion_schematic_sha256=sha_bytes(native.schematic_bytes()))
    # every member rides one prefix dir; the manifest law looks for
    # '<prefix>/project-manifest.json' exactly
    with zipfile.ZipFile(out_zip, 'w', zipfile.ZIP_DEFLATED) as z:
        for rel, path in copies.items():
            data = path.read_bytes()
            z.writestr(prefix + rel, data)
            blob['files'][rel] = sha_bytes(data)
    if fusion_source is not None and sha_bytes(fusion_source.read_bytes())!=fusion_pin:
        raise ValueError('Native source changed while packaging')
    # resolve the entrypoints from the copies
    pcbs = [name for name in blob['files'] if name.endswith('.kicad_pcb')]
    sch_files = [name for name in blob['files'] if name.endswith('.kicad_sch')]
    pro = next((name for name in blob['files'] if name.endswith('.kicad_pro')), None)
    if len(pcbs) != 1:
        raise ValueError('The project must carry exactly one board; got %d: %s'
                         % (len(pcbs), ', '.join(pcbs)))
    from .project_links import _root
    roots = [_root(project_dir).relative_to(project_dir.resolve()).as_posix()]
    pcb, root_sch = pcbs[0], roots[0]
    board_sha = blob['files'][pcb]
    schematic_sha = blob['files'][root_sch]
    audit = identity_audit(project_dir / pcb, project_dir)
    blob.update({'source_id': source_id, 'project': pro, 'board': pcb, 'schematic': root_sch,
                 'board_sha256': board_sha, 'schematic_sha256': schematic_sha,
                 'derived_from_schematic_sha256': derived_from_schematic_sha,
                 'identity': audit, 'missing_models': missing_models})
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
    if ground_truth is not None:doc['ground_truth']=dict(ground_truth)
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
    ap.add_argument('--fusion-source', help='Native source archive to bind in package ancestry; does not itself prove equivalence')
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
                           source_id=args.source_id,
                           fusion_source=(root/args.fusion_source).resolve() if args.fusion_source else None)
    except (OSError, ValueError, AssertionError) as error:
        print(json.dumps({'error': str(error)}))
        return 2
    print(json.dumps({'identity_audit': audit, 'archive': doc['archive']}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())


if __name__ == '__main__':
    raise SystemExit(main())

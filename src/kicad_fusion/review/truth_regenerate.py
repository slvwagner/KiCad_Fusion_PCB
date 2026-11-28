"""Prove that the bound ground-truth revision alone regenerates both CAD files.

Copies ONLY the review's ground-truth folder into an empty scratch root, then:

- **KiCad**: the revision's project (schematic, board, rules, materialized symbol and
  footprint libraries, models) must equal the published KiCad project byte for byte;
- **Fusion**: the export is regenerated in the scratch root from that copy -- its native
  template, library bindings and managed library from ``native/`` -- with the review's export
  policy (layers, rules), and must equal the published Fusion design document for document
  (canonical XML, ``roundtrip.policy.native_canonical``).

Nothing outside the copied folder is read: the export policy comes from the revision's archived
copy (``native/export-config.json``); only a revision made before it was archived falls back to
the review's config, and the report says so. The KiCad side compares every project file the
revision pinned (child sheets, rules, library tables, models), not only board and root schematic. A revision without ``native/`` (made before it carried the
Fusion-side inputs) cannot regenerate the Fusion file: that is reported, not passed.

    python -m kicad_fusion.review.truth_regenerate --root ROOT

Exit codes: 0 both regenerate, 5 a difference, 6 the revision carries no Fusion-side inputs,
2 tooling failure.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
import uuid

from . import build as delivery
from .schematic_revision import sha


def check(root):
    from .fusion_sync import generate
    from ..roundtrip.workflow import documents
    from ..roundtrip.policy import native_canonical
    root = Path(root).resolve()
    cfg = json.loads((root / 'review-source.json').read_bytes())
    receipt = delivery.require_record(root, cfg['inputs']['ground_truth'])
    folder = receipt.parent; truth = json.loads(receipt.read_bytes())
    report = dict(ground_truth=dict(id=truth['id'], path=folder.relative_to(root).as_posix()))
    scratch = root / 'work' / ('truth-regenerate-' + uuid.uuid4().hex[:8])
    shutil.copytree(folder, scratch / 'truth')
    copy = scratch / 'truth'
    # KiCad: the revision's project is the KiCad project
    published = {r: delivery.require_record(root, cfg['inputs'][r]) for r in ('board', 'schematic')}
    kicad = {r: sha(copy / truth[r]) == sha(p) for r, p in published.items()}
    # the whole project, not two files: child sheets, rules, tables and models (GT6)
    from ..ir.design_truth import project_files
    project_dir = published['board'].parent
    now = {p.relative_to(project_dir).as_posix(): sha(p) for p in project_files(project_dir)}
    recorded = truth.get('source_files') or {}
    differences = sorted({name for name in now.keys() | recorded.keys() if now.get(name) != recorded.get(name)})
    report['kicad'] = dict(equal=all(kicad.values()) and not differences, files=kicad, project_differences=differences)
    # 3D: the copy's models are all there (closure) and their bytes and transforms are part of the
    # project comparison above; the assembled geometry is not compared by anything here (3D-6)
    from .model_identity import closure
    report['models3d'] = dict(closure=closure(copy / truth['board']), assembled_geometry='not_verified')
    native = truth.get('native')
    if not native:
        report['fusion'] = dict(status='not_verified', reason='this revision carries no Fusion-side inputs (native/)')
        return report
    # the export policy the revision archived (GT5); an older revision without one falls back to
    # the review's current config, and says so
    if native.get('export_config'):
        policy = json.loads((copy / native['export_config']).read_bytes())
        report['export_policy'] = 'archived with the revision'
    else:
        policy = json.loads(delivery.require_record(root, cfg['inputs']['fusion_export_config']).read_bytes())
        report['export_policy'] = "not archived in this revision: the review's current config was used"
    rec = lambda p: dict(path=p.relative_to(scratch).as_posix(), sha256=sha(p))
    config = {k: v for k, v in policy.items() if k not in ('template', 'library_binding_registry', 'models3d_library', 'output_root')}
    for role in ('template', 'library_binding_registry', 'models3d_library'):
        if role in native:
            config[role] = rec(copy / native[role])
    if 'standalone_library' in native:
        config['standalone_library'] = native['standalone_library']
    config['output_root'] = 'exports'
    (scratch / 'export-config.json').write_text(json.dumps(config, indent=1), encoding='utf-8')
    scfg = dict(review_id=cfg.get('review_id', 'truth-regenerate'), inputs=dict(board=rec(copy / truth['board']), schematic=rec(copy / truth['schematic']),
                            fusion_export_config=rec(scratch / 'export-config.json')))
    (scratch / 'review-source.json').write_text(json.dumps(scfg, indent=1), encoding='utf-8')
    generate(scratch, scfg, config, scratch / 'exports' / 'regenerated')
    a = documents(delivery.require_record(root, cfg['inputs']['fusion_bundle']))
    b = documents(scratch / 'exports' / 'regenerated' / 'Current-design.f3z')
    fusion = {k: native_canonical(a[k]) == native_canonical(b[k]) for k in ('sch', 'brd')}
    report['fusion'] = dict(equal=all(fusion.values()), documents=fusion)
    report['scratch'] = scratch.relative_to(root).as_posix()
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--root', required=True)
    a = ap.parse_args(argv)
    try:
        report = check(a.root)
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps({'error': str(error)})); return 2
    print(json.dumps(report, indent=2))
    if report['fusion'].get('status') == 'not_verified':
        return 6
    return 0 if report['kicad']['equal'] and report['fusion']['equal'] else 5


if __name__ == '__main__':
    sys.exit(main())

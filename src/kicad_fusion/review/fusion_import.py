"""Prepare a byte-preserving project for Fusion's native KiCad importer.

This is an import handoff, not an F3Z converter. The verified current package,
including all sheets, libraries, models and project exclusions, is retained.
Fusion translation, rule mapping and 3D synchronization remain not_verified.
"""
import argparse
import json
from pathlib import Path
import shutil
import zipfile

from ..io import staging_directory
from . import build as delivery, kicad_review
from .schematic_revision import save, sha

IMPORT_HELP = 'https://help.autodesk.com/cloudhelp/ENU/Fusion-ECAD/files/ECD-KICAD-IMPORTER-DO.htm'


def build(root, output):
    root = Path(root).resolve()
    output = delivery.local(root, str(output))
    if output.exists():
        raise ValueError('Import handoff output must be new')
    source = root / 'review-source.json'
    original = source.read_bytes()
    cfg = json.loads(original)
    doc = json.loads(delivery.require_record(root, cfg['inputs']['kicad_review']).read_bytes())
    manifest, prefix = kicad_review.verify_doc(
        root, doc, board_sha=cfg['inputs']['board']['sha256'],
        schematic_sha=cfg['inputs']['schematic']['sha256'])
    archive = delivery.require_record(root, doc['archive'])
    board = delivery.require_record(root, cfg['inputs']['board'])
    if manifest['files'][manifest['board']] != sha(board):
        raise ValueError('Packaged board differs from reviewed board')
    if cfg['inputs']['kicad_package'] != doc['archive']:
        raise ValueError('Review download and linked package differ')
    # A historical source schematic may have a verified KiCad derivative. The
    # importer receives the actual manifest-bound KiCad files, never old XML.
    output.parent.mkdir(parents=True, exist_ok=True)
    with staging_directory(output.parent, prefix='.fusion-import-') as temp:
        stage = Path(temp) / 'ready'
        stage.mkdir()
        package = stage / 'Fusion-import-project.zip'
        shutil.copyfile(archive, package)
        with zipfile.ZipFile(package) as z:
            z.extractall(stage / 'files')  # inspect_archive validated every member
        for name, pin in manifest['files'].items():
            if sha(stage / 'files' / prefix / name) != pin:
                raise ValueError('Extracted project differs from package')
        project = stage / 'files' / prefix / manifest['project']
        settings = json.loads(project.read_bytes())
        exclusions = settings.get('board', {}).get('design_settings', {}).get('drc_exclusions', [])
        report = dict(
            schema_version=1, kind='fusion_native_kicad_import_handoff',
            source_review_sha256=sha(source), package_sha256=sha(package),
            board_sha256=manifest['files'][manifest['board']],
            schematic_sha256=manifest['files'][manifest['schematic']],
            project_sha256=sha(project), file_hashes=manifest['files'],
            project_entrypoint='files/' + prefix + manifest['project'],
            source_project_bytes_preserved=True,
            saved_kicad_exclusions=len(exclusions),
            fusion_exclusion_translation='not_verified',
            fusion_import='not_verified', fusion_3d='not_verified',
            native_f3z_generated=False, manufacturing_approved=False,
            import_documentation=IMPORT_HELP)
        instructions = (
            '# Import the current project into Fusion\n\n'
            'This handoff contains the current KiCad design for Fusion’s native importer. '
            'It is not a generated or validated Fusion F3Z.\n\n'
            '1. Extract the complete Fusion-import-project.zip, keeping its folders intact.\n'
            '2. In Fusion, open the Data Panel and choose Upload, then KiCad Design Files.\n'
            f'3. Select `{prefix}{manifest["project"]}` from the extracted folder. '
            'Include the associated board and every schematic sheet; keep local libraries available.\n'
            '4. Choose Sheets for this sheet-based schematic and import into a separate test location.\n'
            '5. Save the import log. Check component/pad/net mappings, copper layers, routes, '
            'ground pours, thermal settings, schematic symbols and 3D model placement. '
            'Refill pours and run Fusion ERC/DRC before assessing the result.\n\n'
            f'All {len(exclusions)} saved KiCad DRC exclusions remain in the supplied project. '
            'Their translation to Fusion is not verified. Existing design findings are not fixed '
            'by importing. Fusion may translate rules, fills or model assignments differently.\n\n'
            f'Package SHA256: `{report["package_sha256"]}`\n\n'
            f'Official instructions: {IMPORT_HELP}\n')
        (stage / 'Fusion-import-instructions.md').write_text(instructions, encoding='utf-8')
        report['instructions_sha256'] = sha(stage / 'Fusion-import-instructions.md')
        save(stage / 'fusion-import-report.json', report)
        if source.read_bytes() != original or sha(archive) != report['package_sha256']:
            raise ValueError('Current review or package changed during handoff')
        stage.rename(output)
    return report


def publish(root, output):
    from . import checks, prepare
    root = Path(root).resolve()
    output = delivery.local(root, str(output))
    report = json.loads((output / 'fusion-import-report.json').read_bytes())
    source = root / 'review-source.json'
    previous = source.read_bytes()
    if sha(source) != report['source_review_sha256']:
        raise ValueError('Review advanced after handoff')
    package = output / 'Fusion-import-project.zip'
    if sha(package) != report['package_sha256']:
        raise ValueError('Import package changed')
    kicad_review.inspect_archive(package)
    if sha(output / 'Fusion-import-instructions.md') != report['instructions_sha256']:
        raise ValueError('Import instructions changed')
    cfg = json.loads(previous)
    policy = json.loads(delivery.require_record(root, cfg['policy']).read_bytes())
    for role, name in (
        ('fusion_import_project', 'Fusion-import-project.zip'),
        ('fusion_import_instructions', 'Fusion-import-instructions.md'),
        ('fusion_import_report', 'fusion-import-report.json')):
        cfg['inputs'][role] = delivery.record(root, output / name)
        if role not in policy['downloads']:
            policy['downloads'].append(role)
    cfg['scope'] += (' Current project is available for Fusion native KiCad import. '
                     'The import package preserves the current CAD and settings; '
                     'Fusion translation and 3D synchronization remain not_verified. '
                     'Older F3Z downloads are historical.')
    save(output / 'review-policy.json', policy)
    cfg['policy'] = delivery.record(root, output / 'review-policy.json')
    try:
        save(source, cfg)
        return delivery.build(root, 'review-source.json', publish=True,
            prepare=lambda r, c, p, pl, publish=False: prepare.build_preparation(
                r, c, p, pl, publish=publish, runner=checks.kicad_runner))
    except Exception:
        source.write_bytes(previous)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ('root', 'out'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    report = build(args.root, args.out)
    if args.publish:
        publish(args.root, args.out)
    print(json.dumps(report, indent=2))
    return 6  # Fusion itself has not imported these bytes yet.


if __name__ == '__main__':
    raise SystemExit(main())

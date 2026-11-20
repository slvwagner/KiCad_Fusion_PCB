"""Render engine-plotted schematic sheets in the existing revision-bound review.

This is a starting review surface, not a schematic editor or an approval gate.
Exported artwork, ERC, source parity and every project input are hash-bound.
Located notes are browser-local and exportable; task assignment and replay of
schematic edits are explicitly not implemented here.

python -m kicad_fusion.review.schematic --root <playground> --out <new-dir>
    [--source <extracted.sch>] [--library <original.flbr>]
Then use the ordinary ``kfr review refresh`` and ``review serve`` commands.
"""
import argparse
import hashlib
import json
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from .. import env
from .playground import ELECTRONICS_SUFFIXES, ELECTRONICS_NAMES, copy_electronics, project_entrypoints


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, doc):
    Path(path).write_text(json.dumps(doc, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def record(root, path):
    return {'path': Path(path).resolve().relative_to(root).as_posix(), 'sha256': sha(path)}


def checked(root, rec):
    path = (root / rec['path']).resolve()
    path.relative_to(root)
    if sha(path) != rec['sha256']:
        raise ValueError('Schematic review input changed: ' + rec['path'])
    return path


def safe_svg(text):
    """Accept static engine artwork only before embedding it in the review DOM."""
    node = ET.fromstring(text)
    allowed = {'svg', 'g', 'path', 'rect', 'circle', 'ellipse', 'line', 'polyline',
               'polygon', 'text', 'tspan', 'title', 'desc', 'defs', 'clipPath'}
    for el in node.iter():
        if el.tag.split('}')[-1] not in allowed:
            raise ValueError('Non-static schematic SVG element: ' + el.tag)
        for key, value in el.attrib.items():
            local = key.split('}')[-1].lower()
            if local.startswith('on') or local in ('href', 'src') or 'url(' in value.lower():
                raise ValueError('Active or external schematic SVG attribute: ' + key)
    if node.tag.split('}')[-1] != 'svg' or not node.get('viewBox'):
        raise ValueError('Schematic artwork needs an SVG viewBox')
    # Keep the engine spelling/namespace, remove only its XML declaration/doctype.
    return text[text.index('<svg'):]


def load(root, path, schematic_sha):
    """Reject stale artwork/checks, including changed subsheets and libraries."""
    root = Path(root).resolve()
    doc = json.loads(Path(path).read_bytes())
    if doc.get('schema_version') != 1 or doc.get('schematic_sha256') != schematic_sha:
        raise ValueError('Schematic review belongs to another schematic')
    for rec in doc['inputs']:
        checked(root, rec)
    for rec in doc['reports']:
        checked(root, rec)
    sheets = []
    for rec in doc['sheets']:
        svg = safe_svg(checked(root, rec).read_text(encoding='utf-8'))
        sheets.append(dict(name=rec['name'],title=rec.get('title',rec['name']), sha256=rec['sha256'], svg=svg))
    if not sheets:
        raise ValueError('Schematic review contains no sheets')
    return dict(doc, sheets=sheets, revision=sha(path))


def plot_project(project, target, template):
    """Fill missing schematic pen defaults on a plot-only copy, never PCB rules."""
    copy_electronics(project, target)
    return apply_drawing_defaults(target, template)


def apply_drawing_defaults(target, template):
    """Supply only absent schematic pen settings from an explicit template."""
    target = Path(target)
    defaults = json.loads(Path(template).read_bytes())
    drawing = defaults['schematic']['drawing']
    pens = {key: drawing[key] for key in ('default_wire_thickness',
            'default_bus_thickness', 'default_line_thickness', 'junction_size_choice')}
    default_class = next(c for c in defaults['net_settings']['classes'] if c['name'] == 'Default')
    changes = []
    for path in target.glob('*.kicad_pro'):
        doc = json.loads(path.read_bytes())
        settings = doc.setdefault('schematic', {}).setdefault('drawing', {})
        for key, value in pens.items():
            if key not in settings:
                settings[key] = value
                changes.append({'field': 'schematic.drawing.' + key, 'value': value})
        for cls in doc.get('net_settings', {}).get('classes', []):
            for key in ('wire_width', 'bus_width'):
                if key not in cls:
                    cls[key] = default_class[key]
                    changes.append({'class': cls['name'], 'field': key, 'value': cls[key]})
        write_json(path, doc)
    return changes


def build(root, out, source=None, library=None, plot_template=None, project=None):
    """Add schematic evidence to a playground contract; publication is separate."""
    root = Path(root).resolve()
    out = (root / out).resolve()
    out.relative_to(root)
    if out.exists():
        raise ValueError('Schematic evidence directory must be new')
    contract_path = root / 'review-source.json'
    contract = json.loads(contract_path.read_bytes())
    schematic = checked(root, contract['inputs']['schematic'])
    candidate = project is not None
    if candidate:
        project = (root / project).resolve()
        project.relative_to(root)
        board, schematic, _ = project_entrypoints(project)
        if sha(board) != contract['inputs']['board']['sha256']:
            raise ValueError('Schematic review rebind requires an unchanged board')
    else:
        project = schematic.parent
    inputs = [record(root, p) for p in sorted(project.rglob('*')) if p.is_file()
              and (p.suffix in ELECTRONICS_SUFFIXES or p.name in ELECTRONICS_NAMES)]
    out.mkdir(parents=True)
    if candidate:
        from . import kicad_package
        package, _ = kicad_package.build(root, project, out_zip=(out/'kicad_package.zip').relative_to(root).as_posix(),
                                        doc_path=(out/'kicad-review.json').relative_to(root).as_posix(),
                                        source_id=contract['review_id'])
        contract['inputs'].update(board=record(root, board), schematic=record(root, schematic),
                                  kicad_package=package['archive'],
                                  kicad_review=record(root, out/'kicad-review.json'))
        contract['evidence_binding'] = {'board_sha256': sha(board), 'schematic_sha256': sha(schematic)}
    if source:
        source = (root / source).resolve()
        inputs.append(record(root, source))
    if library:
        library = Path(library).resolve()
        target = root / 'input' / library.name
        if target.exists() and sha(target) != sha(library):
            raise ValueError('Different library already in playground')
        if target != library:
            shutil.copyfile(library, target)
        if sha(target) != sha(library):
            raise ValueError('Library copy changed')
        inputs.append(record(root, target))
        contract['inputs']['fusion_source_library'] = record(root, target)
    cli = str(env.kicad_cli())
    plot_schematic = schematic
    display_changes = []
    if plot_template:
        template_copy = out / 'plot-defaults.kicad_pro'
        shutil.copyfile(plot_template, template_copy)
        display_changes = plot_project(project, out / 'plot-project', template_copy)
        inputs.append(record(root, template_copy))
        inputs.extend(record(root, p) for p in sorted((out / 'plot-project').rglob('*')) if p.is_file())
        plot_schematic = out / 'plot-project' / schematic.name
    plot_dir = out / 'plots'
    plot_dir.mkdir()
    result = env.run_hidden([cli, 'sch', 'export', 'svg', '--output', str(plot_dir),
                             str(plot_schematic)], timeout=120,
                            kicad_config_home=root / '.engine-profile', crash_dialogs_suppressed=True)
    if result.returncode or not list(plot_dir.glob('*.svg')):
        raise ValueError('Schematic SVG export failed (exit %s): %s%s' % (result.returncode, result.stdout, result.stderr))
    erc_path = out / 'erc.json'
    result = env.run_hidden([cli, 'sch', 'erc', '--format', 'json', '--severity-all',
                             '--exit-code-violations', '--output', str(erc_path),
                             str(schematic)], timeout=120,
                            kicad_config_home=root / '.engine-profile', crash_dialogs_suppressed=True)
    if result.returncode not in (0, 5) or not erc_path.is_file():
        raise ValueError('Schematic ERC failed (exit %s): %s%s' % (result.returncode, result.stdout, result.stderr))
    erc = json.loads(erc_path.read_bytes())
    violations = [dict(v, sheet=s.get('path', '')) for s in erc['sheets']
                  for v in s.get('violations', [])]
    erc_summary = {'status': 'failed' if violations else 'passed',
                   'finding': '%d ERC violation objects in the converted project' % len(violations)}
    parity = {'status': 'not_verified', 'finding': 'No source schematic supplied'}
    if source:
        from ..emit.legacy_sch import check_parity
        errors, report = check_parity(source, project)
        parity = {'status': 'failed' if errors else 'passed',
                  'finding': '; '.join(errors) if errors else 'Every source sheet terminal multiset matches KiCad XML',
                  'sheets': report}
    reports = [record(root, erc_path)]
    for name, summary in (('erc-summary', erc_summary), ('source-parity', parity)):
        summary['inputs'] = inputs
        path = out / (name + '.json')
        write_json(path, summary)
        reports.append(record(root, path))
        contract['inputs']['schematic_' + name] = record(root, path)
    plots = sorted(plot_dir.glob('*.svg'))
    # The converted hierarchy has a root index page: prefer a circuit sheet initially.
    plots.sort(key=lambda p: (p.stem == schematic.stem, p.name))
    from .schematic_workspace import sheet_index
    titles={row['plot_name']:row['title'] for row in sheet_index(schematic,root)}
    sheets = [dict(record(root, p), name=p.stem,title=titles.get(p.stem,p.stem)) for p in plots]
    doc = {'schema_version': 1, 'schematic_sha256': sha(schematic),
           'engine': env.kicad_version(), 'inputs': inputs, 'reports': reports,
           'sheets': sheets, 'erc': erc_summary, 'parity': parity,
           'violations': violations, 'display_changes': display_changes,
           'capabilities': [
               {'feature': 'Engine schematic artwork, sheet selection, zoom and pan', 'status': 'implemented'},
               {'feature': 'Located notes, browser-local persistence and JSON export', 'status': 'implemented'},
               {'feature': 'Shared schematic notes and AI task assignment', 'status': 'not_implemented'},
               {'feature': 'Click ERC finding to highlight its schematic location', 'status': 'not_implemented'},
               {'feature': 'Schematic edits, PCB synchronization and native Fusion acceptance', 'status': 'not_verified'}]}
    path = out / 'schematic-review.json'
    write_json(path, doc)
    load(root, path, sha(schematic))
    contract['inputs']['schematic_review'] = record(root, path)
    policy_path = checked(root, contract['policy'])
    policy = json.loads(policy_path.read_bytes())
    policy['page']['schematic_role'] = 'schematic_review'
    if not any(g['id'] == 'S0' for g in policy['gates']):
        policy['gates'].append({'id': 'S0', 'title': 'Schematic baseline'})
    for name in ('erc-summary', 'source-parity'):
        if not any(c['id'] == 'schematic_' + name for c in policy['checks']):
            policy['checks'].append({'id': 'schematic_' + name, 'gate': 'S0',
                                 'mode': 'reuse_evidence', 'role': 'schematic_' + name,
                                 'description': 'Schematic ' + name})
    if library and 'fusion_source_library' not in policy['downloads']:
        policy['downloads'].append('fusion_source_library')
    # Include the original archive as a download as well as retaining it on disk.
    manifest = json.loads((root / 'playground.json').read_bytes())
    if manifest.get('fusion'):
        checked(root, manifest['fusion'])
        contract['inputs']['fusion_source_archive'] = manifest['fusion']
        if 'fusion_source_archive' not in policy['downloads']:
            policy['downloads'].append('fusion_source_archive')
    for rec in inputs:
        checked(root, rec)
    write_json(policy_path, policy)
    contract['policy'] = record(root, policy_path)
    write_json(contract_path, contract)
    return doc


def render(doc):
    assets = Path(__file__).parent / 'assets'
    payload = json.dumps(doc, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    return ((assets / 'schematic_review.html').read_text(encoding='utf-8')
            + '<script type="application/json" id="schematic-review-data">' + payload + '</script>'
            + '<script>' + (assets / 'schematic_review.js').read_text(encoding='utf-8') + '</script>')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--source')
    parser.add_argument('--library')
    parser.add_argument('--plot-template', help='Installed KiCad project template for missing schematic pen defaults on a plot-only copy')
    parser.add_argument('--project', help='Rebind to a corrected project inside the playground; requires an identical board')
    args = parser.parse_args()
    try:
        doc = build(args.root, args.out, args.source, args.library, args.plot_template, args.project)
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    print(json.dumps({'engine': doc['engine'], 'erc': doc['erc']['finding'],
                      'parity': doc['parity']['finding']}, indent=2))
    return 5 if 'failed' in (doc['erc']['status'], doc['parity']['status']) else 6


if __name__ == '__main__':
    raise SystemExit(main())

"""Dedicated schematic workspace built from the existing immutable review evidence.

Shares the schematic renderer, page chrome, sidebar resizers, KiCad launch panel
and revision-bound task service. ERC navigation uses source symbol identities,
not unchecked coordinates in an engine report. This page is also a linked,
manifest-bound resource of the combined review; it is not a second data source.
"""
import hashlib
import html
import json
import re
from pathlib import Path

from ..ir.sexpr import parse, children, child
from .tasks import review_id


def sheet_index(root_schematic, root):
    """Read all hierarchy instances, retaining their native sheet paths and UUIDs."""
    rows = []
    def visit(path, names, ancestors):
        path = path.resolve()
        path.relative_to(root)
        if path in ancestors:
            raise ValueError('Cyclic schematic hierarchy')
        tree = parse(path.read_text(encoding='utf-8'))
        components = []
        for symbol in children(tree, 'symbol'):
            props = {p[1]: p[2] for p in children(symbol, 'property')}
            at, uid = child(symbol, 'at'), child(symbol, 'uuid')
            if at is None or uid is None:
                continue
            components.append({'id': str(uid[1]), 'reference': str(props.get('Reference', '')),
                               'value': str(props.get('Value', '')), 'footprint': str(props.get('Footprint', '')),
                               'x': float(at[1]), 'y': float(at[2]),
                               'symbol': str(child(symbol, 'lib_id')[1]),
                               'unit': str(child(symbol, 'unit')[1])})
        rows.append({'path': '/' + '/'.join(names) + ('/' if names else ''),
                     'plot_name': root_schematic.stem + ('-' + '-'.join(names) if names else ''),
                     'title': ' / '.join(names) if names else 'Root sheet', 'components': components,
                     'source': path.relative_to(root).as_posix()})
        for sheet in children(tree, 'sheet'):
            props = {p[1]: p[2] for p in children(sheet, 'property')}
            visit(path.parent / props['Sheetfile'], [*names, str(props['Sheetname'])], {*ancestors, path})
    visit(root_schematic, [], set())
    return rows


def model(root, doc, schematic, board_sha):
    index = sheet_index(Path(schematic), Path(root).resolve())
    from .schematic import checked
    bound = {rec['path']: rec for rec in doc['inputs']}
    for row in index:
        if row['source'] not in bound:
            raise ValueError('Schematic workspace sheet is not a bound input: ' + row['source'])
        checked(Path(root).resolve(), bound[row['source']])
    pages, components = [], []
    for number, sheet in enumerate(doc['sheets']):
        matches = [row for row in index if row['plot_name'] == sheet['name']]
        match = matches[0] if len(matches) == 1 else None
        pages.append({'index': number, 'name': sheet['name'],
                      'title': match['title'] if match else sheet['name'],
                      'path': match['path'] if match else None,
                      'mapping': 'verified_by_name' if match else 'not_verified'})
        if match:
            components.extend(dict(c, sheet=number, sheet_path=match['path']) for c in match['components'])
    findings = []
    seen = {}
    for violation in doc['violations']:
        references = sorted({m.group(1) for item in violation.get('items', [])
                             for m in re.finditer(r'(?:\bSymbol|\bof)\s+([^\s\[\]]+)', item.get('description',''))})
        matches = [c for c in components if c['sheet_path'] == violation.get('sheet')
                   and (c['reference'] in references or any(c['id'] == i.get('uuid') for i in violation.get('items', [])))]
        key = hashlib.sha256(json.dumps(violation, sort_keys=True).encode()).hexdigest()[:24]
        seen[key] = seen.get(key, 0) + 1
        findings.append({'id': 'erc-' + key + '-' + str(seen[key]), 'stable_key': key,
                         'title': violation['description'], 'kind': violation['type'],
                         'severity': violation['severity'], 'status': 'open', 'references': references,
                         'sheet_path': violation.get('sheet'), 'items': violation.get('items', []),
                         'locations': [{k:c[k] for k in ('id','reference','sheet','x','y')} for c in matches],
                         'location_scope': 'component_anchor' if matches else 'not_verified'})
    report = {'schema_version': 1, 'board_sha256': board_sha,
              'schematic_sha256': doc['schematic_sha256'], 'schematic_evidence_sha256': doc['revision'],
              'engine': doc['engine'], 'findings': findings, 'scope': 'Schematic ERC review; dispositions are not waivers.'}
    report['review_id'] = review_id(report)
    return {'sheets': pages, 'components': components, 'report': report,
            'parity': [
                {'feature': 'Three panels, resizers, theme, zoom, overview, sheet navigation', 'status': 'implemented'},
                {'feature': 'ERC filters, selection, component navigation and copy/export', 'status': 'implemented'},
                {'feature': 'Shared assignment, AI instructions, Ignore/Restore with recorded history', 'status': 'implemented'},
                {'feature': 'Exact failing-pin/segment location', 'status': 'not_verified', 'note': 'Markers show matched component anchors.'},
                {'feature': 'Located notes', 'status': 'partial', 'note': 'Browser-local; export JSON. Shared note storage is not implemented.'},
                {'feature': 'Automatic transfer of schematic decisions between changed revisions', 'status': 'not_implemented'},
                {'feature': 'Automatic schematic edits and native PCB synchronization', 'status': 'not_verified'}]}


def write(root, prep, data):
    from . import page, schematic
    doc = data['schematic_review']
    context = data['checklist_context']
    from .schematic import checked
    roots = [rec for rec in doc['inputs'] if rec['path'].endswith('.kicad_sch')
             and rec['sha256'] == doc['schematic_sha256']]
    if not roots:
        raise ValueError('No bound root schematic for the workspace')
    models = [model(root, doc, checked(Path(root).resolve(), rec),
                    context['inputs']['board']['sha256']) for rec in roots]
    if any(candidate != models[0] for candidate in models[1:]):
        raise ValueError('Ambiguous schematic roots in workspace evidence')
    workspace = models[0]
    assets = Path(__file__).parent / 'assets'
    read = lambda name: (assets/name).read_text(encoding='utf-8')
    encode = lambda value: json.dumps(value, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    # Reuse the owned template's base theme, up to its explicit board-CSS boundary.
    base_css = read('release_review.html').split('<style>', 1)[1].split('/*__BOARD_CSS_LINE__*/', 1)[0]
    title = html.escape('Schematic review' + (' — ' + data['source']['review_id']
                                            if data['source'].get('review_id') else ''))
    package = page._kicad_review_panel(data['kicad_review']) if data.get('kicad_review') else ''
    body = ('<!doctype html><html lang="en" data-theme="dark"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>' + title + '</title><style>' + base_css + read('review_header.css')
            + read('display_controls.css') + read('findings_display.css') + read('schematic_workspace.css')
            + '</style><body class="schematic-workspace-page">'
            '<header id="review-header"><h1>' + title + '</h1><button id="theme-toggle" type="button">Light mode</button>'
            '<nav id="review-navigation"><a href="review.html">Combined review</a><a href="#sw-downloads">Downloads</a>'
            '<a href="#sch-capabilities">Process gaps</a></nav></header>'
            + schematic.render(doc) + read('schematic_workspace.html')
            + '<section id="sw-downloads"><h2>Downloads</h2>' + page._downloads_html(data['downloads']) + '</section>'
            + package
            + '<script>const FINDING_REVIEW = ' + encode(workspace['report']) + ';</script>'
            + '<script>window.SCHEMATIC_WORKSPACE = ' + encode(workspace) + ';</script>'
            + '<script>' + read('review_instruction_dialog.js') + read('schematic_workspace.js') + '</script>'
            + '<script>' + read('resizers.js')
            + "document.getElementById('review-resize-left').setAttribute('aria-label','Resize sheets and display sidebar');"
            + "document.getElementById('review-resize-right').setAttribute('aria-label','Resize schematic findings sidebar');</script>"
            + ('<script>' + read('kicad_review.js') + '</script>' if package else '')
            + '<script>' + read('download_guard.js') + '</script></body></html>')
    (Path(prep)/'schematic-review.html').write_text(body, encoding='utf-8')
    (Path(prep)/'schematic-workspace.json').write_text(json.dumps(workspace, indent=2)+'\n', encoding='utf-8')
    return workspace

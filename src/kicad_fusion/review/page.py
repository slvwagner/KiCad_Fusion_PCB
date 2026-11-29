"""Assemble the combined review page from the owned template.

Template + data blob, following the review-page doctrine in
``skills/design-review-page``: the placeholder marker lives on its own whole
line and is replaced by one complete statement; every claim comes from the
policy/evidence inputs bound by the preparation, nothing is computed in the
browser.  The page must also open from ``file://`` -- the download guard is
inlined, not referenced.
"""
import html
import json
import re
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / 'assets'
MODEL_MARKER = '/*__MODEL_LINE__*/'
GUARD_MARKER = '/*__GUARD_LINE__*/'
DOWNLOADS_MARKER = '/*__DOWNLOADS_LINE__*/'
VIEWS3D_MARKER = '/*__VIEWS3D_LINE__*/'
KICAD_MARKER = '/*__KICAD_LINE__*/'
BOARD_CSS_MARKER = '/*__BOARD_CSS_LINE__*/'
BOARD_BLOBS_MARKER = '/*__BOARD_BLOBS_LINE__*/'
BOARD_ASSETS_MARKER = '/*__BOARD_ASSETS_LINE__*/'
BOARD_ASSET_FILES = ('board_viewer.js', 'route_lookup.js', 'review_instruction_dialog.js',
                     'findings_display.js',
                     'findings_labels.js', 'display_controls.js')
# Adopted platform modules (provenance in vendor/PROVENANCE.md): resizers and
# the grouping/table code the release sections render with, then the release
# renderer itself, which builds #release-checklist from the preparation blob.
PREP_ASSET_FILES = ('resizers.js', 'grouping.js', 'board_review_links.js',
                    'preparation_renderer.js')
PREP_MARKER = '/*__PREP_LINE__*/'
COMPONENT_MARKER = '/*__COMPONENT_LINE__*/'
COMPONENT_ASSET_FILES = ('component_review_groups.js', 'component_review.js')
# Component review surface (row 1.9): selection, grouping, assignment, AI
# instructions and Ignore/Restore on the registered COMPONENT_REVIEW
# identity through the SAME task API. Columns carry only fields this
# platform's board actually measures; the note says so where the sibling's
# richer specification data does not exist here — invented data would be
# worse than empty columns.
COMPONENT_SECTION = '<style>#component-table{font-size:14px}#component-table th{cursor:pointer;position:sticky;top:0;background:var(--panel)}#component-table tr[aria-selected="true"]{outline:2px solid var(--accent);outline-offset:-2px}.component-partial{opacity:.72}.component-focused{background:var(--control)}.component-group-count{display:block;color:var(--muted);font-size:12px}#component-review .toolbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:8px 0}#component-review details{margin-top:6px}</style>\n' + (ASSETS / 'component_review.html').read_text(encoding='utf-8')
RELEASE_CSS_MARKER = '/*__RELEASE_CSS_LINE__*/'
RELEASE_CHECKLIST_MARKER = '/*__RELEASE_CHECKLIST__*/'
REVIEW_HEADER_MARKER = '/*__REVIEW_HEADER_LINE__*/'
BOARD_CSS_FILES = ('board_view.css', 'findings_display.css', 'display_controls.css')
# Vendored three.js runtime for the interactive GLB view; sources, hashes and
# the reason for pinning r147 (last UMD release) live in viewer3d/SOURCES.json.
# Order matters: the loader and controls attach to the global THREE; the
# viewer exposes window.board3D; the adopted mode/visibility controller and
# the rotation card driver come last.
VIEWER3D_ASSET_FILES = ('viewer3d/three.min.js', 'viewer3d/GLTFLoader.js',
                        'viewer3d/BufferGeometryUtils.js', 'viewer3d/OrbitControls.js',
                        'viewer3d/TrackballControls.js',
                        'viewer3d/loader.js', 'viewer3d/viewer3d.js',
                        'viewer3d/controls.js', 'viewer3d/rotations.js')


def _load(name):
    text = (ASSETS / name).read_text(encoding='utf-8')
    if not text:
        raise ValueError('Template content is empty: ' + name)
    return text


def merged_findings(reports, board_sha256):
    """One display report across all bound findings roles.

    The findings panel consumes a single FINDING_REVIEW blob; role reports
    stay separate evidence in the preparation.  Ids must stay unique across
    roles -- a clash is a build error, not a rename, because assignment
    history is keyed by id.

    The page's findings contract (their board_findings producer; measured
    2026-11-02): every finding carries the row/CSV fields with honest nulls
    — ``gap_mm``/``overlap_mm2`` are null when not measured (an absent key
    renders as "NaN mm outline gap": ``undefined !== null`` is how their
    renderer branches) — and the summary renders ``counts`` BY KEY, so the
    merged report carries the full counts vocabulary: role reports' own
    counts are merged first, per-kind derivations fill only keys no role
    provided, and every remaining key is an honest zero.
    """
    findings = []
    counts = {}
    for report in reports:
        for f in report.get('findings', []):
            # normalize a COPY: the role report keeps its own stored
            # truth (its stored review_id self-hash binds these bytes --
            # mutating a row here would break every later register)
            findings.append(dict(f))
        for key, value in (report.get('counts') or {}).items():
            counts[key] = counts.get(key, 0) + (value or 0)
    ids = [f['id'] for f in findings]
    if len(ids) != len(set(ids)):
        raise ValueError('Finding ids must be unique across bound reports')
    if not reports:
        return None
    for f in findings:
        f.setdefault('gap_mm', None)
        f.setdefault('overlap_mm2', None)
    # per-kind derivations (their board_findings counts build), only where a
    # role report did not already count its own truth
    by_kind = {}
    for f in findings:
        by_kind[f.get('kind', '')] = by_kind.get(f.get('kind', ''), 0) + 1
    derived = {
        'body_overlaps': by_kind.get('body_overlap', 0),
        'uncertain_overlaps': by_kind.get('envelope_overlap', 0),
        'body_land_overlaps': by_kind.get('body_land_overlap', 0),
        'proximity': by_kind.get('body_proximity', 0),
        'model_reviews': by_kind.get('body_model_review', 0),
        'missing_outlines': by_kind.get('missing_outline', 0),
        'crowding': by_kind.get('crowding', 0),
        'circuit_crowding': sum(1 for f in findings
                                if f.get('kind') == 'crowding'
                                and (f.get('circuit_context') or {})
                                .get('move_requires_circuit_review')),
        'routing_detours': by_kind.get('routing_detour', 0),
        'generic_net_names': by_kind.get('generic_net_name', 0),
        'silk_body_outlines': by_kind.get('silk_body_outline', 0),
        'silk_text_overlaps': by_kind.get('silk_text_overlap', 0),
        'silk_text_spacing': by_kind.get('silk_text_spacing', 0),
        'connection_findings': sum(by_kind.get(k, 0) for k in
                                   ('wire_stub', 'missed_pad', 'pad_anchor',
                                    'junction_contact')),
        'native_connection_findings': sum(by_kind.get(k, 0) for k in
                                          ('native_stub', 'native_open',
                                           'native_thermal')),
    }
    for key, value in derived.items():
        counts.setdefault(key, value)
    resolved = sum(1 for f in findings if f.get('status') == 'resolved')
    counts.setdefault('resolved', resolved)
    for key in ('resolved', 'missing_outlines'):
        counts.setdefault(key, 0)
    from .tasks import review_id
    merged = {'schema_version': 1, 'board_sha256': board_sha256, 'findings': findings,
              'counts': counts,
              'native_drc_coverage': [r['native_drc_coverage'] for r in reports if 'native_drc_coverage' in r],
              'scope': 'Merged display report; per-role reports in this preparation are the evidence.'}
    merged['review_id'] = review_id(merged)
    return merged


def _esc(s):
    return str(s if s is not None else '').replace('&', '&amp;').replace('<', '&lt;') \
        .replace('>', '&gt;').replace('"', '&quot;').replace("'", '&#39;')


def _downloads_html(downloads):
    """Expose usable CAD packages/models separately from reports and original sources."""
    if not downloads:
        return '<p class="muted">No files declared for this review.</p>'
    names={'fusion_bundle':'Current Fusion design — F3Z bundle', 'fusion_sync_report':'Current Fusion export verification and limitations',
           'fusion_library':'Current shared library — Fusion LBR', 'ground_truth':'Ground-truth revision manifest', 'library_catalog':'Ground-truth library catalog',
           'fusion_round_trip_candidate_archive':'Fusion round-trip candidate — F3Z',
           'fusion_round_trip_candidate_library':'Fusion round-trip candidate — LBR',
           'fusion_library_reuse':'Shared Fusion devices and instance mappings',
           'fusion_import_project':'Alternative KiCad import package — ZIP, not F3Z',
           'historical_fusion_import_project':'Historical import workaround — not the current project',
           'fusion_routing_verification':'Fusion/KiCad routing verification', 'kicad_package':'KiCad project package', 'board_project':'KiCad board and project',
           'board_step':'3D assembly — STEP', 'model_glb':'Interactive 3D model — GLB',
           'fusion_source_archive':'Original Fusion source — F3Z',
           'fusion_source_board':'Original Fusion source — board'}
    groups=[('fusion-files','Design files',[]),('model-downloads','3D models',[]),
            ('original-source-downloads','Original source files',[]),
            ('standalone-downloads','Reports and evidence',[])]
    for d in downloads:
        role=d['role'];suffix=Path(d['name']).suffix.lower()
        index=2 if role.startswith('fusion_source_') else 1 if suffix in ('.step','.stp','.glb','.gltf') else 0 if role in ('board','schematic','kicad_package','board_project','project') or suffix in ('.kicad_pcb','.kicad_sch','.kicad_pro','.f3z','.flbr','.lbr','.brd','.sch') else 3
        groups[index][2].append(d)
    rows=[]
    for id_,title,items in groups:
        if not items:continue
        links=[]
        for d in items:
            label=names.get(d['role'],d['role'].replace('_',' ').capitalize())
            if (Path(d['name']).suffix.lower()=='.f3z'
                    and d['role'] not in ('fusion_bundle', 'fusion_round_trip_candidate_archive',
                                          'fusion_source_archive')):
                label='Historical Fusion archive — not the current design ('+label+')'
            links.append(f'<div class="review-download"><strong>{_esc(label)}</strong><br>'
                         f'<a download data-sha256="{_esc(d["sha256"])}" href="{_esc(d["href"])}">'
                         f'{_esc(d["name"])}</a><code>{_esc(d["sha256"][:16])}…</code></div>')
        note='<p>Original input before native repairs; this is not a regenerated current Fusion upload.</p>' if id_=='original-source-downloads' else ''
        rows.append(f'<section id="{id_}"><h2>{title}</h2>{note}<div class="download-cards">'+''.join(links)+'</div></section>')
    return ''.join(rows)


def downloads_with_href(root, prep, downloads):
    rows = []
    depth = len(prep.relative_to(root).parts)
    for role, rec in downloads.items():
        rows.append({'role': role, 'path': rec['path'], 'sha256': rec['sha256'],
                     'name': Path(rec['path']).name,
                     'href': ('../' * depth) + rec['path']})
    return rows


def _board3d_rows(board, families):
    """The per-reference rows the 3D module set consumes (BOARD3D_DATA.rows).

    Family membership comes from the pipeline's own sidecar; a reference
    without one is honestly 'missing model' (the GLB carries nothing for it,
    so the rotation card stays disabled for it).  GLB-space pivot arrays are
    not claimed: this viewer calibrates its pin-pair pivots from the sidecar
    and the node positions, so rows carry what the row set is used for --
    identity, family, side, value -- as empty lists where the sibling build
    would carry its own emitted pivots."""
    components = (board or {}).get('components') or []
    refs = (families or {}).get('refs') or {}
    rows = []
    for c in components:
        ref = str(c.get('reference') or '')
        if not ref or ref == 'None':
            continue
        fam = refs.get(ref) or None
        rows.append({
            'reference': ref, 'family': fam,
            'status': 'modelled' if fam else 'missing model',
            'value': c.get('value', '') or '', 'side': c.get('side', ''),
            'package': c.get('package', ''),
            # Not measured in this build's producer; claimed empty, not faked.
            'quality': '', 'contact_screen': [], 'position': [None, None],
            'rotation': None, 'fusion_rotation': None, 'rotation_error_deg': None,
            'pads_pivot_glb': [], 'footprint_pivot_glb': [], 'feature_kind': '',
        })
    return rows


def _views3d_html(views3d, board=None):
    """The live model viewer, its rotation review and the GLB's download link.

    The markup follows the sibling page's attach shape exactly (mode-bar
    camera buttons, board3d-selection status, the component-model rotation
    card, the coverage note, the hash-bound GLB link): the adopted 3D
    modules create their own mode bar and sidebar panel from these ids, and
    the rotation controller reads ``window.BOARD3D_DATA``.  The still-rendered
    view PNGs are retired (the interactive GLB supersedes them; prepared
    2026-10-31 -- the viewer carries the same hash-bound link the guard crawl
    checks, so file:// opens download the GLB instead).  The model link must
    appear as a literal ``href`` so the serving guard's link crawl hash-binds
    it, and the viewer fetches that same URL, so the crawled byte and the
    rendered model can never diverge.

    The reference -> family map, when the preparation binds one, rides inline
    (``<script type="application/json">``) rather than behind a fetch: it is
    hash-bound through the page itself, and kin-aware rotation needs no extra
    fetch surface.  It carries the per-instance board-frame pivot (pin-pair
    centre) and origin rows the viewer needs to calibrate the board->GLB map
    from bytes instead of trusting an axis convention.
    """
    views3d = views3d or {}
    model = views3d.get('model')
    if not model:
        return ''
    out = []
    families = views3d.get('families')
    # A build that measured the pivots emits its own rows (glb-space pivots
    # it calibrated from the GLB it ships); the page serves those verbatim.
    # Rows are only synthesized here when the record carries none, and then
    # honestly -- empty pivot arrays, never a guessed convention.
    rows = views3d.get('rows') or _board3d_rows(board, families)
    modelled = sum(1 for r in rows if r['status'] == 'modelled')
    coverage = (str(modelled) + ' modelled items of ' + str(len(rows))
                + ' referenced. Unmapped footprints are flat in this view; '
                'their labels stay with the 2D board review.')
    out.append(
        ('<section id="views3d-live" hidden data-model="%s">'
        '<p id="views3d-live-buttons"><button type="button" data-v3dlive="iso-top">Isometric top</button> '
        '<button type="button" data-v3dlive="top">Top</button> '
        '<button type="button" data-v3dlive="iso-bottom">Isometric bottom</button> '
        '<button type="button" data-v3dlive="bottom">Bottom</button> '
        '<button type="button" data-v3dlight="studio">Studio</button> '
        '<button type="button" data-v3dlight="bright">Bright inspection</button> '
        '<button type="button" data-v3dlight="dusk">Dusk</button></p>'
        '<div id="views3d-canvas"></div>'
        '<p id="board3d-selection" role="status">Click a component, or select a finding.</p>'
        '<details id="board3d-rotation" open><summary>Adjust component model rotation</summary>'
        '<p id="board3d-rotation-target">Select one component to adjust its model.</p>'
        '<div id="board3d-rotation-controls">'
        '<label>Apply to <select id="board3d-rotation-scope">'
        '<option value="instance">This component</option>'
        '<option value="family" selected>Same package</option></select></label>'
        '<label>Pivot <select id="board3d-rotation-pivot">'
        '<option value="pads">Pad centre</option>'
        '<option value="footprint">Footprint origin</option></select></label>'
        '<button type="button" id="board3d-rotate-minus">&minus;90&deg;</button>'
        '<label>Correction <input id="board3d-rotation-angle" type="number" min="-360" max="360" step="1" value="0">&deg;</label>'
        '<button type="button" id="board3d-rotate-plus">+90&deg;</button>'
        '<button type="button" id="board3d-rotation-apply">Apply and save</button>'
        '<button type="button" id="board3d-rotation-reset">Reset</button>'
        '<button type="button" id="board3d-rotation-reload">Reload saved</button>'
        '<button type="button" id="board3d-rotation-export">Export adjustments</button></div>'
        '<p id="board3d-rotation-status" role="status">Corrections affect the review model; '
        'Fusion and PCB placement stay unchanged.</p>'
        '<small>Rotation about the PCB normal. Positive is counterclockwise from the component '
        'side. R: +90&deg; &middot; Shift+R: &minus;90&deg; &middot; Esc: deselect. '
        'Package-wide rotation is the default.</small></details>'
        '<p>%s</p>')
        % (_esc(model['href']), _esc(coverage)))
    origin = ('GLB tessellated from the supplied STEP assembly' if views3d.get('source_kind')=='step_assembly'
              else 'GLB exported by the engine from the model-injected derived board')
    p_hint = ('<p>Drag to rotate, wheel to zoom, right-drag to pan. '
              'Interactive model: <a download href="%s" data-sha256="%s">%s</a> '
              '(%s, hash-checked '
              'like downloads). The live view loads through the review server; from file:// '
              'download the GLB and open it in any glTF viewer. %s</p>'
              % (_esc(model['href']), _esc(model['sha256']),
                 _esc(model['name']), _esc(origin), _esc(model['note'])))
    out.append(p_hint)
    for role,title in (('source_step','Source STEP'),('alignment','STEP placement evidence')):
        if views3d.get(role):
            rec=views3d[role];out.append('<p><a download href="%s" data-sha256="%s">%s</a></p>'%(_esc(rec['href']),_esc(rec['sha256']),title))
    out.append('</section>')
    if families:
        fam_json = json.dumps(families, separators=(',', ':'), sort_keys=True)
        out.append('<script type="application/json" id="views3d-families-data">'
                   + fam_json.replace('</', '<\\/') + '</script>')
    b3d = {'schema_version': 1,
           'source_kind': views3d.get('source_kind','derived_board'),
           'board_sha256': (board or {}).get('board_sha256', ''),
           'model_sha256': model['sha256'],
           'rows': rows}
    out.append('<script>window.BOARD3D_DATA='
               + json.dumps(b3d, separators=(',', ':'), ensure_ascii=False).replace('</', '<\\/')
               + ';</script>')
    out.append('<style>' + _load('viewer3d/board3d_style.css') + '</style>')
    for name in VIEWER3D_ASSET_FILES:
        out.append('<script>' + _load(name) + '</script>')
    return ''.join(out)


def preparation_data(source, workflow, checks, board, findings_review):
    """The release-section blob, adapted to this build's own inputs.

    The adopted release renderer consumes the sibling's preparation contract;
    every field is filled honestly from what THIS build has: component rows
    from the board blob (undeclared release aspects stay empty/Not reviewed),
    remaining joins from the DRC verdict of this build, no invented
    populations, exports or assembly measures."""
    components = (board or {}).get('components') or []
    rows = []
    for c in components:
        ref = str(c.get('reference') or '')
        if not ref or ref == 'None':
            continue
        rows.append({
            'id': 'component-' + ref, 'reference': ref,
            'side': c.get('side', ''), 'value': c.get('value', '') or c.get('type', ''),
            'package': c.get('package', ''), 'mpn': c.get('mpn', '') or '',
            # Release aspects this build does not measure: declared, not faked.
            'population': c.get('population', ''), 'open_items': sorted({f.get('title', '') for f in (findings_review or {}).get('findings', []) if f.get('status') != 'resolved' and ref in f.get('references', [])}), 'sizing_screen': False,
            'orientation': '', 'target_pad': '', 'marking_faces': '',
            'tolerance': '', 'power': '', 'voltage': '',
            'specification_review': 'Electrical sizing and model qualification not evaluated by this data pipeline.', 'review_notes': '',
            'x': c.get('x', ''), 'y': c.get('y', ''),
            'rotation': c.get('rotation', ''), 'nets': c.get('nets', ''),
            'circuit_role': c.get('kind', ''),
        })
    drc = next((c for c in checks if c.get('id') == 'kicad_drc'), None)
    remaining_joins = 0 if (drc and drc.get('status') == 'passed') else None
    counts = (findings_review or {}).get('counts') or {}
    return {
        'schema_version': 1,
        'context': {'id': source['review_id'],
                    'fingerprint': source.get('fingerprint', ''),
                    'source_scope': source.get('scope', '')},
        'summary': {
            'references': len(rows),
            'sizing_screen_references': 0,
            'remaining_joins': remaining_joins,
            'population_conflicts': [],
            'board_findings': ({'body_overlaps': counts.get('body_overlaps', 0),
                                'uncertain_overlaps': counts.get('uncertain_overlaps', 0)}
                               if findings_review else None),
        },
        'silkscreen': None,
        'workflow': {'gates': workflow.get('gates', []),
                     'phase': workflow.get('phase', ''),
                     'next_gate': workflow.get('next_gate')},
        'checks': checks,
        'rows': rows,
        'assembly': {'plain_holes': [], 'declared_feature_components': [],
                     'required': [],
                     'scope': 'Not measured in this trial; the release-preparation '
                              'procedure owns the mounting/fiducial inventory.'},
        'exports': [],
    }


def component_review_const(data, board_blob):
    """const COMPONENT_REVIEW with a REGISTERABLE identity AND its queue.

    Measured 2026-11-02: the const carried the SOURCE id ('kct-trial-…',
    not a self-hash), so the task store refused to register it and the
    component queue's every /api/tasks call answered "Unknown review"
    forever — the same shape of dead wire the merged review's parse
    failure was (2026-11-01).  Identity = the blob's own self-hash (the
    register law); the source id stays visible as source_review_id.

    And the queue needs rows: the sibling's law is one synthesized finding
    per populated component (``component-<ref>``, kind component_review,
    carrying the board row) so assignments/ignores/instructions have task
    identities to bind — an empty-const component page could parse, register,
    and still not list a single task.  Component rows carry exactly what
    this platform's board measures; no invented specification fields.
    """
    from .tasks import review_id
    if not isinstance(board_blob, dict) or not board_blob.get('board_sha256'):
        return ''
    # The same skip law as preparation_data: a part without a designator
    # (empty, or an importer's literal "None") has no queue row.  A board can
    # still repeat a designator; the task store refuses duplicate ids
    # (measured: two "None" parts stopped the review server at start-up), so
    # a repeat gets a counted suffix instead of a second identical id.
    rows = sorted((r for r in board_blob.get('components') or []
                   if str(r.get('reference') or '') not in ('', 'None', '?')),
                  key=lambda r: r['reference'])
    seen = {}
    findings = []
    for r in rows:
        ref = r['reference']
        seen[ref] = seen.get(ref, 0) + 1
        ident = 'component-' + ref + ('' if seen[ref] == 1 else '#%d' % seen[ref])
        findings.append({'id': ident, 'title': ref, 'kind': 'component_review',
                         'status': 'current', 'severity': 'review', 'references': [ref],
                         'side': r['side'], 'component': r})
    review = {'schema_version': 1, 'domain': 'components',
              'board_sha256': board_blob['board_sha256'],
              'source_review_id': data['source']['review_id'],
              'findings': findings}
    review['review_id'] = review_id(review)
    return ('const COMPONENT_REVIEW = '
            + json.dumps(review, separators=(',', ':'), ensure_ascii=False)
            .replace('</', '<\\/') + ';\n')


def payload(root, prep, source, workflow, checks, findings, missing_inputs, downloads,
            board=None, findings_review=None, views3d=None, kicad_review=None):
    if isinstance(views3d, (list, tuple)):
        views3d = {'views': list(views3d), 'model': None}
    return {
        'schema_version': 1,
        'title': source.get('title') or ('Release review — ' + source['review_id']),
        'eyebrow': 'release review · ' + source['kind'] + ' · ' + source['review_id'],
        'scope': source.get('scope', ''),
        'missing_inputs': list(missing_inputs),
        'workflow': workflow,
        'checks': checks,
        'findings': findings,
        'required_exports': source.get('required_exports', []),
        'previous_choices': None,
        'downloads': downloads_with_href(root, prep, downloads),
        'views3d': views3d or {'views': [], 'model': None},
        'source': {'review_id': source['review_id'], 'kind': source['kind'],
                   'fingerprint': source.get('fingerprint', '')},
        'service': source.get('service', 'review-server'),
        'board': board,
        'findings_review': findings_review,
        'kicad_review': kicad_review,
        'preparation_data': preparation_data(source, workflow, checks, board,
                                             findings_review),
    }


def _kicad_review_panel(doc):
    """The native-launch panel, shown as a plain section (no mode toolbar
    needed to reach it).  A `live_update_paths` False or absent proofs are
    stated in the panel text — the page never promises more than the audit
    measured."""
    data = json.dumps(doc, ensure_ascii=False).replace('<', r'<')
    section = (
        '<section id="kicad-review-panel"><h2>KiCad review</h2>'
        '<p>Open this design in KiCad 10 as an <strong>editable copy</strong> '
        'of the reviewed package. Your workspace is never reset on reopening; '
        'its edits are yours — they are never automatically merged into this '
        'review or the design it binds.</p>'
        '<p><button type="button" id="kicad-open">Open KiCad project</button> '
        '<a href="#downloads">Download the portable project ZIP below</a></p>'
        '<p id="kicad-status" role="status">KiCad opens in a separate window.</p>'
        '<p id="kicad-workspace"></p>'
        '<section id="kicad-readback"><h3>KiCad changes and common-source return</h3>'
        '<p>Save both editors first. Unsaved changes cannot be read. Unmapped or conflicting edits are preserved and block application.</p>'
        '<label>Saved workspace <select id="kicad-workspaces"></select></label>'
        '<p><button type="button" id="kicad-scan" disabled>Read saved changes</button> '
        '<button type="button" id="kicad-prepare" disabled>Prepare and validate</button> '
        '<button type="button" id="kicad-publish" disabled>Apply to common source</button></p>'
        '<p id="kicad-job-status" role="status">Preparation and apply require a matched common source and qualified adapter.</p>'
        '<p id="kicad-readback-summary"></p><div id="kicad-readback-findings"></div><div id="kicad-readback-downloads"></div></section>'

        '<ul><li>Open the schematic and PCB from the KiCad project manager.</li>'
        '<li>F8 (update from schematic) only when the status says the update '
        'identity is verified — an unverified identity can import duplicate '
        'footprints.</li></ul>'
        '<p>Existing findings remain open. This is a review project, not a '
        'manufacturing release.</p></section>')
    style = ('<style>#kicad-review-panel{padding:16px;border:1px solid var(--line-strong);'
             'border-radius:8px;background:var(--panel)}'
             '#kicad-workspace{overflow-wrap:anywhere;user-select:all}'
             '#kicad-readback{border-top:1px solid var(--line-strong);margin-top:20px}'
             '#kicad-readback details{padding:8px;border-bottom:1px solid var(--line-strong)}'
             '#kicad-readback pre{white-space:pre-wrap;max-height:260px;overflow:auto}'
             '#kicad-readback button{margin:4px}#kicad-readback-downloads a{display:inline-block;margin:8px}'
             '#kicad-review-panel{scroll-margin-top:70px}</style>')
    script = '<script>window.KICAD_REVIEW=' + data + ';</script>'
    return style + section + script


BOARD_FRAGMENT_START = '<main id="board-view" hidden>'
BOARD_FRAGMENT_END = '</form></dialog>'
WORKBENCH_NAV_ANCHOR = '<nav id="review-navigation" aria-label="Review sections">'


def board_blob_lines(data):
    """The ``const DATA`` / ``const FINDING_REVIEW`` statements of a board-bound page.

    One shape for every page that hosts the board viewer: the review server
    parses exactly this assignment out of each crawled page to learn the review
    identity, so a second page built from the same data registers the same one.
    Empty when no board is bound.
    """
    board_blob = data.get('board')
    if board_blob is None:
        return ''
    board_json = json.dumps(board_blob, separators=(',', ':'), ensure_ascii=False).replace('</', '<\\/')
    return 'const DATA = ' + board_json + ';\nconst FINDING_REVIEW = ' \
        + (json.dumps(data.get('findings_review'), separators=(',', ':'), ensure_ascii=False).replace('</', '<\\/')
           if data.get('findings_review') else 'null') + ';'


def board_fragment():
    """The board viewer's DOM, sliced out of the owned review template.

    ``<main id="board-view">`` through the ignore dialog: every id the board,
    findings, display-control and 3D modules look up.  Another page that hosts
    the same viewer takes this slice instead of a copy, so the two cannot
    drift; a template that lost either boundary fails loudly.  The ``hidden``
    attribute is dropped -- the caller shows the viewer only when a board is
    bound.
    """
    template = _load('release_review.html')
    if template.count(BOARD_FRAGMENT_START) != 1 or template.count(BOARD_FRAGMENT_END) != 1:
        raise ValueError('Review template lost or duplicated a board fragment boundary')
    body = template.split(BOARD_FRAGMENT_START, 1)[1]
    if BOARD_FRAGMENT_END not in body:
        raise ValueError('Review template board fragment boundaries are out of order')
    body = body.split(BOARD_FRAGMENT_END, 1)[0]
    if '/*__' in body:
        raise ValueError('The board fragment must not contain a template marker')
    return '<main id="board-view">' + body + BOARD_FRAGMENT_END


SCOPE_NOTE_START = '<details id="artwork-notes">'


def scope_note():
    """``(title, text)`` of the board view's scope disclosure, from the owned template.

    The summary line and the note paragraph of ``<details id="artwork-notes">``,
    as markup-free text with its whitespace collapsed.  Another page that hosts
    the board viewer states the same limits by taking them from here, not by
    carrying a second wording; a template that lost the disclosure fails loudly.
    """
    template = _load('release_review.html')
    if template.count(SCOPE_NOTE_START) != 1:
        raise ValueError('Review template lost or duplicated its scope disclosure')
    body = template.split(SCOPE_NOTE_START, 1)[1].split('</details>', 1)[0]
    title = re.search(r'<summary>(.*?)</summary>', body, re.S)
    note = re.search(r'<p class="note">(.*?)</p>', body, re.S)
    if not title or not note or '<' in title.group(1) or '<' in note.group(1):
        raise ValueError('Review template scope disclosure is not a summary and one plain note')
    return tuple(' '.join(html.unescape(part.group(1)).split()) for part in (title, note))


def _with_chat(page):
    """``page`` with the shared agent chat panel, its style and script before the closing body."""
    before, closing, after = page.rpartition('</body>')
    if not closing:
        raise ValueError('Review page has no closing body')
    block = ('<style>' + _load('agent_chat.css') + '\n' + _load('agent_chat_review.css') + '</style>\n'
             + _load('agent_chat.html') + '<script>' + _load('agent_chat.js') + '</script>\n')
    return before + block + closing + after


def write(root, prep, data, alias_names=(), workbench_href=None):
    template = _load('release_review.html')
    if workbench_href:
        # The server serves only pages linked from the entry page, so a
        # workbench page built beside this one needs exactly one anchor here.
        if template.count(WORKBENCH_NAV_ANCHOR) != 1:
            raise ValueError('Review template lost its navigation anchor')
        template = template.replace(
            WORKBENCH_NAV_ANCHOR,
            WORKBENCH_NAV_ANCHOR + '<a href="' + _esc(workbench_href) + '" title="Electronic Product Development Process">EPDP</a>')
    for marker in (MODEL_MARKER, GUARD_MARKER, DOWNLOADS_MARKER, VIEWS3D_MARKER,
                   KICAD_MARKER, BOARD_CSS_MARKER, BOARD_BLOBS_MARKER,
                   BOARD_ASSETS_MARKER, PREP_MARKER, RELEASE_CSS_MARKER,
                   RELEASE_CHECKLIST_MARKER, REVIEW_HEADER_MARKER,
                   COMPONENT_MARKER):
        if template.count(marker) != 1:
            raise ValueError('Review template lost or duplicated a whole-line marker: ' + marker)
    blob = json.dumps(data, separators=(',', ':'), ensure_ascii=False).replace('</', '<\\/')
    kicad_html = _kicad_review_panel(data['kicad_review']) if data.get('kicad_review') else ''
    prep_assets = PREP_ASSET_FILES \
        + (('kicad_review.js','kicad_readback_ui.js') if data.get('kicad_review') else ())
    board_blob = data.get('board')
    blobs_lines = board_blob_lines(data)
    assets_lines = ''
    if board_blob is not None:
        assets_lines = '\n'.join(_load(name) for name in BOARD_ASSET_FILES + COMPONENT_ASSET_FILES)
    # the component surface lives on DATA.components and the registered
    # COMPONENT_REVIEW queue; with no board there is nothing to review
    component_html = COMPONENT_SECTION if board_blob is not None else ''
    css_lines = '\n'.join(_load(name) for name in BOARD_CSS_FILES)
    # The release section always renders: its data is the preparation blob
    # (context/checks/rows), independent of whether a board is bound.
    # the release steps come from the checklist schema, the one list the stored answers are keyed on
    from .checklist import schema as checklist_schema
    prep_data = dict(data.get('preparation_data') or {},
                     release_steps=checklist_schema(data.get('checklist_context'))['steps'])
    prep_blob = json.dumps(prep_data, separators=(',', ':'),
                           ensure_ascii=False).replace('</', '<\\/')
    prep_lines = ('<script type="application/json" id="preparation-data">'
                  + prep_blob + '</script>\n'
                  + '<script>\n'
                  + component_review_const(data, board_blob)
                  + '\n'.join(_load(name) for name in prep_assets)
                  + '\n</script>')
    page = (template
            .replace(MODEL_MARKER, 'D = ' + blob + ';')
            .replace(BOARD_CSS_MARKER, css_lines)
            .replace(BOARD_BLOBS_MARKER, blobs_lines)
            .replace(BOARD_ASSETS_MARKER, assets_lines)
            .replace(DOWNLOADS_MARKER, _downloads_html(data['downloads']))
            .replace(KICAD_MARKER, kicad_html)
            .replace(VIEWS3D_MARKER, _views3d_html(data.get('views3d') or {}, data.get('board')))
            .replace(PREP_MARKER, prep_lines)
            .replace(COMPONENT_MARKER, component_html)
            .replace(RELEASE_CSS_MARKER, _load('release_section.css')
                + '\n' + _load('review_header.css') + '\n' + _load('review_theme.css')
                + '\n' + _load('review_layout.css'))
            .replace(RELEASE_CHECKLIST_MARKER, _load('release_checklist.html'))
            .replace(REVIEW_HEADER_MARKER, _load('review_header.js')))
    for marker in (MODEL_MARKER, BOARD_CSS_MARKER, BOARD_BLOBS_MARKER,
                   BOARD_ASSETS_MARKER, DOWNLOADS_MARKER, VIEWS3D_MARKER,
                   KICAD_MARKER, PREP_MARKER, RELEASE_CSS_MARKER,
                   RELEASE_CHECKLIST_MARKER, REVIEW_HEADER_MARKER,
                   COMPONENT_MARKER):
        if page.count(marker):
            raise ValueError('A template marker survived substitution: ' + marker)
    guard = _load('download_guard.js')
    page = page.replace(GUARD_MARKER, guard)
    if page.count(GUARD_MARKER):
        raise ValueError('Guard marker substituted more than once or not at all')
    if '<iframe' in page.lower():
        raise ValueError('The combined page must never embed another page')
    if data.get('schematic_review'):
        from .schematic import render as render_schematic
        anchor = '<main id="board-view"'
        if anchor not in page:
            raise ValueError('Schematic insertion anchor is missing')
        opening='<div id="design-review">' if board_blob is not None else ''
        page = page.replace(anchor, opening + render_schematic(data['schematic_review']) + anchor, 1)
        if board_blob is not None:
            if page.count('</main>')!=1:raise ValueError('Combined design layout requires one board main element')
            page=page.replace('</main>','</main></div>',1)
        if data.get('schematic_workspace_href'):
            workspace_link = '<p class="schematic-workspace-link"><a href="schematic-review.html">Open dedicated schematic review workspace</a></p>'
            page = page.replace('<section id="schematic-review"', workspace_link + '<section id="schematic-review"', 1)
    if data.get('work_update'):
        from .work_update import render as render_work
        section = render_work(data['work_update'], (data.get('preparation_data') or {}).get('rows', []))
        anchor = '<section id="work-update"'
        if page.count(anchor) != 1:
            raise ValueError('Work-update evidence section contract changed')
        page = page.replace(anchor, section + anchor, 1)
        page = page.replace('href="#work-update"', 'href="#work-outcomes"')
    if data.get('checklist_context'):
        from .checklist import attach as attach_checklist
        page = attach_checklist(page, {'context': data['checklist_context']})
    if data.get('component_selection'):
        from .schematic_workspace import selection_html
        # Earlier occurrences may be HTML export strings inside existing scripts.
        before,closing,after=page.rpartition('</body>')
        if not closing:raise ValueError('Review page has no closing body')
        page=before+selection_html(data['component_selection'])+closing+after
    if workbench_href:
        # the review page of an EPDP project carries the same agent chat as the EPDP page: one
        # panel (agent_chat.html/.js/.css), here as a sidebar on the right edge
        page = _with_chat(page)
    out = prep / 'review.html'
    out.write_text(page, encoding='utf-8')
    for alias in alias_names:
        if alias == 'review.html':
            continue
        stub = ('<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=review.html">'
                '<link rel="canonical" href="review.html"><p><a href="review.html">Open the current review</a></p>')
        (prep / alias).write_text(stub, encoding='utf-8')
    return out

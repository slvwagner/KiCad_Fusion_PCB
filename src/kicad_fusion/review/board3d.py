"""Build the review's interactive board 3D model: derived copy, GLB chain,
views3d record -- all hash-bound, all general (nothing in here knows a
board).

This is the automated producer behind ``kfr review board3d``; its measured
laws live in docs/findings.md ("board 3D") and the adoption rows in
vendor/PROVENANCE.md:

1. BOUND BOARD: the board input of the review contract, verified by sha --
   derived evidence must bind to the board the review serves (a derive from
   some other stage copy fails the delivery check downstream, by design).
2. DERIVE: a copy beside the bound board gets ``(model ...)`` entries
   injected per the model map (mapping footprint family name -> model file
   via ``path`` or ``stock``), then duplicates are removed from Edge.Cuts
   (:func:`kicad_fusion.review.derived3d.dedupe_edge_cuts`: the engine's
   exporter silently exports the outline's bounding rectangle when a cutout
   is drawn both board-level and inside its footprint).  The bound board is
   never edited.
3. EXPORT: ``kicad-cli pcb export glb`` on the derived copy, with the
   solder-mask/silkscreen/pads layers included; tracks, zones and inner
   copper are deliberately out -- the engine's writer emits one node per
   copper polygon and the full-copper export measured 91-152 MB, unusable
   in a browser (copper is inspectable in the 2D board view).
4. FEATURES + OPTIMIZE, on the exported GLB (adopted sibling
   tools): substrate naming + solder-mask bores over measured mounting
   holes (fiducials only when the board carries copper fiducial pads, else
   honestly absent), then the primitive merger for browser size. Keep the
   native right-handed frame: glb z = +pcb y. The 2D view already draws
   KiCad y-down coordinates directly; reflecting Z reverses silkscreen text.
5. RECORD: ``review/views3d.json`` (schema_version 1: board_sha256, engine,
   derived copy, model pins, model, families sidecar, rows, features) and
   the ``views3d`` entry in review-source.json's inputs refreshed, so the
   next ``kfr review refresh`` hash-binds the produced bytes.

Rows: one per placed footprint occurrence (the engine's GLB writer
deduplicates same-named nodes with ``_1``-suffixed names; rows carry the
suffixed keys too, so every instance is addressable by its node name).
Modelled rows carry their glb-space pivots (pin-pair centre / placed model
origin, ``[x/1000, 0, y/1000]`` in the native frame); unmapped placements
are honest ``missing model`` rows with footprint-origin markers, never lookalikes.

The model map (``review/model-map.json`` by default) is DATA, declared per
project; its ``stock`` entries resolve against the KiCad installation's
3dmodels tree.  Rotate/offset/scale are optional, in the engine's own
terms: the file applies the offset's y negated and the rotation
clockwise-positive (measured placement law).
"""

import hashlib
import json
import math
from pathlib import Path

from .. import env
from ..ir.sexpr import Node, Q, children, dumps, parse
from .derived3d import dedupe_edge_cuts
from .glb_features import enhance
from .glb_optimize import optimize

SCHEMA_VERSION = 1


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _reference(fp):
    """The footprint's reference designator, occurrence-suffixed by the caller."""
    for prop in children(fp, 'property'):
        if len(prop) > 2 and str(prop[1]) == 'Reference':
            return str(prop[2])
    return None


def _first_child(node, kinds):
    for c in node:
        try:
            if c[0] in kinds:
                return c
        except (TypeError, IndexError):
            pass
    return None


def load_model_map(root, path=None):
    """footprint family -> (abs model path, rotate, offset, scale).

    ``path`` is project-relative (or absolute); ``stock`` resolves against
    the KiCad installation's share/kicad/3dmodels tree.  A mapping with
    neither key raises: a model the GLB cannot load must refuse, not drop
    the placement silently.
    """
    doc_path = Path(path or (Path(root) / 'review' / 'model-map.json'))
    if not doc_path.is_file():
        return {}
    doc = json.loads(doc_path.read_bytes())
    if doc.get('schema_version') != SCHEMA_VERSION:
        raise ValueError('model map declares no schema_version %d: %s'
                         % (SCHEMA_VERSION, doc_path))
    mapping = {}
    for footprint, spec in sorted(doc['models'].items()):
        if 'path' in spec:
            src = Path(spec['path'])
            if not src.is_absolute():
                src = Path(root) / src
            src = src.resolve()
        elif 'stock' in spec:
            src = (env.kicad_root() / 'share' / 'kicad' / '3dmodels'
                   / spec['stock']).resolve()
        else:
            raise ValueError('model map entry %r carries neither path nor stock'
                             % footprint)
        if not src.is_file():
            raise ValueError('model missing: ' + str(src))
        mapping[footprint] = (str(src), spec.get('rotate', [0, 0, 0]),
                              spec.get('offset', [0, 0, 0]),
                              spec.get('scale', [1, 1, 1]))
    return mapping


def _round_drill(pad):
    """A pad's round drill diameter; 0.0 for an oval or offset drill (no ring cutout matches
    it); None when the pad has no drill."""
    drill = _first_child(pad, ('drill',))
    if drill is None or not drill[1:]:
        return None
    try:
        return float(drill[1]) if len(drill) == 2 else 0.0
    except (TypeError, ValueError):
        return 0.0


def features_from_board(board_path):
    """The display features measured from the board in hand.

    Mounting holes: the drills of a mounting-hole footprint -- one whose
    pads are all drilled and carry at most one pad number (a connector's
    pegs sit among numbered pins and do not qualify) -- each np-thru drill
    and the largest plated drill (a via ring's small drills are not
    holes). Plated holes on a net count as well; there is no size cutoff
    (a fixed 2.0 mm one missed every hole for a smaller screw). At
    their placed board coordinates (the pads' own position in the
    footprint frame, placed by the footprint's at -- measured through the
    placement law's clockwise rotation).  Fiducial copper: pads of
    footprints whose family name marks them ('FID', 'FIDUCIAL',
    case-insensitive), on a copper layer, no drill -- their circles are
    what the sibling's fiducial partition consumes.  Both lists are empty
    when the board has none -- never a guessed set.
    """
    tree = parse(Path(board_path).read_text(encoding='utf-8'))
    holes, fiducials = [], []

    def pad_layers(pad):
        # a pad's (layers "F.Cu" "*.Mask") or (layer "..."); startswith the
        # copper end
        found = []
        for c in pad:
            try:
                if c[0] == 'layer':
                    found.append(str(c[1]))
                elif c[0] == 'layers':
                    found += [str(v) for v in c[1:]]
            except (TypeError, IndexError):
                pass
        return found

    for fp in children(tree, 'footprint'):
        at = _first_child(fp, ('at',))
        if at is None or len(at) < 3:
            continue
        fx, fy = float(at[1]), float(at[2])
        theta = float(at[3]) if len(at) > 3 else 0.0
        name = str(fp[1]) if len(fp) > 1 else ''
        descriptions = [str(p[2]) for p in children(fp, 'property') if p[1] == 'Value']
        is_fid = 'fid' in (name + ' ' + ' '.join(descriptions)).lower()
        pads = children(fp, 'pad')
        drills = [_round_drill(pad) for pad in pads]
        mounting = bool(pads) and all(d is not None for d in drills) and             len({str(pad[1]) for pad in pads if len(pad) > 1 and str(pad[1])}) <= 1
        def npth(pad):
            return len(pad) > 2 and str(pad[2]) == 'np_thru_hole'
        largest = max((d for pad, d in zip(pads, drills) if d and not npth(pad)), default=0.0)
        for pad in pads:
            layers = pad_layers(pad)
            layers = [l for l in layers if l[:4] in ('F.Cu', 'B.Cu')]
            drill = _first_child(pad, ('drill',))
            drill_mm = 0.0
            if drill is not None and drill[1:]:
                try:
                    drill_mm = float(drill[1])
                except (TypeError, ValueError):
                    continue
            # the drill cuts a ring only for the plain numeric form
            # ((drill N)); the oval/offset forms cannot match one
            if drill is not None and len(drill) > 2 and any(
                    not str(v).replace('.', '', 1).replace('-', '', 1).isdigit()
                    for v in drill[1:]):
                continue
            size = _first_child(pad, ('size',))
            pad_at = _first_child(pad, ('at',))
            px, py = (0.0, 0.0)
            if pad_at is not None and len(pad_at) > 2:
                px, py = float(pad_at[1]), float(pad_at[2])
            ax, ay = _rot_cw((px, py), theta)
            ax, ay = fx + ax, fy + ay
            if mounting and drill_mm > 0 and (npth(pad) or drill_mm == largest):
                holes.append({'x_mm': ax, 'z_mm': ay,
                              'diameter_mm': drill_mm})
                continue
            if is_fid and size is not None and len(size) > 2 \
                    and layers and drill_mm == 0:
                fiducials.append({
                    'reference': _reference(fp) or '',
                    'x_mm': ax, 'z_mm': ay,
                    'copper_diameter_mm': min(float(size[1]), float(size[2])),
                    'side': 'top' if layers[0].startswith('F.') else 'bottom'})
    return {'component_references': [], 'fiducials': fiducials,
            'mounting_holes': holes}


def _pad_centroid_fp(fp):
    """Pad centroid in the FOOTPRINT frame -- the pin-pair centre.

    The pivot a wrong-orientation part must turn about, so its pins stay on
    their copper (measured 2026-10-31: the radial stock model's origin sits
    on lead 1 and a model-origin pivot walks its pins up to 5 mm off)."""
    xs, ys = [], []
    for pad in children(fp, 'pad'):
        at = _first_child(pad, ('at',))
        if at is not None and len(at) > 2:
            xs.append(float(at[1]))
            ys.append(float(at[2]))
    if not xs:
        return None
    return (sum(xs) / len(xs), sum(ys) / len(ys))


def _rot_cw(v, theta_deg):
    """Rotate an fp-frame vector into board coordinates; the footprint
    (at x y THETA) reads clockwise-positive (placement law)."""
    t = math.radians(theta_deg)
    return (v[0] * math.cos(t) + v[1] * math.sin(t),
            -v[0] * math.sin(t) + v[1] * math.cos(t))


def derive(board_path, mapping, derived_path):
    """Write the derived copy (models injected, outline deduped); return
    (families, board_pivots, board_origins, covered, total).

    ``board_pivots``/``board_origins`` are the placed pin-pair centre and
    model origin in board mm, list-per-reference (top-face footprints only;
    bottom faces mirror the frame -- measured 2026-10-31 -- and stay
    uncomputed rather than guessed; the viewer falls back and says so).
    """
    tree = parse(Path(board_path).read_text(encoding='utf-8'))
    placed = 0
    covered = set()
    families = {}
    board_pivots, board_origins = {}, {}
    occurrences = {}
    for fp in children(tree, 'footprint'):
        existing_model = _first_child(fp, ('model',))
        name = str(fp[1]) if len(fp) > 1 else ''
        spec = mapping.get('@'+str(_reference(fp)), mapping.get(name))
        if spec is None:
            continue
        path, rot, off, scl = spec
        model = Node(['model', Q(Path(path).as_posix()),
                      Node(['offset', Node(['xyz', *off])]),
                      Node(['scale', Node(['xyz', *scl])]),
                      Node(['rotate', Node(['xyz', *rot])])])
        if existing_model is None:
            fp.append(model)
        else:
            existing_model[1] = Q(Path(path).as_posix())
        covered.add(name)
        placed += 1
        ref = _reference(fp)
        if not ref:
            continue
        families[ref] = name
        side = 'T'
        for lay in children(fp, 'layer'):
            if len(lay) > 1 and str(lay[1]).startswith('B.'):
                side = 'B'
        at = _first_child(fp, ('at',))
        if at is None or len(at) < 3 or _pad_centroid_fp(fp) is None:
            continue
        theta = float(at[3]) if len(at) > 3 else 0.0
        fx, fy = float(at[1]), float(at[2])
        cen = _pad_centroid_fp(fp)
        if side == 'T':
            # top: pad centroid and the engine-applied offset (the file's
            # (ox, oy, oz) lands as (ox, -oy, oz) -- measured y-negation)
            loc_p, loc_o = cen, (off[0], -off[1])
        else:
            # bottom (both laws measured against the GLB's own node
            # positions): the fp frame mirrors about its x axis, and the
            # engine inserts Rx(pi) between footprint rotation and offset,
            # so the offset enters as (-ox, +oy).
            loc_p, loc_o = (cen[0], -cen[1]), (-off[0], off[1])
        if side == 'B':
            continue
        px, py = _rot_cw(loc_p, theta)
        ox, oy = _rot_cw(loc_o, theta)
        pivot = [round(fx + px, 4), round(fy + py, 4)]
        origin = [round(fx + ox, 4), round(fy + oy, 4)]
        occurrences[ref] = occurrences.get(ref, 0) + 1
        board_pivots.setdefault(ref, []).append(pivot)
        board_origins.setdefault(ref, []).append(origin)
        if occurrences[ref] > 1:
            key = '%s_%d' % (ref, occurrences[ref] - 1)
            families[key] = name
            board_pivots[key] = [pivot]
            board_origins[key] = [origin]
    drops = dedupe_edge_cuts(tree)
    derived = Path(derived_path)
    derived.write_text(dumps(tree), encoding='utf-8')
    return families, board_pivots, board_origins, {'placed': placed,
                                                   'covered': len(covered),
                                                   'total': len(children(tree, 'footprint')),
                                                   'outline_duplicates_removed': drops}


def export_model(derived_path, out_path):
    """kicad-cli GLB export of the derived copy: body + mask + silk + pads."""
    argv = [str(env.kicad_cli()), 'pcb', 'export', 'glb', '--force',
            '--include-soldermask', '--include-silkscreen', '--include-pads',
            '-o', str(out_path), str(derived_path)]
    run = env.run_hidden(argv, timeout=900)
    if run.returncode != 0 or not Path(out_path).is_file():
        raise ValueError('GLB export failed (exit %d): %s'
                         % (run.returncode, (run.stderr or run.stdout).strip()[:400]))


def to_glb(pair):
    """Board-mm [x, y] -> native KiCad GLB metres [x, 0, y]."""
    return [round(pair[0] / 1000.0, 6), 0.0, round(pair[1] / 1000.0, 6)]


def build(root, board_path=None, model_map_path=None, source_name='review-source.json'):
    """Run the whole chain for a review project; return the record.

    Reads the bound board from the review contract when ``board_path`` is
    not given; writes review/views3d.json (+ the families sidecar, model
    pins file and the finalized GLB beside it) and re-pins the 'views3d'
    input in the review contract.
    """
    root = Path(root).resolve()
    source_path = root / source_name
    if not source_path.is_file():
        raise ValueError('no review contract at ' + str(source_path))
    source = json.loads(source_path.read_bytes())
    inputs = source.get('inputs') or {}
    if board_path is not None:
        # an override is still contract-checked where the contract pins a board
        rec = inputs.get('board')
        if rec and sha(board_path) != rec.get('sha256'):
            raise ValueError('board override moved against the contract: '
                             + str(rec['path']))
    if board_path is None:
        rec = inputs.get('board')
        if not rec:
            raise ValueError('review contract declares no board input')
        board_path = root / rec['path']
        if sha(board_path) != rec.get('sha256'):
            raise ValueError('board input moved: ' + rec['path'])
    board_path = Path(board_path).resolve()
    board_sha = sha(board_path)

    mapping = load_model_map(root, model_map_path)
    # Portable projects already carry their own assignments. Resolve and pin
    # those actual models rather than reporting them missing or reinjecting them.
    assigned_tree = parse(Path(board_path).read_text(encoding='utf-8'))
    for fp in children(assigned_tree, 'footprint'):
        assigned = children(fp, 'model')
        if not assigned:
            continue
        if len(assigned) != 1:
            raise ValueError('Multi-model footprint needs explicit review support')
        node = assigned[0]
        model_path = Path(str(node[1]).replace('${KIPRJMOD}', str(Path(board_path).parent)))
        if not model_path.is_absolute(): model_path = Path(board_path).parent / model_path
        model_path = model_path.resolve()
        if not model_path.is_file(): raise ValueError('Assigned model is missing: ' + str(model_path))
        def vector(tag, default):
            item = _first_child(node, (tag,))
            xyz = _first_child(item, ('xyz',)) if item is not None else None
            return list(map(float, xyz[1:])) if xyz is not None else default
        mapping['@'+str(_reference(fp))] = (model_path, vector('rotate',[0,0,0]),
                               vector('offset',[0,0,0]), vector('scale',[1,1,1]))
    review = root / 'review'
    review.mkdir(parents=True, exist_ok=True)
    derived = review / 'derived-3d.kicad_pcb'
    families, pivots, origins, counts = derive(board_path, mapping, derived)
    derived_sha = sha(derived)

    # hash-pin every model byte the derived board consumes
    pins = {fp: sha(spec[0]) for fp, spec in sorted(mapping.items())}
    pins_path = review / '.models3d-pins.json'
    pins_path.write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n',
                         encoding='utf-8')

    export_model(derived, review / 'board3d.glb')

    # rows: every placed footprint occurrence, modelled or honest-missing
    family_of = families
    value_of = {}
    placements = []
    tree = parse(board_path.read_text(encoding='utf-8'))
    occ = {}
    for fp in children(tree, 'footprint'):
        ref = _reference(fp)
        if not ref:
            continue
        occ[ref] = occ.get(ref, 0) + 1
        key = ref if occ[ref] == 1 else '%s_%d' % (ref, occ[ref] - 1)
        at = _first_child(fp, ('at',))
        layer = _first_child(fp, ('layer',))
        for prop in children(fp, 'property'):
            if len(prop) > 2 and str(prop[1]) == 'Value' and key == ref:
                value_of.setdefault(ref, str(prop[2]))
        side = 'B' if layer is not None and str(layer[1]).startswith('B.') else 'top'
        name = str(fp[1]) if len(fp) > 1 else ''
        modelled = '@'+str(ref) in mapping or name in mapping
        fam = family_of.get(key)
        pl = pivots.get(key)
        ol = origins.get(key)
        placements.append({
            'reference': key, 'family': name, 'value': value_of.get(ref, ''),
            'side': side, 'status': 'modelled' if modelled else 'missing model',
            'quality': 'assigned model (hash-pinned; qualification separate)' if modelled else '',
            'contact_screen': '', 'position': [round(float(at[1]), 4),
                                               round(float(at[2]), 4)],
            'rotation': float(at[3]) if len(at) > 3 else 0.0,
            'fusion_rotation': None, 'rotation_error_deg': None,
            'pads_pivot_glb': to_glb(pl[0]) if pl else [],
            'footprint_pivot_glb': to_glb(ol[0]) if ol else to_glb([float(at[1]),float(at[2])]),
            'feature_kind': '',
        })

    model = review / 'board3d.glb'
    # finalize on the exported GLB: substrate naming + mask bores over the
    # measured mounting holes (instances stay untouched), the primitive
    # merger, retaining native handedness. The enhance step needs the modelled
    # placement keys so it leaves every instance node alone.
    features = features_from_board(board_path)
    features['component_references'] = [p['reference'] for p in placements
                                        if p['status'] == 'modelled']
    raw = review / 'board3d-features-raw.glb'
    proof = enhance(model, raw, features)
    op = optimize(raw, model)
    model_sha = sha(model)
    if model_sha != op['output_sha256']:
        raise ValueError('Final model differs from the geometry-preserving optimization')
    fam_doc = {'schema_version': SCHEMA_VERSION, 'model_sha256': model_sha,
               'families': families, 'board_pivots': pivots,
               'board_origins': origins,
               'note': "reference designator -> model-map family, for kin-aware "
                       "3D rotation; board_pivots = pin-pair centre / "
                       "board_origins = placed model origin, board mm, top-face "
                       "footprints; matches the model record's sha256"}
    fam_path = review / 'board3d-families.json'
    fam_path.write_text(json.dumps(fam_doc, indent=2, ensure_ascii=False) + '\n',
                        encoding='utf-8')
    record = {
        'schema_version': SCHEMA_VERSION,
        'board_sha256': board_sha,
        'coordinate_frame': 'kicad-native-y-up; x=pcb.x, z=pcb.y; metres',
        'engine': env.kicad_version(),
        'coverage': {
            'placements_with_model': counts['placed'],
            'placements_total': counts['total'],
            'footprints_mapped': counts['covered'],
            'outline_duplicates_removed': len(counts['outline_duplicates_removed']),
            'unbodied': 'footprints without a mapped exact model render flat, '
                        'never with lookalikes',
        },
        'derived_board': {
            'path': derived.relative_to(root).as_posix(), 'sha256': derived_sha,
            'note': 'export-only copy with model references injected and duplicate '
                    'Edge.Cuts shapes removed; the bound board is untouched'},
        'model_pins': pins_path.name,
        'model': {
            'path': model.relative_to(root).as_posix(), 'sha256': model_sha,
            'note': 'Native KiCad GLB frame, with display features and geometry-preserving optimization; no reflection'},
        'families': {
            'path': fam_path.relative_to(root).as_posix(), 'sha256': sha(fam_path),
            'note': 'reference -> family, lets the viewer rotate every instance '
                    'of a model from one selection'},
        'rows': placements,
        'features': {
            'substrate': proof.get('substrate_topology'),
            'mounting_holes': features['mounting_holes'],
            'fiducials': ('measured from copper fiducial pads; none found' if not features['fiducials'] else features['fiducials']),
            'mask_removed_mm2': proof.get('mask_removed_mm2'),
            'optimized': op.get('after'),
            'mirrored_accessors': 0,
            'native_frame_preserved': True,
        },
        'views': [],
    }
    record_path = review / 'views3d.json'
    if record_path.is_file():
        old = json.loads(record_path.read_bytes())
        if old.get('board_sha256') == board_sha:
            record['views'] = old.get('views', [])
    record_path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + '\n',
                           encoding='utf-8')
    source['inputs']['views3d'] = {
        'path': record_path.relative_to(root).as_posix(), 'sha256': sha(record_path)}
    if source.get('missing_inputs'):
        # rebuilt for this board: no longer missing
        source['missing_inputs'] = [m for m in source['missing_inputs'] if not str(m).startswith('views3d: ')]
    policy_rec = source.get('policy') or {}
    policy_path = root / policy_rec['path'] if policy_rec.get('path') else None
    if policy_path is not None and policy_path.is_file() and sha(policy_path) == policy_rec.get('sha256'):
        policy = json.loads(policy_path.read_bytes())
        if policy.get('page', {}).get('views3d_role') != 'views3d':
            # the page shows the views only through this role; a board change may have
            # set it aside together with the stale views
            policy.setdefault('page', {})['views3d_role'] = 'views3d'
            policy_path.write_text(json.dumps(policy, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
            source['policy'] = {'path': policy_rec['path'], 'sha256': sha(policy_path)}
    source_path.write_text(json.dumps(source, indent=2, ensure_ascii=False) + '\n',
                           encoding='utf-8')
    return record

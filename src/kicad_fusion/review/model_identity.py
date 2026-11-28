"""Per-part 3D model bindings across KiCad and Fusion, with an explicit equivalence status.

KiCad and Fusion can describe different mechanical assemblies while every electronics check
passes (3D-5): KiCad places a STEP/WRL file with an offset, rotation and scale; Fusion links a
3D package by URN. This module states, per reference, what each side binds:

- ``kicad``: the model file (as the board names it), its sha256 when the file is inside the
  project, and the transform;
- ``fusion``: the element's ``package3d_urn`` (or ``None``);
- ``status``: ``both`` / ``kicad_only`` / ``fusion_only`` / ``none``;
- ``equivalence``: always ``not_verified`` here -- nothing in this repository compares the two
  assembled geometries yet, so a binding on both sides is not a proof that they agree.

``closure`` checks the KiCad side of a project on its own: every model the board names inside
the project exists, and every model outside it is named (a revision cannot carry those).
"""
import hashlib
from pathlib import Path

from ..ir.sexpr import children, parse
from .kicad_package import _project_relative, external_models, project_models
from .model_links import _model_signature, _reference


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def kicad_models(board_path):
    """``{reference: [ {file, offset, scale, rotate, sha256|None} ]}`` from a KiCad board."""
    board_path = Path(board_path)
    project = board_path.parent
    out = {}
    for fp in children(parse(board_path.read_text(encoding='utf-8-sig')), 'footprint'):
        rows = []
        for model in children(fp, 'model'):
            name, offset, scale, rotate = _model_signature(model)
            local = _project_relative(project, name)
            path = (project / local) if local else None
            rows.append(dict(file=name, offset=list(offset), scale=list(scale), rotate=list(rotate),
                             sha256=_sha(path) if path is not None and path.is_file() else None))
        out[_reference(fp)] = rows
    return out


def bindings(board_path, fusion_board):
    """Per-reference model bindings of a KiCad board and a Fusion board document (eagle root)."""
    kicad = kicad_models(board_path)
    fusion = {e.get('name'): e.get('package3d_urn') for e in fusion_board.findall('drawing/board/elements/element')}
    rows = {}
    for ref in sorted(set(kicad) | set(fusion)):
        k, f = kicad.get(ref) or [], fusion.get(ref)
        status = 'both' if k and f else 'kicad_only' if k else 'fusion_only' if f else 'none'
        rows[ref] = dict(kicad=k, fusion=f, status=status, equivalence='not_verified')
    return rows


def closure(board_path):
    """``{missing: [...], external: [...], complete: bool}`` for a board's KiCad models."""
    board_path = Path(board_path)
    project = board_path.parent
    missing = [rel for rel in project_models(project, [board_path]) if not (project / rel).is_file()]
    external = external_models(project, [board_path])
    return dict(missing=missing, external=external, complete=not missing and not external)

"""Write a project's checked 3D model assignments into its board, so KiCad shows them too.

The review page draws bodies from the project's model map (``review/model-map.json``:
per reference ``@REF`` or per footprint name, a STEP file with its sha256 and the saved
``(model ...)`` offset / rotate / scale; ``model_status.model_key`` is the one lookup both
the page and this linker use). KiCad itself only shows a body when the footprint on the
board names a file. A board imported from EAGLE/Fusion names none, so the page shows
models that KiCad does not.

``link`` copies each mapped STEP into ``<project>/models/`` (hash-checked) and writes
``(model "${KIPRJMOD}/models/<file>" (offset) (scale) (rotate))`` into the footprint of
that reference, replacing any model it had. It reports what it linked, what the map
names that the board does not have, and which board parts have no model. It never
invents a model and never changes a transform: the values are the map's own, which the
model fit check (``verify.model_fit``) has examined.

    python -m kicad_fusion.review.model_links BOARD --map MODEL_MAP --root ROOT

Exit codes: 0 every board part with a mapped model is linked, 2 bad input or a model
file whose hash does not match the map.
"""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

from ..ir.sexpr import Node, Q, children, dumps, parse
from .model_status import model_key


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _reference(fp):
    return next((str(p[2]) for p in children(fp, 'property') if p[1] == 'Reference'), '')


def _model_signature(node):
    """(file, offset, scale, rotate) of a ``(model ...)`` node, numbers normalised."""
    def xyz(tag, default):
        part = next((c for c in children(node, tag)), None)
        values = next((c for c in children(part, 'xyz')), None) if part is not None else None
        return tuple(round(float(v), 6) for v in (values[1:4] if values is not None else default))
    return (str(node[1]), xyz('offset', (0, 0, 0)), xyz('scale', (1, 1, 1)), xyz('rotate', (0, 0, 0)))


def link(board_path, model_map, root, keep_edits=False):
    """Link the mapped models into ``board_path`` in place; return the report.

    ``keep_edits``: the board is an owner's saved board (a read-back). A footprint whose models
    differ from what the map would write keeps them and is listed under ``conflicts``; the
    caller decides (an edit is never overwritten with the map's older entry)."""
    board_path, root = Path(board_path), Path(root).resolve()
    mapping = json.loads(Path(model_map).read_bytes())
    models = mapping.get('models') or {}
    tree = parse(board_path.read_text(encoding='utf-8-sig'))
    folder = board_path.parent / 'models'
    linked, without, conflicts = [], [], []
    present = set()
    used = set()
    for fp in children(tree, 'footprint'):
        ref = _reference(fp)
        present.add(ref)
        # the same lookup the review page uses: @REF first, then the footprint-level entry
        key = model_key(models, ref, str(fp[1]) if len(fp) > 1 else '')
        if key is None:
            without.append(ref)
            continue
        used.add(key)
        spec = models[key]
        source = (root / spec['path']).resolve()
        source.relative_to(root)
        if _sha(source) != spec['sha256']:
            raise ValueError('Model file does not match its map entry: ' + ref)
        if spec.get('footprint') and spec['footprint'] != str(fp[1]).split(':')[-1]:
            raise ValueError(f'Model map footprint {spec["footprint"]} differs from the board for {ref}')
        folder.mkdir(exist_ok=True)
        target = folder / (spec['sha256'][:16] + source.suffix.lower())
        if not target.exists():
            shutil.copyfile(source, target)
        if _sha(target) != spec['sha256']:
            raise ValueError('Model changed during copy: ' + ref)
        wanted = Node(['model', Q('${KIPRJMOD}/models/' + target.name),
                       Node(['offset', Node(['xyz', *map(str, spec.get('offset', [0, 0, 0]))])]),
                       Node(['scale', Node(['xyz', *map(str, spec.get('scale', [1, 1, 1]))])]),
                       Node(['rotate', Node(['xyz', *map(str, spec.get('rotate', [0, 0, 0]))])])])
        existing = list(children(fp, 'model'))
        if keep_edits and existing and [_model_signature(m) for m in existing] != [_model_signature(wanted)]:
            conflicts.append(dict(reference=ref, map_key=key, board=[_model_signature(m)[0] for m in existing]))
            continue
        for old in existing:
            fp.remove(old)
        fp.append(wanted)
        linked.append(dict(reference=ref, file='models/' + target.name, sha256=spec['sha256'], map_key=key))
    board_path.write_text(dumps(tree) + '\n', encoding='utf-8')
    return dict(linked=linked, board_parts_without_model=sorted(r for r in without if r),
                mapped_but_not_on_board=sorted(k[1:] for k in models if k.startswith('@') and k[1:] not in present),
                footprint_entries_unused=sorted(k for k in models if not k.startswith('@') and k not in used),
                missing_in_map=mapping.get('missing_models', []), conflicts=conflicts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('board'); parser.add_argument('--map', required=True); parser.add_argument('--root', required=True)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(link(args.board, args.map, args.root), indent=2))
        return 0
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())

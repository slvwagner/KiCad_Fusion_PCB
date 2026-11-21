"""Measure where the 3D export puts the board faces and every placed model.

The review's 3D model is the engine's own export of the board file
(``review.board3d``), so the height of the bottom face, and of every part
mounted on it, is whatever the engine derives from the thickness that board
file declares.  Nothing in this package may put a part at a height of its own:
this module is the instrument that shows it, by exporting a board and reading
the heights back out of the exported bytes.

It measures, it does not place.  ``measure`` exports one board and returns the
up-axis extent of the board body, the outermost board surfaces, and the model
origin and body extent of each placed reference; ``compare`` sets two such
measurements side by side, which is how a thickness change is shown before it
is applied to a project.  The engine frame is y-up, in metres; every figure
here is millimetres along that axis.

What it judges, and how it can fail.  A board states its thickness in up to two
places: ``(general (thickness ...))`` and the sum of a detailed stack.  The
engine follows the stack, so a body compared only with "what the engine uses"
agrees by construction and proves nothing.  Two judgements are made instead
(``judge``), and either is a finding:

- ``declaration_inconsistent`` -- the board states two thicknesses.  Both
  numbers are reported, with the body each would give and which of them the
  measured body follows.  The export is then following a value that a reader
  of the general thickness does not see.
- ``body_not_as_declared`` -- the measured body is not the declared thickness
  less the outer copper and mask; both lengths and their difference are given.

CLI: ``python -m kicad_fusion.review.thickness3d <board.kicad_pcb> --out <new
directory> [--compare <other.kicad_pcb>] [--root <review project> [--model-map
<json>]]``.  Exit 0 when every board measured states one thickness and its
exported body follows it; 5 when a board states two or its body does not
follow; 6 when a board declares no thickness; 2 on a tooling failure.
"""

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

from .. import board_thickness
from ..ir.sexpr import children, parse
from . import board3d
from .glb_optimize import arrays, read

EXIT_OK, EXIT_FINDINGS, EXIT_NOT_VERIFIED, EXIT_TOOLING = 0, 5, 6, 2

# The exported body is everything between the two outer copper layers, so it is
# thinner than the declared thickness by the outer copper and mask the engine
# stacks around it.  That allowance is read from the engine's own stack for the
# board in hand (``board_thickness.engine_outer_allowance_mm``), never assumed
# here; this is only the float noise of a single-precision GLB.
_GLB_NOISE_MM = 0.002


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _identity():
    return [1., 0, 0, 0, 0, 1., 0, 0, 0, 0, 1., 0, 0, 0, 0, 1.]


def _multiply(a, b):
    return [sum(a[k * 4 + r] * b[c * 4 + k] for k in range(4))
            for c in range(4) for r in range(4)]


def _quaternion_matrix(q):
    x, y, z, w = q
    return [1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w), 0,
            2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w), 0,
            2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y), 0,
            0, 0, 0, 1.]


def _node_matrix(node):
    """A node's local transform, column-major, from either glTF spelling."""
    if 'matrix' in node:
        return list(node['matrix'])
    matrix = _quaternion_matrix(node.get('rotation', [0, 0, 0, 1]))
    scale = node.get('scale', [1, 1, 1])
    for column in range(3):
        for row in range(3):
            matrix[column * 4 + row] *= scale[column]
    matrix[12:15] = node.get('translation', [0, 0, 0])
    return matrix


def node_heights(glb_path):
    """Every child of the exported root: its origin and its vertices' up extent.

    Vertices are read from the buffer and carried through every nested
    transform; an accessor's declared min/max is not trusted, because a part
    mounted on the bottom face is rotated and its local bounds say nothing
    about where it ended up.
    """
    doc, data = read(glb_path)
    points = {}

    def vertices(accessor):
        if accessor not in points:
            meta, raw = arrays(doc, data, accessor)
            if meta['type'] != 'VEC3' or meta['componentType'] != 5126:
                raise ValueError('unexpected vertex format in the exported model')
            points[accessor] = list(struct.iter_unpack('<fff', raw))
        return points[accessor]

    def extent(index, parent, found):
        node = doc['nodes'][index]
        matrix = _multiply(parent, _node_matrix(node))
        if 'mesh' in node:
            for primitive in doc['meshes'][node['mesh']]['primitives']:
                for p in vertices(primitive['attributes']['POSITION']):
                    up = matrix[1] * p[0] + matrix[5] * p[1] + matrix[9] * p[2] + matrix[13]
                    found[0] = min(found[0], up)
                    found[1] = max(found[1], up)
                material = doc['materials'][primitive['material']] \
                    if 'material' in primitive else {}
                found[2].add(float(material.get('pbrMetallicRoughness', {})
                                   .get('metallicFactor', 1)))
        for child_index in node.get('children', []):
            extent(child_index, matrix, found)

    rows = []
    for root_index in doc['scenes'][doc.get('scene', 0)]['nodes']:
        root = doc['nodes'][root_index]
        base = _node_matrix(root)
        for index in root.get('children', []):
            node = doc['nodes'][index]
            found = [float('inf'), float('-inf'), set()]
            extent(index, base, found)
            origin = _multiply(base, _node_matrix(node))
            rows.append({
                'name': node.get('name', ''),
                'origin_up_mm': round(origin[13] * 1000, 4),
                'up_mm': None if found[0] == float('inf') else
                [round(found[0] * 1000, 4), round(found[1] * 1000, 4)],
                'metallic': sorted(found[2]),
            })
    return rows


def _sides(board_path):
    """reference (occurrence-suffixed like the engine's node names) -> side."""
    sides, seen = {}, {}
    for fp in children(parse(Path(board_path).read_text(encoding='utf-8-sig')), 'footprint'):
        ref = board3d._reference(fp)
        if not ref:
            continue
        seen[ref] = seen.get(ref, 0) + 1
        key = ref if seen[ref] == 1 else '%s_%d' % (ref, seen[ref] - 1)
        layer = board3d._first_child(fp, ('layer',))
        sides[key] = 'bottom' if layer is not None and str(layer[1]).startswith('B.') else 'top'
    return sides


def measure(board_path, out_dir, mapping=None):
    """Export ``board_path`` through the engine and read the heights back.

    ``mapping`` is a model map as :func:`review.board3d.load_model_map` returns
    it; with one, the copy the engine exports has the models injected, exactly
    as the review's own 3D build does.

    The engine is never run on the board in place: it leaves files of its own
    beside whatever it opens, and a board under measurement may live in a
    project that must not be written.  The export always runs on a copy in
    ``out_dir``; without a mapping that copy differs from the board only in its
    project-relative model paths, which are pointed back at the board's folder
    so the copy still finds them.
    """
    board_path = Path(board_path).resolve()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    board_pin = _sha(board_path)
    declared = board_thickness.read(board_path)
    exported = out_dir / (board_path.stem + '.measured.kicad_pcb')
    if exported.resolve() == board_path:
        raise ValueError('the measurement directory must not be the board\'s own')
    if mapping:
        board3d.derive(board_path, mapping, exported)
    else:
        text = board_path.read_text(encoding='utf-8-sig')
        exported.write_text(text.replace('"${KIPRJMOD}/', '"%s/' % board_path.parent.as_posix()),
                            encoding='utf-8')
    if board_thickness.read(exported) != declared:
        raise ValueError('the measured copy does not declare the board\'s thickness')
    glb = out_dir / (board_path.stem + '.glb')
    board3d.export_model(exported, glb)
    if _sha(board_path) != board_pin:
        raise ValueError('board changed during the 3D measurement')

    sides = _sides(board_path)
    rows = node_heights(glb)
    surfaces = [r for r in rows if r['name'] not in sides and r['up_mm']]
    # The board body is the tallest non-metal surface the export contains.  The
    # tallest, not "taller than some figure": a thin board is still a board.
    bodies = sorted((r for r in surfaces if r['metallic'] and max(r['metallic']) < 0.1),
                    key=lambda r: r['up_mm'][1] - r['up_mm'][0], reverse=True)
    if not bodies:
        raise ValueError('the exported model carries no board body')
    body = bodies[0]
    placements = [{'reference': r['name'], 'side': sides[r['name']],
                   'origin_up_mm': r['origin_up_mm'], 'body_up_mm': r['up_mm']}
                  for r in rows if r['name'] in sides]
    body_thickness = round(body['up_mm'][1] - body['up_mm'][0], 4)
    verdict = judge(declared, body_thickness)
    allowance, expected = verdict['outer_allowance_mm'], verdict['expected_thickness_mm']
    result = {
        'board': str(board_path), 'board_sha256': board_pin,
        'declared': declared, 'model_sha256': _sha(glb), 'model': str(glb),
        'frame': 'engine export, y up; millimetres along the up axis',
        'body': {'name': body['name'], 'bottom_up_mm': body['up_mm'][0],
                 'top_up_mm': body['up_mm'][1], 'thickness_mm': body_thickness,
                 'expected_thickness_mm': expected,
                 'outer_allowance_mm': allowance},
        'outermost': {
            'bottom_up_mm': min(r['up_mm'][0] for r in surfaces),
            'top_up_mm': max(r['up_mm'][1] for r in surfaces)},
        'placements': sorted(placements, key=lambda p: p['reference']),
        'surfaces': [{'name': r['name'], 'up_mm': r['up_mm']} for r in surfaces],
    }
    result['findings'] = verdict['findings']
    result['status'] = verdict['status']
    return result


def _follows(measured, expected):
    return expected is not None and abs(measured - expected) <= _GLB_NOISE_MM


def judge(declared, body_thickness):
    """What a measured body says about the thickness a board declares.

    ``declared`` is the report of ``board_thickness.read``; ``body_thickness`` is
    the measured up-extent of the exported board body, in millimetres.  Returns
    the expected body, the outer allowance, the findings and the status:
    ``findings`` when the board declares two thicknesses or the body is not the
    declared thickness less its outer copper and mask, ``not_verified`` when
    the board declares nothing to hold the body against, ``passed`` otherwise.

    Pure arithmetic on purpose: the judgement is exercised without the engine,
    and the engine tests then show that the engine really produces these bodies.
    """
    allowance = board_thickness.engine_outer_allowance_mm(declared)
    effective, general = declared['effective_mm'], declared['general_mm']
    stack = declared['stackup']['sum_mm'] if declared['stackup'] else None

    def body_for(thickness):
        return None if thickness is None or allowance is None \
            else round(thickness - allowance, 4)

    expected = body_for(effective)
    findings = []
    if declared['consistent'] is False:
        by_general, by_stack = body_for(general), body_for(stack)
        follows = 'stack' if _follows(body_thickness, by_stack) else (
            'general' if _follows(body_thickness, by_general) else 'neither')
        findings.append({
            'kind': 'declaration_inconsistent',
            'general_mm': general, 'stack_sum_mm': stack,
            'difference_mm': round(general - stack, 6),
            'body_mm': body_thickness,
            'body_if_general_mm': by_general, 'body_if_stack_mm': by_stack,
            'body_follows': follows,
            'message': 'the board states a general thickness of %s mm and a stack that '
                       'sums to %s mm; the exported body is %s mm and follows %s'
                       % (board_thickness.format_mm(general),
                          board_thickness.format_mm(stack),
                          board_thickness.format_mm(body_thickness),
                          'neither' if follows == 'neither' else 'the ' + follows)})
    if expected is not None and not _follows(body_thickness, expected):
        findings.append({
            'kind': 'body_not_as_declared',
            'declared_mm': effective, 'outer_allowance_mm': allowance,
            'expected_body_mm': expected, 'body_mm': body_thickness,
            'difference_mm': round(body_thickness - expected, 4),
            'message': 'the exported body is %s mm; the declared %s mm less %s mm of '
                       'outer copper and mask is %s mm'
                       % (board_thickness.format_mm(body_thickness),
                          board_thickness.format_mm(effective),
                          board_thickness.format_mm(allowance),
                          board_thickness.format_mm(expected))})
    status = 'findings' if findings else ('not_verified' if expected is None else 'passed')
    return {'expected_thickness_mm': expected, 'outer_allowance_mm': allowance,
            'findings': findings, 'status': status}


def _origins(measurement, side):
    return sorted({p['origin_up_mm'] for p in measurement['placements'] if p['side'] == side})


def compare(first, second):
    """Two measurements side by side: what moved, and by how much."""
    def delta(a, b):
        return None if a is None or b is None else round(b - a, 4)

    def summary(m):
        return {'board_sha256': m['board_sha256'],
                'declared_thickness_mm': m['declared']['general_mm'],
                # what the engine works from: the stack sum when there is a stack
                'effective_thickness_mm': m['declared'].get('effective_mm'),
                'body_bottom_up_mm': m['body']['bottom_up_mm'],
                'body_top_up_mm': m['body']['top_up_mm'],
                'body_thickness_mm': m['body']['thickness_mm'],
                'outermost_bottom_up_mm': m['outermost']['bottom_up_mm'],
                'outermost_top_up_mm': m['outermost']['top_up_mm'],
                'top_model_origins_up_mm': _origins(m, 'top'),
                'bottom_model_origins_up_mm': _origins(m, 'bottom')}

    a, b = summary(first), summary(second)
    moved = []
    by_ref = {p['reference']: p for p in second['placements']}
    for p in first['placements']:
        q = by_ref.get(p['reference'])
        if q is None:
            continue
        moved.append({'reference': p['reference'], 'side': p['side'],
                      'origin_up_mm': [p['origin_up_mm'], q['origin_up_mm']],
                      'origin_delta_mm': delta(p['origin_up_mm'], q['origin_up_mm']),
                      'body_up_mm': [p['body_up_mm'], q['body_up_mm']]})
    return {'first': a, 'second': b,
            'delta': {key: delta(a[key], b[key]) for key in a
                      if key.endswith('_mm') and not isinstance(a[key], list)},
            'placements': moved}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('board', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--compare', type=Path)
    parser.add_argument('--root', type=Path)
    parser.add_argument('--model-map', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.out.exists():
            raise ValueError('the measurement output directory must be new')
        mapping = board3d.load_model_map(args.root, args.model_map) if args.root else None
        first = measure(args.board, args.out / 'first', mapping)
        report = {'schema_version': 1, 'first': first}
        measured = [first]
        if args.compare:
            second = measure(args.compare, args.out / 'second', mapping)
            report['second'] = second
            report['comparison'] = compare(first, second)
            measured.append(second)
        (args.out / 'thickness3d.json').write_text(
            json.dumps(report, indent=2) + '\n', encoding='utf-8')
    except (ValueError, OSError, KeyError, AssertionError, RuntimeError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING
    shown = report.get('comparison') or {
        'declared_thickness_mm': first['declared']['general_mm'],
        'effective_thickness_mm': first['declared']['effective_mm'],
        'body': first['body'], 'outermost': first['outermost']}
    print(json.dumps(dict(shown, status=[m['status'] for m in measured],
                          findings=[m['findings'] for m in measured]), indent=2))
    statuses = {m['status'] for m in measured}
    if 'findings' in statuses:
        return EXIT_FINDINGS
    if 'not_verified' in statuses:
        return EXIT_NOT_VERIFIED
    return EXIT_OK


if __name__ == '__main__':
    raise SystemExit(main())

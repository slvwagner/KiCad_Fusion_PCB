"""Rebuild a source schematic on a new project copy and verify presentation-only scope.

The project supplies retained PCB/rules/models; the declared EAGLE schematic
supplies symbol presentation. No live editor, source project or review pointer
is changed. A semantic projection refuses changed electrical objects or symbol
body geometry, and KiCad independently compares source terminal multisets.

python -m kicad_fusion.emit.reimport_schematic --source <source.sch>
    --project <baseline-project> --out <new-project> --expected-version <version>
"""
import argparse
import copy
import json
import sys
from pathlib import Path

from .. import env
from ..evidence import digest
from ..ir.kicad import board_components
from ..ir.sexpr import Node, parse, children, child
from ..review.playground import copy_electronics, project_entrypoints
from . import legacy_sch


DRAWING_KEYS = {'default_wire_thickness', 'default_bus_thickness',
                'default_line_thickness', 'junction_size_choice'}


def retained_project_settings(before, after):
    """Only absent schematic drawing defaults may be added; all other settings stay."""
    candidate = copy.deepcopy(after)
    drawing = candidate.get('schematic', {}).get('drawing', {})
    original_drawing = before.get('schematic', {}).get('drawing', {})
    for key in DRAWING_KEYS - original_drawing.keys():
        drawing.pop(key, None)
    if not drawing and 'drawing' not in before.get('schematic', {}):
        candidate.get('schematic', {}).pop('drawing', None)
    if not candidate.get('schematic') and 'schematic' not in before:
        candidate.pop('schematic', None)
    original_classes = {c['name']: c for c in before.get('net_settings', {}).get('classes', [])}
    for cls in candidate.get('net_settings', {}).get('classes', []):
        original = original_classes.get(cls.get('name'), {})
        for key in ('wire_width', 'bus_width'):
            if key not in original:
                cls.pop(key, None)
    return before == candidate


def presentation_independent(node):
    """Remove text layout and pin-letter visibility, retain identity and geometry."""
    if not isinstance(node, Node):
        return node
    if node.tag == 'property':
        return Node(node[:3])
    if node.tag == 'pin':
        node = copy.deepcopy(node)
        node[:] = [n for n in node if not isinstance(n, Node) or n.tag != 'hide']
        for tag in ('name', 'number'):
            n = child(node, tag)
            if n is not None:
                n[:] = n[:2]
    return Node(presentation_independent(n) for n in node
                if not isinstance(n, Node) or n.tag not in ('pin_names', 'pin_numbers'))


def rebuild(source, project, output, expected_version, drawing_template=None):
    source, project, output = map(lambda p: Path(p).resolve(), (source, project, output))
    if output.exists():
        raise ValueError('Candidate directory must be new')
    if output.is_relative_to(project) or project.is_relative_to(output):
        raise ValueError('Candidate must be separate from the source project')
    version = env.kicad_version()
    if version != expected_version:
        raise ValueError('KiCad version mismatch: expected %s, got %s' % (expected_version, version))
    board, _, pro = project_entrypoints(project)
    inputs = {str(source): digest(source)}
    copied = copy_electronics(project, output)
    inputs.update({str(project / name): digest(project / name) for name in copied})
    conversion = legacy_sch.convert_schematic(source, output, pro.stem)
    legacy_sch.attach_footprints(output, board_components(board))
    drawing_changes = []
    if drawing_template:
        from ..review.schematic import apply_drawing_defaults
        template = Path(drawing_template).resolve()
        inputs[str(template)] = digest(template)
        drawing_changes = apply_drawing_defaults(output, template)
    mismatches = []
    for name in copied:
        if Path(name).suffix == '.kicad_pro' and drawing_template:
            if not retained_project_settings(json.loads((project/name).read_bytes()), json.loads((output/name).read_bytes())):
                mismatches.append(name + ': settings outside missing schematic drawing defaults changed')
        elif Path(name).suffix in ('.kicad_pcb', '.kicad_pro', '.kicad_dru', '.step', '.stp', '.wrl', '.kicad_mod'):
            if digest(project/name) != digest(output/name):
                mismatches.append(name + ': retained file changed')
        elif Path(name).suffix in ('.kicad_sch', '.kicad_sym'):
            before = presentation_independent(parse((project/name).read_text(encoding='utf-8')))
            after = presentation_independent(parse((output/name).read_text(encoding='utf-8')))
            if before != after:
                mismatches.append(name + ': electrical/body projection changed')
    errors, parity = legacy_sch.check_parity(source, output)
    for path, pin in inputs.items():
        if digest(path) != pin:
            raise ValueError('Input changed during reconstruction: ' + path)
    code = 5 if errors or mismatches else 0
    report = {'schema_version': 1, 'engine': version, 'inputs': inputs,
              'outputs': {p.relative_to(output).as_posix(): digest(p) for p in sorted(output.rglob('*'))
                          if p.is_file() and p.suffix in ('.kicad_sch', '.kicad_sym', '.kicad_pcb', '.kicad_pro')},
              'presentation_changes': conversion['presentation_changes'],
              'drawing_default_additions': drawing_changes,
              'retained_geometry_findings': mismatches, 'source_parity': parity,
              'source_parity_errors': errors, 'exit_code': code,
              'scope': 'Presentation-only reconstruction and source terminal parity. ERC, native editor update and Fusion return qualification are separate.'}
    (output/'presentation-check.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True)
    parser.add_argument('--project', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--expected-version', required=True)
    parser.add_argument('--drawing-template', help='Supply missing schematic drawing defaults from this installed project template')
    args = parser.parse_args()
    try:
        report = rebuild(args.source, args.project, args.out, args.expected_version, args.drawing_template)
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    print(json.dumps({'exit_code': report['exit_code'],
                      'field_changes': len(report['presentation_changes']),
                      'retained_geometry_findings': report['retained_geometry_findings'],
                      'source_parity_errors': report['source_parity_errors']}, indent=2))
    return report['exit_code']


if __name__ == '__main__':
    raise SystemExit(main())

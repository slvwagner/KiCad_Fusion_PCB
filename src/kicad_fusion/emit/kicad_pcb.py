"""Convert an EAGLE/Fusion board to a KiCad ``.kicad_pcb``.

Uses ``kicad-cli pcb import``, KiCad's own importer. That is a deliberate choice
over writing an emitter, and over the source project's ``build_native_drc_copy``:

* The source converter is a *seed rebuilder*, not an importer -- it loads a
  previously verified ``.kicad_pcb`` and mutates it to match the EAGLE source,
  reusing footprint geometry from that seed.  Its own docstring says "not a
  general importer".  A board with no KiCad ancestor cannot use it at all.
* KiCad's importer is maintained by the people who define the format, and it
  emits a machine-readable mapping report of every layer it translated.

The importer is only reachable through the CLI, and ``pcb import`` arrived in
KiCad 10 -- which is the pinned engine, so the board is imported and emitted in
the same version the rest of the pipeline runs against.  That matters here more
than elsewhere: a board imported by an older binary comes out in that older
format, so the tool that writes the board and the tool that later checks it must
be the same one.  :func:`kicad_fusion.env.kicad_cli` is that one tool.

The EAGLE importer exposed through ``pcbnew`` as a Python call is *not* used: on a
real board it terminates the interpreter outright (no exception, exit 127), which
is why the source project concluded "the standalone KiCad EAGLE importer failed".
"""

import json
import subprocess
from pathlib import Path

from .. import env, io
from ..ir.eagle_compat import EagleCompatError, normalize_for_kicad

__all__ = ['BoardImportError', 'import_board', 'apply_design_rules']

# Where annotations land when the importer has no mapping for their EAGLE layer.
# EAGLE's "Info" layer is the documentation layer -- the source project's own
# convention is that notes and free text go there -- and KiCad's documentation
# layer is Dwgs.User. Mapping in the source document is not enough: the importer
# resolves layers by number against a fixed table, so a name it does not know is
# still UNDEFINED.
UNDEFINED_LAYER = 'UNDEFINED'
ANNOTATION_LAYER = 'Dwgs.User'


class BoardImportError(RuntimeError):
    """Raised when the board could not be imported or the result is unusable."""


def import_board(brd_path, output, cli=None):
    """Import ``brd_path`` and write a KiCad board to ``output``.

    Returns a report dict with the normalizations applied, the importer's own
    layer mapping, and the version of the tool that produced the result.
    """
    brd_path = Path(brd_path)
    output = Path(output)
    if not brd_path.is_file():
        raise BoardImportError(f'no board at {brd_path}')

    try:
        normalized, colors_added, renamed, stack = normalize_for_kicad(brd_path.read_bytes())
    except EagleCompatError as error:
        raise BoardImportError(f'{brd_path}: {error}') from None

    # The normalized document is an intermediate, not a deliverable, but it is
    # written beside the output: a board that imports oddly is otherwise very hard
    # to tell apart from a board KiCad mis-read.
    staged = output.with_name(output.stem + '.import-source.brd')
    io.write_bytes(staged, normalized)

    cli = Path(cli) if cli else env.kicad_cli()
    report_path = output.with_name(output.stem + '.import-report.json')
    output.parent.mkdir(parents=True, exist_ok=True)

    command = [str(cli), 'pcb', 'import', '--format', 'eagle',
               '-o', str(output),
               '--report-format', 'json', '--report-file', str(report_path),
               str(staged)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=600)
    if result.returncode != 0 or not output.exists():
        raise BoardImportError(
            f'kicad-cli pcb import failed (exit {result.returncode}):\n'
            f'{result.stdout.strip()}\n{result.stderr.strip()}')

    importer = json.loads(report_path.read_text(encoding='utf-8')) \
        if report_path.exists() else {}
    if importer.get('errors'):
        raise BoardImportError(f'importer reported errors: {importer["errors"]}')

    placed = _place_unmapped_annotations(output)

    return {
        'source_board': str(brd_path),
        'output_board': str(output),
        'import_cli': str(cli),
        'colors_added': colors_added,
        'layers_renamed': renamed,
        'stack_remapped': stack,
        'unmapped_annotations_placed': placed,
        'source_format': importer.get('source_format'),
        'statistics': importer.get('statistics', {}),
        'warnings': importer.get('warnings', []),
        'layer_mapping': importer.get('layer_mapping', {}),
    }


def _round(value, places=4):
    """Round a millimetre value, because 6 mil is 0.15239999999999998 as a float."""
    return None if value is None else round(value, places)


def apply_design_rules(project_path, eagle_board):
    """Write the source design rules into the KiCad project file.

    KiCad's importer brings geometry and placement across but not the design
    rules, so the board arrives with KiCad's defaults -- 0.2 mm clearance on a
    design built to 0.125 mm.  The result is hundreds of violations that are not
    real: on the first board this was run against, 691 clearance errors, every one
    of them "clearance 0.2000 mm; actual 0.1250 mm".

    Rules come from the EAGLE ``designrules`` parameters, converted from mil where
    that is how EAGLE records them.
    """
    import xml.etree.ElementTree as ET
    board = ET.parse(str(eagle_board)).getroot().find('drawing/board')
    if board is None:
        raise BoardImportError(f'{eagle_board} has no <board>')
    rules = {n.get('name'): n.get('value') for n in board.findall('designrules/param')}

    def mm(name, default=None):
        value = rules.get(name)
        if value is None:
            return default
        value = value.strip()
        if value.endswith('mil'):
            return float(value[:-3]) * 0.0254
        if value.endswith('mm'):
            return float(value[:-2])
        return float(value)

    project_path = Path(project_path)
    project = json.loads(project_path.read_text(encoding='utf-8'))
    settings = project.setdefault('board', {}).setdefault('design_settings', {})
    settings.setdefault('rules', {}).update({
        'min_clearance': _round(mm('mdWireWire')),
        'min_track_width': _round(mm('msWidth')),
        'min_through_hole_diameter': _round(mm('msDrill')),
        'min_hole_to_hole': _round(mm('mdDrill')),
        'min_copper_edge_clearance': _round(mm('mdCopperDimension')),
        'min_via_annular_width': _round(mm('rlMinViaOuter')),
    })

    # EAGLE classes carry their own width/drill and per-class clearances.  Class 0
    # is the base class in both formats, but EAGLE spells it "default" and KiCad
    # spells it "Default" -- and KiCad matches that name literally, so a class left
    # as "default" is not recognised and the board silently falls back to KiCad's
    # own 0.2 mm, which is what makes the converted board report clearance errors on
    # a design built to 0.125 mm.
    classes = []
    for number, source in enumerate(board.findall('classes/class')):
        clearances = [float(c.get('value')) for c in source.findall('clearance')]
        width = float(source.get('width') or 0)
        drill = float(source.get('drill') or 0)
        name = source.get('name') or 'Default'
        if number == 0 or name.lower() == 'default':
            name = 'Default'
        classes.append({
            'name': name,
            'clearance': _round(max([mm('mdWireWire')] + clearances)),
            'track_width': _round(max(mm('msWidth'), width)),
            'via_diameter': _round(drill * 2) if drill else 0.6,
            'via_drill': _round(drill) if drill else 0.3,
            'diff_pair_width': 0.2,
            'diff_pair_gap': 0.25,
        })
    project.setdefault('net_settings', {})['classes'] = classes

    io.write_json(project_path, project)
    return {'rules': settings['rules'], 'classes': [c['name'] for c in classes]}


def _place_unmapped_annotations(board_path):
    """Move items off the importer's UNDEFINED layer onto the documentation layer.

    KiCad refuses to *load* a board containing items on an undefined layer, so this
    is not cosmetic: without it the import produces a file KiCad itself will not
    open.  The affected items are annotations -- board notes and hole labels.

    A textual substitution rather than a parse-and-rewrite: the board is megabytes
    of KiCad-authored formatting, and reserializing it through our own writer would
    risk changing far more than the one token this needs to change.  The token is
    unambiguous, and the count is asserted against the number found so a silent
    partial edit cannot pass.
    """
    board_path = Path(board_path)
    text = board_path.read_text(encoding='utf-8')
    found = text.count(f'(layer "{UNDEFINED_LAYER}")')
    if not found:
        return 0
    io.write_bytes(board_path,
                   text.replace(f'(layer "{UNDEFINED_LAYER}")',
                                f'(layer "{ANNOTATION_LAYER}")').encode('utf-8'))
    remaining = board_path.read_text(encoding='utf-8').count(f'"{UNDEFINED_LAYER}"')
    if remaining:
        raise BoardImportError(
            f'{remaining} reference(s) to an undefined layer survived placement; '
            f'the board will not load')
    return found

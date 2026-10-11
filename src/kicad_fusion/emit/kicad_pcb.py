"""Convert an EAGLE/Fusion board to a KiCad ``.kicad_pcb``.

Uses ``kicad-cli pcb import``, KiCad's own importer. That is a deliberate choice
over writing an emitter, and over the source project's ``build_native_drc_copy``:

* The source converter is a *seed rebuilder*, not an importer -- it loads a
  previously verified ``.kicad_pcb`` and mutates it to match the EAGLE source,
  reusing footprint geometry from that seed.  Its own docstring says "not a
  general importer".  A board with no KiCad ancestor cannot use it at all.
* KiCad's importer is maintained by the people who define the format, and it
  emits a machine-readable mapping report of every layer it translated.

The one obstacle is that the importer is only reachable through the CLI, and
``pcb import`` arrived in KiCad 10 -- so the board is imported with a KiCad 10
binary and comes out in KiCad 10's format.  :func:`kicad_fusion.env.kicad_import_cli`
makes that a named, recorded choice rather than a silent one.

The EAGLE importer exposed through ``pcbnew`` as a Python call is *not* used: on a
real board it terminates the interpreter outright (no exception, exit 127), which
is why the source project concluded "the standalone KiCad EAGLE importer failed".
"""

import json
import subprocess
from pathlib import Path

from .. import env, io
from ..ir.eagle_compat import EagleCompatError, normalize_for_kicad

__all__ = ['BoardImportError', 'import_board']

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
        normalized, colors_added, renamed = normalize_for_kicad(brd_path.read_bytes())
    except EagleCompatError as error:
        raise BoardImportError(f'{brd_path}: {error}') from None

    # The normalized document is an intermediate, not a deliverable, but it is
    # written beside the output: a board that imports oddly is otherwise very hard
    # to tell apart from a board KiCad mis-read.
    staged = output.with_name(output.stem + '.import-source.brd')
    io.write_bytes(staged, normalized)

    cli = Path(cli) if cli else env.kicad_import_cli()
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
        'unmapped_annotations_placed': placed,
        'source_format': importer.get('source_format'),
        'statistics': importer.get('statistics', {}),
        'warnings': importer.get('warnings', []),
        'layer_mapping': importer.get('layer_mapping', {}),
    }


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

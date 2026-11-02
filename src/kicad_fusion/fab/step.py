"""Source-bound assembled STEP export with independent OCP readback.

Generalized from the predecessor (vendor/PROVENANCE.md). Expectations describe
the intended assembly in exported millimetres. Scope is named component bodies,
board bounds/thickness and cutout point probes, not complete mechanical fit or
manufacturer-model qualification. Missing optional OCP is not a passing check.
"""
import json
import math
import os
from pathlib import Path
import subprocess
from ..io import staging_directory

from .. import env
from ..evidence import digest
from ..ir.sexpr import parse, children, value


class StepMismatch(ValueError):
    """A readable export or its coverage failed the declared expectations."""


def expectations(data):
    required = {'component_references', 'board_bounds_xy_mm', 'board_cutout_probe_points_mm'}
    if not isinstance(data, dict) or set(data) != required:
        raise ValueError('STEP expectations need references, bounds and cutout probes')
    refs = data['component_references']
    if not isinstance(refs, list) or len(refs) != len(set(refs)) or any(not isinstance(r, str) or not r for r in refs):
        raise ValueError('STEP component references must be unique strings')
    bounds = data['board_bounds_xy_mm']
    probes = data['board_cutout_probe_points_mm']
    if not isinstance(bounds, list) or len(bounds) != 4 or not isinstance(probes, list) or any(not isinstance(p, list) or len(p) != 2 for p in probes):
        raise ValueError('Invalid STEP bounds/cutout probes')
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in bounds + [v for p in probes for v in p]):
        raise ValueError('STEP dimensions must be finite numbers')
    if bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
        raise ValueError('STEP bounds must have positive area')
    return data


def inspect(step, expected):
    expected = expectations(expected)
    step = Path(step)
    pin = digest(step)
    from .step_worker import inspect as ocp_inspect
    try:
        result = ocp_inspect(step, expected)
    except ValueError as error:
        raise StepMismatch(str(error)) from error
    if digest(step) != pin:
        raise ValueError('STEP changed during readback')
    if not result['passed']:
        raise StepMismatch('STEP component coverage mismatch: ' + json.dumps(result))
    return result


def dependencies(board, expected):
    """Resolve every model actually used by a footprint, not a supplied subset."""
    board = Path(board).resolve()
    files = {board}
    refs, all_refs = [], []
    tree = parse(board.read_text(encoding='utf-8-sig'))
    for fp in children(tree, 'footprint'):
        props = {str(p[1]): str(p[2]) for p in children(fp, 'property')}
        ref = props.get('Reference')
        if not ref or ref in all_refs:
            raise ValueError('Board has missing or duplicate component references')
        all_refs.append(ref)
        models = children(fp, 'model')
        if models: refs.append(ref)
        for model in models:
            name = str(model[1]).replace('${KIPRJMOD}', str(board.parent))
            name = os.path.expandvars(name)
            if '${' in name:
                raise ValueError('Unresolved model path variable')
            path = Path(name)
            path = (board.parent / path).resolve() if not path.is_absolute() else path.resolve()
            if not path.is_file(): raise ValueError('Missing board model: ' + str(path))
            files.add(path)
    if sorted(refs) != sorted(expected['component_references']):
        raise StepMismatch('Modelled board references differ from STEP expectations')
    for suffix in ('.kicad_pro', '.kicad_dru'):
        path = board.with_suffix(suffix)
        if path.exists(): files.add(path)
    return files, sorted(set(all_refs) - set(refs))


def export(board, expected_path, output, *, expected_version, origin=(0, 0),
           reader=None, runner=None):
    """Export into a new directory; publish the proof only after all checks.

    Injected seams exercise orchestration without claiming native execution.
    Production uses the configured KiCad CLI and the optional OCP reader.
    """
    board, expected_path, output = (Path(p).resolve() for p in (board, expected_path, output))
    if output.exists(): raise ValueError('STEP output directory must be new')
    if len(origin) != 2 or any(not math.isfinite(float(v)) for v in origin):
        raise ValueError('STEP origin must be two finite millimetre coordinates')
    expected_pin = digest(expected_path)
    board_pin = digest(board)
    expected = expectations(json.loads(expected_path.read_bytes()))
    files, missing_models = dependencies(board, expected)
    files.add(expected_path.resolve())
    pins = {str(p): digest(p) for p in files}
    if pins[str(board.resolve())] != board_pin:
        raise ValueError('Board changed during model dependency discovery')
    if pins[str(expected_path.resolve())] != expected_pin:
        raise ValueError('Expectations changed during read')
    runner = runner or env.run_hidden
    reader = reader or inspect
    cli = str(env.kicad_cli())
    output.parent.mkdir(parents=True, exist_ok=True)
    with staging_directory(output.parent, prefix='.step-') as temp:
        version_run = runner([cli, '--version'], timeout=30,
                             kicad_config_home=Path(temp) / 'config')
        version = version_run.stdout.strip()
        if version_run.returncode or version != expected_version:
            raise ValueError('Unexpected STEP exporter version: ' + version)
        stage = Path(temp) / 'ready'
        stage.mkdir()
        step = stage / 'assembly.step'
        command = [cli, 'pcb', 'export', 'step', '--include-pads', '--include-soldermask',
                   '--include-silkscreen', '--user-origin',
                   str(origin[0]) + 'x' + str(origin[1]) + 'mm', '-o', str(step), str(board.resolve())]
        run = runner(command, timeout=600, cwd=str(board.resolve().parent),
                     kicad_config_home=Path(temp) / 'config', crash_dialogs_suppressed=True)
        if run.returncode:
            raise ValueError('KiCad STEP export failed: ' + run.stderr)
        result = reader(step, expected)
        if not result.get('passed') or not result.get('board_body_checked') or not result.get('outline_bounds_checked') or result.get('open_cutouts_checked') != len(expected['board_cutout_probe_points_mm']) or result.get('step_sha256') != digest(step) or sorted(result.get('component_references', [])) != sorted(expected['component_references']):
            raise StepMismatch('STEP readback does not prove the requested coverage')
        for path, pin in pins.items():
            if digest(path) != pin: raise ValueError('STEP dependency changed: ' + path)
        proof = dict(schema_version=1, passed=True, inputs=pins, kicad_version=version,
                     origin_mm=list(origin), step_sha256=digest(step), readback=result,
                     components_without_models=missing_models, manufacturing_approved=False,
                     scope='Modelled references, nonempty geometry, board bounds/thickness and named cutout probes only.',
                     tools={p.name:digest(p) for p in (Path(__file__), Path(__file__).with_name('step_worker.py'))})
        (stage / 'verification.json').write_text(json.dumps(proof, indent=2) + '\n', encoding='utf-8')
        stage.rename(output)
    return proof

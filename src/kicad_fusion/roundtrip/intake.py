"""Immutable saved-file capture and isolated native return candidates.

Adopts the predecessor's capture/plan/prepare separation (vendor/PROVENANCE.md).
No live-source publication is performed. A candidate remains exit 6 until its
native forward conversion, DRC, linkage and Fusion acceptance are verified.
"""
import json
from pathlib import Path
from ..io import staging_directory
import xml.etree.ElementTree as ET
import zipfile

from ..evidence import digest, digest_bytes
from ..ir.fusion import FusionArchive
from ..emit.fusion import repack
from ..review.kicad_review import safe_member
from . import readback, merge
from .policy import validate_policy


def _json(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def capture(archive, workspace, output, *, source=None):
    """Retain exact baseline/current bytes and optional original native archive."""
    archive, workspace, output = map(Path, (archive, workspace, output))
    if output.exists():
        raise ValueError('Intake output must be new')
    # Never create an intake inside the editable project being inventoried.
    if output.resolve().is_relative_to(workspace.resolve()):
        raise ValueError('Intake must be outside the saved workspace')
    source_bytes = Path(source).read_bytes() if source else None
    report, current, baseline, manifest = readback.inspect(archive, workspace)
    original = archive.read_bytes()
    if digest_bytes(original) != report['archive_sha256']:
        raise ValueError('Archive changed during capture')
    output.parent.mkdir(parents=True, exist_ok=True)
    with staging_directory(output.parent, prefix='.intake-') as temp:
        stage = Path(temp) / 'ready'
        stage.mkdir()
        (stage / 'baseline.zip').write_bytes(original)
        for name, data in current.items():
            safe_member(name)
            target = stage / 'saved' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if source_bytes is not None:
            (stage / 'source.f3z').write_bytes(source_bytes)
        _json(stage / 'readback.json', report)
        pins = {p.relative_to(stage).as_posix(): digest(p) for p in stage.rglob('*') if p.is_file()}
        receipt = dict(schema_version=1, files=pins, archive_sha256=report['archive_sha256'],
                       source_sha256=digest_bytes(source_bytes) if source_bytes is not None else None,
                       readback_id=report['readback_id'], unsaved_editor_state_read=False)
        _json(stage / 'intake.json', receipt)
        again, _ = readback.read_workspace(workspace)
        if {k:digest_bytes(v) for k,v in again.items()} != report['workspace_file_hashes']:
            raise ValueError('Workspace changed during capture')
        if digest(archive) != report['archive_sha256'] or (
                source and digest(source) != receipt['source_sha256']):
            raise ValueError('Source changed during capture')
        stage.rename(output)
    return receipt, report


def verify_intake(folder):
    folder = Path(folder).resolve()
    receipt = json.loads((folder / 'intake.json').read_bytes())
    if receipt.get('schema_version') != 1 or not receipt.get('files'):
        raise ValueError('Invalid intake receipt')
    actual = {p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file()}
    if actual != set(receipt['files']) | {'intake.json'}:
        raise ValueError('Intake file set changed')
    for name, pin in receipt['files'].items():
        safe_member(name)
        path = folder / name
        path.resolve().relative_to(folder)
        if path.is_symlink() or digest(path) != pin:
            raise ValueError('Intake input changed: ' + name)
    report, current, baseline, manifest = readback.inspect(folder / 'baseline.zip', folder / 'saved')
    if report['readback_id'] != receipt['readback_id']:
        raise ValueError('Intake readback identity changed')
    return receipt, report, current, baseline, manifest


def prepare(folder, source, policy, output):
    """Recompute the entire plan from captured bytes; retain blockers as exit 5.

    Source must still equal the original native archive captured at intake.
    The unchanged source, source policy and tool hashes bind the candidate.
    This operation produces evidence/candidate files only, never a release.
    """
    folder, source, output = map(Path, (folder, source, output))
    if output.exists():
        raise ValueError('Candidate output must be new')
    if output.resolve().is_relative_to(folder.resolve()):
        raise ValueError('Candidate must be outside the immutable intake')
    receipt, report, current, baseline, manifest = verify_intake(folder)
    policy = validate_policy(policy)
    pin = digest(source)
    if not receipt['source_sha256'] or receipt['source_sha256'] != pin:
        raise ValueError('Native source differs from the captured baseline')
    with FusionArchive(source) as archive:
        docs = {'brd': ET.fromstring(archive.board_bytes()), 'sch': ET.fromstring(archive.schematic_bytes())}
    proposal = merge.plan(report, baseline, current, docs, manifest, policy)
    code = 5 if proposal['unsupported'] else 6
    result = dict(schema_version=1, readback_id=report['readback_id'], source_sha256=pin,
                  policy=policy, plan=proposal, fabrication_ready=False,
                  native_forward_conversion='not_verified', native_drc='not_verified',
                  native_update='not_verified', fusion_acceptance='not_verified',
                  mechanical_cache='preserved; synchronization not_verified',
                  tool_hashes={p.name:digest(p) for p in Path(__file__).parent.glob('*.py')})
    output.parent.mkdir(parents=True, exist_ok=True)
    with staging_directory(output.parent, prefix='.return-') as temp:
        stage = Path(temp) / 'ready'
        stage.mkdir()
        if not proposal['unsupported'] and proposal['can_apply']:
            revised = merge.apply(docs, proposal)
            physical = any(op['kind'] not in merge.PROJECTION_KINDS for op in proposal['operations'])
            if physical:
                result['archive'] = repack(source, stage / 'candidate.f3z',
                    board=ET.tostring(revised['brd'], encoding='utf-8', xml_declaration=True),
                    schematic=ET.tostring(revised['sch'], encoding='utf-8', xml_declaration=True))
                result['archive'].pop('source', None)
                result['archive'].pop('out', None)
            else:
                (stage / 'candidate.f3z').write_bytes(source.read_bytes())
            result['physical_changes'] = physical
            result['candidate_sha256'] = digest(stage / 'candidate.f3z')
        if digest(source) != pin:
            raise ValueError('Native source changed while preparing candidate')
        verify_intake(folder)
        _json(stage / 'preparation.json', result)
        stage.rename(output)
    return result, code

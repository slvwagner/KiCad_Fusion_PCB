"""Runnable review checks shared by the CLI and the playground derivation.

A check's ``mode`` names who answers it: ``fresh_identity`` re-hashes declared
inputs, ``reuse_evidence`` binds a declared report, and ``fresh_drc`` /
``fresh_gate`` re-run the KiCad engine.  Keeping the engine runner here means a
second entry point (the playground) cannot quietly implement a different
verdict than ``kfr review refresh``.

No board, rule or threshold lives here: the board is the declared input and the
engine's own report is the answer.
"""

from pathlib import Path
import hashlib
import json


def kicad_runner(inputs, check):
    """Answer one ``fresh_drc`` / ``fresh_gate`` check with the engine.

    ``inputs`` maps a role to its resolved ``{'path', 'sha256'}`` record.
    Returns ``{'status', 'finding'}`` in the preparation's check vocabulary.
    """
    from ..fab import gate

    mode = check.get('mode', 'manual')
    if mode == 'fresh_drc':
        import tempfile
        board = Path(inputs['board']['path'])
        board_sha = inputs['board']['sha256']
        if hashlib.sha256(board.read_bytes()).hexdigest() != board_sha:
            raise ValueError('DRC board input changed')
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / 'drc.json'
            engine_board=board;project_context=None;options={}
            package=inputs.get('kicad_package')
            if package:
                # Delivery role filenames separate the PCB from its .kicad_pro.
                # Use the verified portable project so native rules and the
                # matching schematic participate in DRC rather than defaults.
                import zipfile
                from .kicad_review import inspect_archive
                archive=Path(package['path'])
                if hashlib.sha256(archive.read_bytes()).hexdigest()!=package['sha256']:raise ValueError('DRC package input changed')
                manifest,prefix=inspect_archive(archive)
                if manifest['files'][manifest['board']]!=board_sha:raise ValueError('DRC package board differs from review')
                schematic=inputs.get('schematic')
                if schematic and manifest['files'][manifest['schematic']]!=schematic['sha256'] and manifest.get('derived_from_schematic_sha256')!=schematic['sha256']:raise ValueError('DRC package schematic differs from review')
                with zipfile.ZipFile(archive) as packed:packed.extractall(Path(tmp)/'project')
                engine_board=Path(tmp)/'project'/prefix/manifest['board']
                if hashlib.sha256(archive.read_bytes()).hexdigest()!=package['sha256']:raise ValueError('DRC package changed during extraction')
                project_context={'package_sha256':package['sha256'],'project_sha256':manifest['files'][manifest['project']],
                                 'schematic_sha256':manifest['files'][manifest['schematic']]}
                options['schematic_parity']=True
            code, _out, err = gate.run_drc(engine_board, report, refill_zones=True,
                                          kicad_config_home=Path(tmp)/'profile',**options)
            if code not in (0, 5) or not report.is_file():
                raise ValueError('DRC report could not be written: ' + err.strip())
            counts = gate.parse_drc_report(report)
            document = json.loads(report.read_bytes())
            if project_context:document['_review_project_context']=project_context
        if hashlib.sha256(board.read_bytes()).hexdigest() != board_sha:
            raise ValueError('DRC board input changed during the check')
        violations = len(document.get('violations') or [])
        parity = len(document.get('schematic_parity') or [])
        # Execution time is not design evidence. Omitting it makes the saved
        # report stable for identical inputs; every actual engine row remains.
        document.pop('date', None)
        return {'status': 'failed' if violations or counts['unconnected_count'] or parity else 'passed',
                'finding': f"{counts['unconnected_count']} unconnected, {violations} DRC violations "
                           f"({counts['count']} reported items), {parity} schematic parity findings"
                           + ('; report may be truncated' if not counts['counts_reliable'] else ''),
                '_native_drc': {'board_sha256': board_sha, 'report': document}}
    if mode == 'fresh_gate':
        spec_rec = inputs.get('spec')
        if spec_rec is None:
            raise ValueError('fresh_gate checks need a declared spec input role')
        _manifest, code = gate.run_gate(Path(spec_rec['path']))
        status = 'passed' if code == 0 else ('not_verified' if code == 6 else 'failed')
        return {'status': status, 'finding': '' if status == 'passed' else f'gate exit {code}'}
    raise ValueError('No engine runner for check mode: ' + str(mode))

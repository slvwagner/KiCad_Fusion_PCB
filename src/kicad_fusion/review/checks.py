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
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / 'drc.json'
            _code, _out, err = gate.run_drc(board, report, refill_zones=True)
            if not report.is_file():
                raise ValueError('DRC report could not be written: ' + err.strip())
            counts = gate.parse_drc_report(report)
        if counts['count'] or counts['unconnected_count']:
            return {'status': 'failed',
                    'finding': f"{counts['unconnected_count']} unconnected, "
                               f"{counts['count']} violation objects"}
        return {'status': 'passed', 'finding': ''}
    if mode == 'fresh_gate':
        spec_rec = inputs.get('spec')
        if spec_rec is None:
            raise ValueError('fresh_gate checks need a declared spec input role')
        _manifest, code = gate.run_gate(Path(spec_rec['path']))
        status = 'passed' if code == 0 else ('not_verified' if code == 6 else 'failed')
        return {'status': status, 'finding': '' if status == 'passed' else f'gate exit {code}'}
    raise ValueError('No engine runner for check mode: ' + str(mode))

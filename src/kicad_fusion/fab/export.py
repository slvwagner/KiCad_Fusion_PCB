"""Drive KiCad's own PCB export set and prove every file landed.

The fabrication export set is the one thing a fabricator actually receives: Gerber
plots for each copper, mask and outline layer, an Excellon drill file split into
plated and non-plated holes, a pick-and-place position file, a board statistics
report, a STEP mechanical model, and an IPC-D-356 netlist.  KiCad's ``kicad-cli``
can produce all of them headlessly; this module is the orchestration that runs each
one, records exactly which files came out, and refuses to call the set complete
until the files a fabricator cannot work without are all present.

Two things are deliberately *not* this module's job.  It does not judge whether
the board is any good -- that is DRC's verdict, and the gate reads it separately.
And it does not hash the outputs as evidence; the gate does that, because binding
an export to the board it was plotted from is a claim about two files at once and
belongs where the manifest is assembled.
"""

import subprocess
from pathlib import Path

from .. import env

__all__ = ['ExportError', 'EXPORT_KINDS', 'run_gerbers', 'run_drill', 'run_pos',
           'run_stats', 'run_step', 'run_ipcd356', 'export_set', 'check_export_set']

# The export kinds the gate requires, in a stable order for the manifest.
EXPORT_KINDS = ('gerbers', 'drill', 'pos', 'stats', 'step', 'ipcd356')

# The files a fabricator cannot work without, checked by suffix.  These are format
# facts -- the Protel extensions KiCad writes when it plots -- not board-specific
# names.  Two kinds of requirement: the Gerber set must contain front copper, back
# copper and the board outline *each*; the single-file exports need *one* file of
# a recognised suffix (the exact suffix differs by tool and format).
_REQUIRED_ALL = {
    'gerbers': ('.gtl', '.gbl', '.gm1'),
}
_REQUIRED_ANY = {
    'drill': ('.drl',),
    'pos': ('.csv', '.pos'),
    'stats': ('.json',),
    'step': ('.step',),
    'ipcd356': ('.ipcd356', '.net'),
}


class ExportError(RuntimeError):
    """Raised when an export could not be produced at all -- a tooling failure."""


def _run(command, output):
    """Run ``command``; return ``(returncode, stdout, stderr)``.

    A crash here is a tooling failure, not a finding: the board did not plot, and
    the gate must say so with exit 2 rather than pretend the export set is merely
    incomplete.  ``output`` is only in the message so the caller can see which
    target the tool was asked to write.
    """
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=900)
    except OSError as error:
        raise ExportError(f'{output}: {error}') from None
    return result.returncode, result.stdout, result.stderr


def _finish(kind, output, files, returncode, command, stdout, stderr):
    """Shape a runner's report, raising on a non-zero exit rather than lying."""
    if returncode != 0:
        detail = (stdout + stderr).strip()
        raise ExportError(
            f'{kind} export failed (exit {returncode})'
            + (f': {detail.splitlines()[-1] if detail else ""}'))
    return {
        'kind': kind,
        'ok': True,
        'output': str(output),
        'files': sorted(str(path) for path in files),
        'returncode': returncode,
        'command': [str(part) for part in command],
    }


def run_gerbers(board, outdir, cli=None):
    """Plot the Gerber set into ``outdir``; returns a report."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    command = [str(cli or env.kicad_cli()), 'pcb', 'export', 'gerbers',
               '-o', str(outdir), str(board)]
    code, out, err = _run(command, outdir)
    files = sorted(outdir.glob('*'))
    return _finish('gerbers', outdir, files, code, command, out, err)


def run_drill(board, outdir, cli=None):
    """Generate the drill files, split PTH/NPTH, with a map for each."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    command = [str(cli or env.kicad_cli()), 'pcb', 'export', 'drill',
               '-o', str(outdir), '--format', 'excellon',
               '--excellon-separate-th', '--generate-map', str(board)]
    code, out, err = _run(command, outdir)
    files = sorted(outdir.glob('*'))
    return _finish('drill', outdir, files, code, command, out, err)


def run_pos(board, outfile, cli=None):
    """Write the pick-and-place position file as CSV, in millimetres."""
    outfile = Path(outfile)
    outfile.parent.mkdir(parents=True, exist_ok=True)
    command = [str(cli or env.kicad_cli()), 'pcb', 'export', 'pos',
               '-o', str(outfile), '--format', 'csv', '--units', 'mm', str(board)]
    code, out, err = _run(command, outfile)
    files = [outfile] if outfile.exists() else []
    return _finish('pos', outfile, files, code, command, out, err)


def run_stats(board, outfile, cli=None):
    """Write the board statistics report as JSON."""
    outfile = Path(outfile)
    outfile.parent.mkdir(parents=True, exist_ok=True)
    command = [str(cli or env.kicad_cli()), 'pcb', 'export', 'stats',
               '-o', str(outfile), '--format', 'json', str(board)]
    code, out, err = _run(command, outfile)
    files = [outfile] if outfile.exists() else []
    return _finish('stats', outfile, files, code, command, out, err)


def run_step(board, outfile, cli=None):
    """Write the STEP mechanical model.  ``--force`` lets a re-run overwrite it."""
    outfile = Path(outfile)
    outfile.parent.mkdir(parents=True, exist_ok=True)
    command = [str(cli or env.kicad_cli()), 'pcb', 'export', 'step',
               '-o', str(outfile), '--force', str(board)]
    code, out, err = _run(command, outfile)
    files = [outfile] if outfile.exists() else []
    return _finish('step', outfile, files, code, command, out, err)


def run_ipcd356(board, outfile, cli=None):
    """Write the IPC-D-356 netlist for bare-board electrical test."""
    outfile = Path(outfile)
    outfile.parent.mkdir(parents=True, exist_ok=True)
    command = [str(cli or env.kicad_cli()), 'pcb', 'export', 'ipcd356',
               '-o', str(outfile), str(board)]
    code, out, err = _run(command, outfile)
    files = [outfile] if outfile.exists() else []
    return _finish('ipcd356', outfile, files, code, command, out, err)


def export_set(board, outdir, cli=None):
    """Run the whole export set into ``outdir``; returns ``{kind: report}``.

    Output files are named from the board's stem so no board name is ever written
    down here.  The Gerbers and drill files go into their own subdirectories; the
    single-file exports land beside them with a per-kind suffix.
    """
    board = Path(board)
    outdir = Path(outdir)
    stem = board.stem
    return {
        'gerbers': run_gerbers(board, outdir / 'gerbers', cli=cli),
        'drill': run_drill(board, outdir / 'drill', cli=cli),
        'pos': run_pos(board, outdir / f'{stem}-pos.csv', cli=cli),
        'stats': run_stats(board, outdir / f'{stem}-stats.json', cli=cli),
        'step': run_step(board, outdir / f'{stem}.step', cli=cli),
        'ipcd356': run_ipcd356(board, outdir / f'{stem}.ipcd356', cli=cli),
    }


def check_export_set(report):
    """Whether the export set is complete, and which required file is missing.

    Completeness is a *finding*, not a crash: every runner already raised on a
    non-zero exit, so reaching here means the tools ran and the question is whether
    the files they wrote add up to a set a fabricator can actually work from.
    """
    missing = []
    for kind in EXPORT_KINDS:
        block = report.get(kind) or {}
        names = [Path(path).name for path in block.get('files') or []]
        for suffix in _REQUIRED_ALL.get(kind, ()):
            if not any(name.endswith(suffix) for name in names):
                missing.append(f'{kind}: no *{suffix} file')
        alternatives = _REQUIRED_ANY.get(kind, ())
        if alternatives and not any(name.endswith(suffix)
                                    for name in names for suffix in alternatives):
            missing.append(f'{kind}: no {" or ".join("*" + s for s in alternatives)} file')
    produced = [path for block in report.values()
                for path in block.get('files') or []]
    return {
        'ok': not missing and bool(produced),
        'produced': sorted(produced),
        'missing': missing,
    }

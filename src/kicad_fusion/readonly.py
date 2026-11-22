"""The contract every read-only command here shares: where a report may go.

A probe typed into a command line leaves nothing behind, so nobody can repeat
it.  The commands that replace those probes (``ir/inspect_design.py``,
``verify/interface_pins.py``, ``verify/keepout_history.py``,
``document_page.py``) all promise the same three things, and this module
is the one place the promise is written as code:

* **An input is never written.**  A report goes to stdout, or to a path the
  caller named with ``--out`` -- and that path is refused when it is one of the
  inputs, compared after resolving both, so a relative spelling of the same file
  does not slip through.
* **A report is bound to bytes.**  The caller hashes what it read and puts the
  sha256 in the report; this module only carries it out.
* **Text is UTF-8, said out loud.**  A report written to a file is UTF-8.  One
  printed to a console is ASCII-escaped JSON, because a Windows console's code
  page is not UTF-8 and a report that dies on the first umlaut of a part's
  description is no report.
"""

import json
import sys
from pathlib import Path

from . import io

__all__ = ['OK', 'FINDINGS', 'NOT_VERIFIED', 'TOOLING', 'ReadOnlyError',
           'check_status', 'refuse_input_as_output', 'emit']

# The exit codes of the working agreement.
OK = 0
FINDINGS = 5
NOT_VERIFIED = 6
TOOLING = 2


class ReadOnlyError(ValueError):
    """Raised when an output path would overwrite something that was read."""


def check_status(code):
    """The review's word for an exit code: ``passed``, ``failed`` or ``not_verified``.

    A report that carries this word as ``status`` (with a ``finding`` sentence)
    can be registered as a review check that reuses it as evidence, so what the
    check concluded counts in the review's status and is not only shown.  The
    mapping is the working agreement's and nothing else: a finding is never
    ``passed`` and an unverified clause is never ``passed``.
    """
    return {OK: 'passed', FINDINGS: 'failed', NOT_VERIFIED: 'not_verified'}[code]


def refuse_input_as_output(out, inputs):
    """Raise when ``out`` is one of ``inputs``, or sits inside an input directory."""
    target = Path(out).resolve()
    for source in inputs:
        source = Path(source).resolve()
        if target == source:
            raise ReadOnlyError(f'--out {out} is an input; an input is never written')
        if source.is_dir() and target.is_relative_to(source):
            raise ReadOnlyError(
                f'--out {out} is inside the input directory {source}; a report '
                f'is not written into the tree it describes')
    return target


def emit(report, out=None, inputs=(), stream=None):
    """Print ``report`` as JSON, or write it to ``out`` and print where it went.

    With ``out``: the file is UTF-8 with real characters, written atomically, and
    one line of JSON naming the path goes to stdout so a caller still has
    something to parse.  Without: the whole report goes to stdout, ASCII-escaped.
    """
    stream = stream or sys.stdout
    if out is None:
        stream.write(json.dumps(report, indent=2, ensure_ascii=True) + '\n')
        return None
    target = refuse_input_as_output(out, inputs)
    if not target.parent.is_dir():
        raise ReadOnlyError(f'--out {out}: the directory {target.parent} does not exist')
    io.write_bytes(target, (json.dumps(report, indent=2, ensure_ascii=False) + '\n')
                   .encode('utf-8'))
    stream.write(json.dumps({'written': str(target)}, ensure_ascii=True) + '\n')
    return target

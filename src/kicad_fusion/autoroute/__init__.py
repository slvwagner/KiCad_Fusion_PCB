"""Bridge to an external Specctra-class autorouter.

The engine's own router lives in ``synth/``; this package speaks DSN/SES to an
external router and measures what comes back.  The split follows dependency:
``text``, ``dsn`` and ``ses`` are pure string surgery and import anywhere;
``boards`` and ``measure`` drive pcbnew and kicad-cli, imported lazily, so this
package's presence never makes KiCad a requirement for reading the tree.

Everything board-specific -- routing ranks, class names, widths -- is a
parameter.  The measured behaviour of the router (the ``-inc`` fanout trap, the
session-append doubling, the stale-fill refill, the capped counts) is kept in
docstrings next to the code that defends against it.
"""


class AutorouteError(RuntimeError):
    """The bridge failed closed: refused to write, refused a truncated export,
    refused mismatched evidence.  Nothing partial is left behind."""


__all__ = ['AutorouteError', 'text', 'dsn', 'ses', 'boards', 'measure',
           'maze', 'access']

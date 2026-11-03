"""General-routed Specctra sessions through Freerouting's headless CLI.

The package's general routing path: :mod:`autoroute.boards`.export_dsn
hands a *proved* DSN to the router (so the router cannot be given a
truncated problem), Freerouting routes it headless, and
:mod:`autoroute.boards`.import_ses brings the session back with its own
refill + measured counts.  What a routed session proves -- and what it
does not (connectivity, plane joins, fab readiness) -- is the two-truths
gate's job, not this module's.

The maze (:mod:`autoroute.maze`) is the short-link/escape search the
package also carries; broad open worklists belong here.

The jar and its Java runtime are external assets this checkout fetches
from their official releases and re-hashes before every run
(``toolchain.json``, :mod:`kicad_fusion.toolchain`).  Invoked read-only, headless:
``java -jar <jar> -de <dsn> -do <ses> -mp <passes> ...`` — the DSN's own
net classes and clearances are the router's rules, so no rule lives here
(the no-relaxed-rule law: rules are never re-declared by a tool call).
"""

import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

from . import AutorouteError


def default_assets():
    """jar + java, hash-checked against ``toolchain.json`` before use.

    The default is this checkout's own install (``kicad_fusion.toolchain``:
    official upstream releases under ``.tools/toolchain/``).
    ``KFR_FREEROUTING_JAR`` / ``KFR_FREEROUTING_JAVA`` may point elsewhere,
    but only at bytes identical to the record -- a path into another
    project's checkout whose file later changes is refused, not run.
    """
    from .. import toolchain
    resolved = []
    for name, variable in (('freerouting_jar', 'KFR_FREEROUTING_JAR'),
                           ('java', 'KFR_FREEROUTING_JAVA')):
        try:
            override = os.environ.get(variable)
            if override:
                asset = toolchain._record()[name]
                want = asset.get('install_sha256') or asset['sha256']
                if not Path(override).is_file() or toolchain.sha(override) != want:
                    raise toolchain.ToolchainError(
                        '%s does not match the recorded %s (toolchain.json)' % (variable, name))
                resolved.append(Path(override))
            else:
                resolved.append(toolchain.resolve(name))
        except (toolchain.ToolchainError, OSError, KeyError) as error:
            raise AutorouteError(str(error)) from error
    return tuple(resolved)


_HEADLESS_FLAGS = ('--gui.enabled=false', '--api_server.enabled=false',
                   '--mcp_server.enabled=false', '--profile.allow_telemetry=false')

_CONFIG_JSON = """{
  "version": "2.5.0",
  "profile": {"id": "00000000-0000-0000-0000-000000000000", "email": "",
              "allow_telemetry": false, "allow_contact": false},
  "gui": {"enabled": false, "input_directory": "",
          "dialog_confirmation_timeout": 5, "show_routing_summary": false},
  "router": {"strict_drc": true, "automatic_neckdown": false,
             "neck_width_um": 0, "optimizer": {"enabled": false}}
}
"""


def _config_dir():
    """(holder, path) for the config directory handed to the jar via
    ``--user_data_path``.

    ``KFR_FREEROUTING_CONFIG`` wins when set (holder None); without it a
    throwaway directory with a minimal ``freerouting.json`` is written, so
    a run can never fall back to a remembered GUI profile on its machine.
    The holder is the caller's to clean up later.
    """
    custom = os.environ.get('KFR_FREEROUTING_CONFIG')
    if custom:
        return None, custom
    holder = tempfile.mkdtemp(prefix='kfr-freerouting-cfg-')
    (Path(holder) / 'freerouting.json').write_text(
        _CONFIG_JSON, encoding='utf-8')
    return holder, holder


def run(dsn_path, ses_out, *, max_passes=10, threads=0, timeout_s=1200,
        jar=None, java=None, drc_out=None, extra_args=(), headless=True):
    """Route a verified DSN headless; return Freerouting's own summary.

    The DSN must have passed :func:`autoroute.boards.export_dsn`'s
    verification first -- a router handed a different problem proves
    nothing.  ``threads=0`` disables the optimizer (measured on the
    sibling's runs: the optimizer pass mostly rewires; the first
    autoroute passes close the worklist).

    Returns {'open': <reported remaining opens>, 'completed': <exit 0>,
             'stderr_tail': ...}.  A nonzero exit raises with the router's
    own last lines attached, never a silent half result.
    """
    jar = Path(jar or default_assets()[0])
    java = Path(java or default_assets()[1])
    if not jar.is_file():
        raise AutorouteError('Freerouting jar missing: ' + str(jar))
    if not java.is_file():
        raise AutorouteError('java missing: ' + str(java))
    if not str(dsn_path).endswith('.dsn') or not Path(dsn_path).is_file():
        raise AutorouteError('the router needs an exported .dsn in hand')
    command = [str(java), '-jar', str(jar), '-de', str(dsn_path),
               '-do', str(ses_out), '-mp', str(max_passes),
               '-mt', str(threads), '-dct', '5', '-da'] + list(extra_args)
    if drc_out is not None:
        command += ['-drc', str(drc_out)]
    # Freerouting 2.5 opens its full GUI on the user's desktop even under
    # -de/-do (measured 2026-11-01: window 'freerouting.dsn - Freerouting
    # v2.5.0' during a routed run) -- the flags the sibling trial's log
    # recorded shut it off with the API/MCP servers and analytics.
    headless_holder = None
    try:
        if headless:
            headless_holder, config_dir = _config_dir()
            command += list(_HEADLESS_FLAGS) + ['--user_data_path=' + config_dir]
        with tempfile.TemporaryDirectory() as tmp:
            from .. import env
            run = env.run_hidden(command, timeout=timeout_s, cwd=tmp)
            tail = (run.stderr or '').strip()[-2000:] or (run.stdout or '').strip()[-2000:]
            if run.returncode != 0 or not Path(ses_out).is_file():
                raise AutorouteError(
                    f'freerouting failed with exit {run.returncode}: {tail or "(no output)"}')
            return {'completed': True, 'stderr_tail': tail[-400:], 'jar': str(jar)}
    finally:
        if headless_holder:
            import shutil
            shutil.rmtree(headless_holder, ignore_errors=True)
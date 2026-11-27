"""Locates the KiCad installation and this package's own configuration.

No absolute path is hardcoded anywhere in this package.  Everything is resolved
from the environment so the same code runs against a different install layout,
and so a check can prove it -- see ``tests/test_no_literals.py``.  The source
project hardcoded ``E:\\Software\\KiCad`` and a KiCad 10 path in a dozen places
and mixed the two on the same artifact, which is the habit this module exists to
prevent.

Environment:

``KFR_KICAD_ROOT``
    Root of a KiCad install, the directory containing ``bin/`` and ``share/``.
    Required for anything that shells out to KiCad.
``KFR_KICAD_CLI``
    Optional override for the ``kicad-cli`` executable itself.
``KFR_KICAD_PYTHON``
    Optional override for the interpreter that can ``import pcbnew``.
``KFR_KICAD_SYMBOLS``, ``KFR_KICAD_FOOTPRINTS``
    Optional overrides for the library directories; default to the copies under
    ``KFR_KICAD_ROOT``.
``KFR_NATIVE_ROOT``
    Where the Windows build of the native router adapter lives (KiCad source,
    vcpkg dependencies, build tree; tens of GB).  Required only by
    ``autoroute.pns_windows``; created if it does not exist yet.
"""

import os
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

__all__ = [
    'ConfigError', 'kicad_root', 'kicad_cli', 'kicad_python',
    'symbol_libraries', 'footprint_libraries', 'kicad_version', 'describe',
    'run_hidden',
]


class ConfigError(RuntimeError):
    """Raised when the environment does not describe a usable KiCad install."""


def english_kicad_config(config_home, version=None):
    """Select English in a *private* KiCad configuration; return its path.

    KiCad's ``system.language = "Default"`` follows the Windows locale, so a
    German desktop opens KiCad -- and words its reports -- in German.  The
    sibling project's method (``vendor/PROVENANCE.md``) sets the language
    only in the private ``KICAD_CONFIG_HOME`` its processes use; the user's
    own KiCad and Windows language settings are never touched.  Other
    settings in the private file are preserved.
    """
    import json
    if version is None:
        try:
            # The version probe is part of profile setup: it must not escape
            # to the user's profile before the isolated child is launched.
            version = '.'.join(kicad_version(kicad_config_home=Path(config_home).parent).split('.')[:2])
        except Exception:
            # No resolvable install here: use the profile folder KiCad created.
            found = sorted(p.name for p in Path(config_home).glob('[0-9]*.[0-9]*') if p.is_dir())
            if not found:
                return None    # nothing to configure; a display setting never fails a run
            version = found[-1]
    common = Path(config_home) / version / 'kicad_common.json'
    common.parent.mkdir(parents=True, exist_ok=True)
    settings = json.loads(common.read_text(encoding='utf-8')) if common.is_file() else {}
    if settings.get('system', {}).get('language') != 'English':
        settings.setdefault('system', {})['language'] = 'English'
        common.write_text(json.dumps(settings, indent=2) + '\n', encoding='utf-8')
    # An isolated profile has no first-run GUI to install the stock library
    # tables. Use the installed engine's tables, retaining any explicit private
    # tables. Otherwise every stock footprint produces a missing-library finding.
    try:
        template = kicad_root() / 'share' / 'kicad' / 'template'
    except ConfigError:
        template = None
    if template is not None:
        for name in ('fp-lib-table', 'sym-lib-table'):
            source, target = template / name, common.parent / name
            if source.is_file() and not target.exists():
                target.write_bytes(source.read_bytes())
    return common


def run_hidden(command, *, timeout=None, check=False, cwd=None, text=True,
               capture_output=True, crash_dialogs_suppressed=False,
               kicad_config_home=None, extra_env=None):
    """:func:`subprocess.run` that keeps spawned console children invisible
    on Windows (``CREATE_NO_WINDOW``): the routing/DRC loops shell out to
    kicad-cli and KiCad's bundled Python dozens of times, and the user is
    working in the foreground -- no console may flash over that work.

    Two heavier isolations were measured and rejected here (2026-11-01):
    an isolated Windows desktop *object* breaks KiCad's binaries outright
    (a child on it exits ``0xC0000142``, DLL initialization failed), and
    Windows' numbered virtual desktops cannot be pinned for spawned child
    processes through a documented API.  What this wrapper promises is
    therefore: headless console children never create a window.  A call
    that could open a real GUI window belongs elsewhere -- never in a
    loop the user did not sit in on.
    Supports the call shapes KiCad's tools use here -- ``check``,
    ``capture_output``/``text``, ``timeout``, ``cwd``.

    Optional hardening (task 2.4, adopted from the predecessor's headless
    run wrapper; both measured there, both opt-in here):

    ``crash_dialogs_suppressed``
        ``SetErrorMode(0x8003)`` is set before the spawn and restored
        afterwards (the child inherits its own copy at creation, so the
        parent carries nothing away). Without it, a child that faults can
        raise a blocking crash dialog on the user's desktop -- exactly the
        failure this module exists to prevent. 0x8003 = critical-error,
        GP-fault and open-file dialogs suppressed; measured: a child
        reports the three bits through ``GetErrorMode``.
    ``kicad_config_home``
        A repo-local directory: the child runs with ``KICAD_CONFIG_HOME``
        and ``KICAD_DOCUMENTS_HOME`` pointing inside it, so a spawned
        engine never reads or writes the user's KiCad profile (the
        predecessor pinned a campaign-local `.tools/.../config` tree).
    ``extra_env``
        Additional child environment values, merged over the caller's.
    """
    child_env = None
    if kicad_config_home is not None or extra_env is not None:
        child_env = dict(os.environ)
        if kicad_config_home is not None:
            child_env['KICAD_CONFIG_HOME'] = str(Path(kicad_config_home) / 'config')
            child_env['KICAD_DOCUMENTS_HOME'] = str(Path(kicad_config_home) / 'documents')
            english_kicad_config(Path(kicad_config_home) / 'config')
        if extra_env is not None:
            child_env.update({str(k): str(v) for k, v in extra_env.items()})
    with _maybe_suppressed(crash_dialogs_suppressed):
        if os.name == 'nt':
            return subprocess.run(command, capture_output=capture_output,
                                  text=text, timeout=timeout, check=check,
                                  cwd=cwd, env=child_env,
                                  creationflags=0x08000000)  # CREATE_NO_WINDOW
        return subprocess.run(command, capture_output=capture_output,
                              text=text, timeout=timeout, check=check,
                              cwd=cwd, env=child_env)


@contextmanager
def _maybe_suppressed(suppress):
    """(Windows) set 0x8003 for the spawn and restore the old mask after --
    the child copies the mask at creation time; the parent keeps none."""
    if not suppress or os.name != 'nt':
        yield
        return
    import ctypes
    kernel32 = ctypes.windll.kernel32
    previous = kernel32.SetErrorMode(0x8003)
    try:
        yield
    finally:
        kernel32.SetErrorMode(previous)


def _require(name):
    raw = os.environ.get(name)
    if not raw:
        raise ConfigError(
            f'{name} is not set. Point it at a KiCad installation root, for '
            f'example the directory containing bin/kicad-cli. Nothing in this '
            f'package guesses a path.')
    path = Path(raw)
    if not path.exists():
        raise ConfigError(f'{name} is set to {path}, which does not exist.')
    return path


def kicad_root():
    """The KiCad installation root."""
    return _require('KFR_KICAD_ROOT')


def native_build_root():
    """``KFR_NATIVE_ROOT``: the Windows native-adapter build directory (created on use)."""
    raw = os.environ.get('KFR_NATIVE_ROOT')
    if not raw:
        raise ConfigError('KFR_NATIVE_ROOT is not set. Point it at a directory with tens '
                          'of GB free for the native router build. Nothing here guesses a path.')
    return Path(raw)


def kicad_cli():
    """The ``kicad-cli`` executable for this install."""
    override = os.environ.get('KFR_KICAD_CLI')
    if override:
        return Path(override)
    name = 'kicad-cli.exe' if os.name == 'nt' else 'kicad-cli'
    found = kicad_root() / 'bin' / name
    if not found.exists():
        raise ConfigError(f'No {name} under {kicad_root()}. Set KFR_KICAD_CLI.')
    return found


def kicad_python():
    """The interpreter that can ``import pcbnew`` for this install.

    Not every install ships one; that is why this is a separate lookup from
    :func:`kicad_cli`.
    """
    override = os.environ.get('KFR_KICAD_PYTHON')
    if override:
        return Path(override)
    name = 'python.exe' if os.name == 'nt' else 'python3'
    found = kicad_root() / 'bin' / name
    if not found.exists():
        raise ConfigError(
            f'No bundled {name} under {kicad_root()}. Set KFR_KICAD_PYTHON to '
            f'an interpreter that can import pcbnew.')
    return found


def symbol_libraries():
    """Every global ``.kicad_sym`` library, sorted."""
    return _libraries('KFR_KICAD_SYMBOLS', 'symbols', '.kicad_sym', as_dir=False)


def footprint_libraries():
    """Every global footprint library directory, sorted."""
    return _libraries('KFR_KICAD_FOOTPRINTS', 'footprints', '.pretty', as_dir=True)


def _libraries(variable, folder, suffix, as_dir):
    override = os.environ.get(variable)
    root = Path(override) if override else kicad_root() / 'share' / 'kicad' / folder
    if not root.is_dir():
        raise ConfigError(f'No library directory at {root}. Set {variable}.')
    if as_dir:
        found = [p for p in root.iterdir() if p.is_dir() and p.suffix == suffix]
    else:
        found = [p for p in root.iterdir() if p.is_file() and p.suffix == suffix]
    return sorted(found)


def kicad_version(*, kicad_config_home=None):
    """The version string reported by ``kicad-cli``, or ``None`` if unavailable.

    Recorded in every manifest so a report can never be read against the wrong
    engine -- the source project pinned 9.0.7 in one tool and used a 10.0.6 CLI
    in another, with no record of which produced a given result.

    ``--version`` still initializes KiCad's application paths. Always give it
    writable private config/document homes, including when called to prepare
    another isolated command. Use ``extra_env`` to avoid recursively preparing
    a profile (which itself needs the version). A failure still returns None.
    """
    def probe(base):
        config, documents = Path(base) / 'config', Path(base) / 'documents'
        config.mkdir(parents=True, exist_ok=True)
        documents.mkdir(parents=True, exist_ok=True)
        return run_hidden([str(kicad_cli()), '--version'], capture_output=True,
                          timeout=30, crash_dialogs_suppressed=True,
                          extra_env={'KICAD_CONFIG_HOME': str(config.resolve()),
                                     'KICAD_DOCUMENTS_HOME': str(documents.resolve())})

    try:
        if kicad_config_home is None:
            with tempfile.TemporaryDirectory(prefix='kfr-version-') as temp:
                result = probe(temp)
        else:
            result = probe(kicad_config_home)
    except (ConfigError, OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def describe():
    """A dict naming the tools in use, for embedding in a manifest."""
    def safe(fn):
        try:
            return str(fn())
        except ConfigError:
            return None
    return {
        'kicad_root': safe(kicad_root),
        'kicad_cli': safe(kicad_cli),
        'kicad_python': safe(kicad_python),
        'kicad_version': kicad_version(),
    }

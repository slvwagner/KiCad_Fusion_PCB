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
"""

import os
import subprocess
from pathlib import Path

__all__ = [
    'ConfigError', 'kicad_root', 'kicad_cli', 'kicad_python',
    'symbol_libraries', 'footprint_libraries', 'kicad_version', 'describe',
    'run_hidden',
]


class ConfigError(RuntimeError):
    """Raised when the environment does not describe a usable KiCad install."""


def run_hidden(command, *, timeout=None, check=False, cwd=None, text=True,
               capture_output=True):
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
    """
    if os.name == 'nt':
        return subprocess.run(command, capture_output=capture_output,
                              text=text, timeout=timeout, check=check,
                              cwd=cwd, creationflags=0x08000000)  # CREATE_NO_WINDOW
    return subprocess.run(command, capture_output=capture_output,
                          text=text, timeout=timeout, check=check, cwd=cwd)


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


def kicad_version():
    """The version string reported by ``kicad-cli``, or ``None`` if unavailable.

    Recorded in every manifest so a report can never be read against the wrong
    engine -- the source project pinned 9.0.7 in one tool and used a 10.0.6 CLI
    in another, with no record of which produced a given result.
    """
    try:
        result = run_hidden([str(kicad_cli()), '--version'],
                            capture_output=True, timeout=30)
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

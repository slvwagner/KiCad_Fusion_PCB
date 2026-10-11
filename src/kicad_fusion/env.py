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
    'ConfigError', 'kicad_root', 'kicad_cli', 'kicad_python', 'kicad_import_cli',
    'symbol_libraries', 'footprint_libraries', 'kicad_version', 'describe',
]


class ConfigError(RuntimeError):
    """Raised when the environment does not describe a usable KiCad install."""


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
        result = subprocess.run([str(kicad_cli()), '--version'], capture_output=True,
                                text=True, timeout=30)
    except (ConfigError, OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def kicad_import_cli():
    """A ``kicad-cli`` that can import non-KiCad boards.

    ``pcb import`` exists only from KiCad 10, while :func:`kicad_cli` points at
    the pinned conversion engine. This is deliberately a separate lookup rather
    than a change to the pin, because the import is a self-contained step whose
    output is a KiCad-10-format board -- mixing engines silently is what the pin
    exists to prevent, so the caller is made to ask for this one by name.

    Set ``KFR_KICAD_IMPORT_CLI`` explicitly; otherwise ``kicad-cli`` is probed and
    used only if it advertises the subcommand.
    """
    override = os.environ.get('KFR_KICAD_IMPORT_CLI')
    if override:
        candidate = Path(override)
        if not candidate.exists():
            raise ConfigError(f'KFR_KICAD_IMPORT_CLI is set to {candidate}, which does not exist.')
        return candidate
    candidate = kicad_cli()
    if _supports_import(candidate):
        return candidate
    raise ConfigError(
        f'{candidate} has no "pcb import" subcommand. That was added in KiCad 10; '
        f'set KFR_KICAD_IMPORT_CLI to a KiCad 10 kicad-cli to convert boards.')


def _supports_import(cli):
    try:
        result = subprocess.run([str(cli), 'pcb', '--help'], capture_output=True,
                                text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and 'import' in result.stdout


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
        'kicad_import_cli': safe(kicad_import_cli),
        'kicad_python': safe(kicad_python),
        'kicad_version': kicad_version(),
    }

"""Where ``import OCP`` comes from: the OpenCascade bindings this checkout owns.

The STEP readers (plan shadows, assembly readback, the supplied-STEP review,
the model pre-checks) need the OCP bindings.  They are a recorded tool like
the others: ``toolchain.json`` pins one official wheel by URL and sha256
(``ocp_bindings``), ``python -m kicad_fusion.toolchain fetch ocp_bindings``
unpacks it under ``.tools/toolchain/``, and every file of that tree is
re-hashed against the wheel's own RECORD before the first import.  Nothing is
taken from another project's folder and nothing is installed into an
interpreter's site-packages.

Resolution, in this order and with no other source:

1. ``KFR_OCP_BINDINGS`` -- an **explicit override**: a directory that holds an
   ``OCP`` package for the running interpreter.  It is used as given and is
   not hash-checked; :func:`describe` reports it as an override so a result
   can never be mistaken for one made with the recorded bytes.
2. the recorded wheel tree, when its ``python`` and ``platform`` tags match
   the running interpreter.

An ``OCP`` that merely happens to be importable in the interpreter is never
used.  Every ``import OCP`` in the process goes through :class:`Finder`
(installed when the package is imported; it costs nothing until OCP is asked
for), so the call sites carry no path handling of their own.

Failures keep the exit-code contract apart: a tree that is absent or built for
another interpreter is :class:`Missing` (the STEP clause is *not verified*),
a tree whose bytes moved is :class:`Changed` (a tooling failure).  Both are
``ImportError`` so an ``import OCP`` fails the ordinary way.
"""

import importlib.abc
import importlib.machinery
import os
import sys
import sysconfig
from pathlib import Path

ASSET = 'ocp_bindings'
OVERRIDE = 'KFR_OCP_BINDINGS'
MODULE = 'OCP'


class Missing(ImportError):
    """No usable bindings: not fetched, or recorded for another interpreter."""


class Changed(ImportError):
    """The installed bindings no longer match the record."""


def interpreter_tags():
    """(python tag, platform tag) of the running interpreter, wheel-style."""
    return ('cp%d%d' % sys.version_info[:2],
            sysconfig.get_platform().replace('-', '_').replace('.', '_'))


def _holds_package(directory):
    return (directory / MODULE / '__init__.py').is_file() or any(
        path.is_file() for path in directory.glob(MODULE + '.*'))


def _toolchain():
    # imported on use: this module is loaded with the package, and resolving
    # OCP is the only moment the toolchain record is needed
    from . import toolchain
    return toolchain


def _recorded():
    try:
        asset = _toolchain()._record()[ASSET]
    except (OSError, KeyError, ValueError) as error:
        raise Missing('toolchain.json records no %s (%s)' % (ASSET, error))
    want, have = (asset.get('python'), asset.get('platform')), interpreter_tags()
    if want != have:
        raise Missing(
            'the recorded OCP wheel is built for %s %s and this interpreter is %s %s; '
            'run the STEP code with a matching interpreter, or set %s to a bindings '
            'directory made for this one' % (want + have + (OVERRIDE,)))
    return asset


def bindings():
    """(directory holding the ``OCP`` package, 'override' | 'toolchain').

    Raises :class:`Missing` or :class:`Changed`; never returns an unchecked
    recorded tree.
    """
    override = os.environ.get(OVERRIDE)
    if override:
        directory = Path(override)
        if not directory.is_dir() or not _holds_package(directory):
            raise Missing('%s is set to %s, which holds no %s package'
                          % (OVERRIDE, override, MODULE))
        return directory, 'override'
    asset = _recorded()
    toolchain = _toolchain()
    if not (toolchain._home() / asset['install']).is_file():
        raise Missing('%s is not installed; run "python -m kicad_fusion.toolchain fetch %s"'
                      % (ASSET, ASSET))
    try:
        return toolchain.resolve_tree(ASSET), 'toolchain'
    except (toolchain.ToolchainError, OSError) as error:
        raise Changed(str(error))


def available():
    """Whether bindings are in place, WITHOUT hashing them -- for deciding to
    skip a test or to say what is missing.  The import itself still verifies."""
    override = os.environ.get(OVERRIDE)
    if override:
        return Path(override).is_dir() and _holds_package(Path(override))
    try:
        return (_toolchain()._home() / _recorded()['install']).is_file()
    except Missing:
        return False


def describe():
    """What a report should say about the bindings it was made with."""
    directory, source = bindings()
    row = {'source': source, 'directory': str(directory)}
    if source == 'toolchain':
        asset = _toolchain()._record()[ASSET]
        row.update(version=asset['version'], wheel_sha256=asset['sha256'],
                   record_sha256=asset['install_sha256'])
    else:
        row['note'] = '%s override: these bindings are not hash-checked' % OVERRIDE
    return row


class Finder(importlib.abc.MetaPathFinder):
    """Answers the top-level ``import OCP`` from :func:`bindings` and nothing else."""

    def __init__(self, module=MODULE, resolver=bindings):
        self.module, self.resolver = module, resolver

    def find_spec(self, fullname, path=None, target=None):
        if fullname != self.module:
            return None
        directory, _ = self.resolver()
        spec = importlib.machinery.PathFinder.find_spec(fullname, [str(directory)])
        if spec is None:
            raise Missing('%s holds no %s package' % (directory, fullname))
        return spec


def install():
    """Put one :class:`Finder` first on ``sys.meta_path`` (idempotent)."""
    if not any(isinstance(finder, Finder) for finder in sys.meta_path):
        sys.meta_path.insert(0, Finder())

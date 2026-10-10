"""The ``kfr`` command line.

One entry point, one subcommand per pipeline stage, each stage idempotent and
addressed by content hash.  The source project's 297 standalone scripts could not
be imported or composed; this is the shape that replaces them.

Exit codes are part of the interface, not an implementation detail:

===== ==========================================================
``0`` every clause in scope passed
``5`` findings present (a DRC/ERC violation, a parity mismatch) -- not a crash
``6`` a clause could not be verified and has not been waived
``2`` tooling failure: bad input, missing KiCad, a hash that moved
===== ==========================================================

``5`` and ``6`` must never be collapsed into ``0``.  The source project kept the
same 0/5 split and attached a sentence to it that is worth keeping: exit 5 means
outstanding findings, and publishing a report "never a fabrication approval".
Code 6 is new here -- it is the honest-failure channel for a clause we cannot
check, so that "unverified" is a distinct outcome from both "passed" and "failed".
"""

import argparse
import json
import sys

from . import __version__, env, evidence
from .verify import parity

EXIT_OK = 0
EXIT_FINDINGS = 5
EXIT_NOT_VERIFIED = 6
EXIT_TOOLING = 2


def _parity(args):
    try:
        result = parity.compare(args.expected, args.actual,
                                check_components=not args.no_components)
    except (parity.NetlistError, OSError, ValueError) as error:
        print(f'kfr parity: {error}', file=sys.stderr)
        return EXIT_TOOLING
    print(result.report(limit=args.limit))
    return EXIT_OK if result.ok else EXIT_FINDINGS


def _env(args):
    found = env.describe()
    if args.json:
        print(json.dumps(found, indent=2, sort_keys=True))
    else:
        for key, value in found.items():
            print(f'{key:14} {value if value is not None else "(not set)"}')
    return EXIT_OK if found['kicad_cli'] else EXIT_TOOLING


def _evidence(args):
    try:
        bindings = evidence.load(args.manifest)
        checked = evidence.verify(args.root, bindings)
    except (evidence.EvidenceError, OSError, ValueError) as error:
        print(f'kfr evidence: {error}', file=sys.stderr)
        return EXIT_TOOLING
    if not checked:
        print('kfr evidence: nothing to verify -- a manifest with no bindings '
              'is not a verified report', file=sys.stderr)
        return EXIT_TOOLING
    print(f'kfr evidence: {len(checked)} input(s) verified')
    return EXIT_OK


def build_parser():
    parser = argparse.ArgumentParser(
        prog='kfr',
        description='Agent-driven KiCad schematic and PCB generation from a spec.')
    parser.add_argument('--version', action='version', version=f'kfr {__version__}')
    subcommands = parser.add_subparsers(dest='command', required=True)

    environment = subcommands.add_parser('env', help='report the resolved KiCad tools')
    environment.add_argument('--json', action='store_true', help='emit JSON for a manifest')
    environment.set_defaults(handler=_env)

    oracle = subcommands.add_parser(
        'parity', help='compare two KiCad netlists by node multiset')
    oracle.add_argument('expected', help='the intended netlist (or a spec-derived file)')
    oracle.add_argument('actual', help='the netlist KiCad produced from our output')
    oracle.add_argument('--no-components', action='store_true',
                        help='compare connectivity only, ignoring values and footprints')
    oracle.add_argument('--limit', type=int, default=20, help='how many differences to print')
    oracle.set_defaults(handler=_parity)

    bindings = subcommands.add_parser(
        'evidence', help='re-check a manifest\'s recorded hashes against the files')
    bindings.add_argument('root', help='the directory the manifest\'s keys are relative to')
    bindings.add_argument('manifest', help='a JSON report containing a "bindings" block')
    bindings.set_defaults(handler=_evidence)

    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.handler(args)


if __name__ == '__main__':
    raise SystemExit(main())

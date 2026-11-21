"""CLI entry points for exchange capture/candidates, identity repair and STEP."""
import json
from pathlib import Path
import sys
import subprocess
import zipfile
import xml.etree.ElementTree as ET

from .. import env, ocp
from ..evidence import digest
from ..ir.fusion import FusionArchive
from ..review import project_links
from ..fab import step
from . import readback, intake, merge


def register(subcommands):
    exchange = subcommands.add_parser('exchange', help='inspect saved edits and prepare bounded return candidates')
    stages = exchange.add_subparsers(dest='action', required=True)
    for name in ('scan', 'capture'):
        cmd = stages.add_parser(name)
        cmd.add_argument('--archive', type=Path, required=True)
        cmd.add_argument('--workspace', type=Path, required=True)
        cmd.add_argument('--out', type=Path, required=True)
        if name == 'capture': cmd.add_argument('--source', type=Path, help='original native archive for a later return')
        cmd.set_defaults(handler=run_exchange)
    cmd = stages.add_parser('prepare')
    for name in ('intake', 'source', 'policy', 'out'):
        cmd.add_argument('--' + name, type=Path, required=True)
    cmd.set_defaults(handler=run_exchange)
    cmd = stages.add_parser('verify-copper', help='compare saved copper with an independently forward-converted candidate')
    for name in ('saved', 'converted', 'source', 'policy', 'out'):
        cmd.add_argument('--' + name, type=Path, required=True)
    cmd.set_defaults(handler=run_exchange)
    links = subcommands.add_parser('project-links', help='audit complete hierarchical paths or repair a new board copy')
    stages = links.add_subparsers(dest='action', required=True)
    for action in ('audit', 'repair'):
        cmd = stages.add_parser(action)
        cmd.add_argument('--board', type=Path, required=True)
        cmd.add_argument('--project', type=Path, required=True)
        if action == 'repair':
            cmd.add_argument('--netlist', type=Path, required=True)
            cmd.add_argument('--out', type=Path, required=True)
        cmd.set_defaults(handler=run_links)
    steps = subcommands.add_parser('step', help='export and independently inspect an assembled STEP model')
    stages = steps.add_subparsers(dest='action', required=True)
    for action in ('export', 'inspect'):
        cmd = stages.add_parser(action)
        cmd.add_argument('--expected', type=Path, required=True)
        cmd.add_argument('--out', type=Path, required=True)
        if action == 'export':
            cmd.add_argument('--board', type=Path, required=True)
            cmd.add_argument('--expected-version', required=True)
            cmd.add_argument('--origin', nargs=2, type=float, default=(0, 0))
        else:
            cmd.add_argument('--step', type=Path, required=True)
        cmd.set_defaults(handler=run_step)


def write_report(path, result):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(result, indent=2, sort_keys=True) + '\n')


def run_exchange(args):
    try:
        if args.action == 'scan':
            result, *_ = readback.inspect(args.archive, args.workspace)
            write_report(args.out, result)
            code = 5 if result['findings'] else 0
        elif args.action == 'capture':
            _, result = intake.capture(args.archive, args.workspace, args.out, source=args.source)
            code = 5 if result['findings'] else 0
        elif args.action == 'prepare':
            result, code = intake.prepare(args.intake, args.source, json.loads(args.policy.read_bytes()), args.out)
        else:
            files = [args.saved, args.converted, args.source, args.policy]
            pins = {str(p):digest(p) for p in files}
            with FusionArchive(args.source) as archive:
                native = ET.fromstring(archive.board_bytes())
            try:
                result = merge.verify_copper_projection(args.saved.read_text(encoding='utf-8-sig'),
                    args.converted.read_text(encoding='utf-8-sig'), native, json.loads(args.policy.read_bytes()))
                code = 0
            except ValueError as error:
                result, code = {'passed':False, 'reason':str(error)}, 5
            if any(digest(p) != pin for p, pin in pins.items()):
                raise ValueError('Input changed during copper comparison')
            result.update(inputs=pins, native_drc='not_verified', fusion_acceptance='not_verified')
            write_report(args.out, result)
        print(json.dumps({'output':str(args.out), 'exit_code':code,
                          'findings':len(result.get('findings', []))}))
        return code
    except (ValueError, OSError, KeyError, TypeError, IndexError, ET.ParseError, zipfile.BadZipFile) as error:
        print('exchange: ' + str(error), file=sys.stderr)
        return 2


def run_links(args):
    try:
        if args.action == 'repair':
            result = project_links.repair(args.board, args.netlist, args.project, args.out)
            code = 6  # Structural identity repaired; native update has not been run.
        else:
            result = project_links.audit(args.board, args.project)
            code = 0 if result['live_update_paths'] else 5
        print(json.dumps(result, indent=2))
        return code
    except (ValueError, OSError, KeyError, TypeError, IndexError, ET.ParseError, zipfile.BadZipFile) as error:
        print('project-links: ' + str(error), file=sys.stderr)
        return 2


def run_step(args):
    try:
        if args.action == 'export':
            result = step.export(args.board, args.expected, args.out,
                                 expected_version=args.expected_version, origin=args.origin)
        else:
            pin = digest(args.expected)
            result = step.inspect(args.step, json.loads(args.expected.read_bytes()))
            if digest(args.expected) != pin: raise ValueError('STEP expectations changed')
            result['expectations_sha256'] = pin
            write_report(args.out, result)
        print(json.dumps({'output':str(args.out), 'passed':result['passed']}))
        return 0
    except step.StepMismatch as error:
        print('step: ' + str(error), file=sys.stderr)
        return 5
    except ocp.Changed as error:
        print('step: ' + str(error), file=sys.stderr)
        return 2
    except ImportError as error:
        print('not_verified: optional OCP reader unavailable: ' + str(error), file=sys.stderr)
        return 6
    except (ValueError, OSError, KeyError, TypeError, IndexError, RuntimeError, subprocess.SubprocessError, env.ConfigError) as error:
        print('step: ' + str(error), file=sys.stderr)
        return 2

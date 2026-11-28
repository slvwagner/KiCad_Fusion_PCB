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
import re
import subprocess
import sys
from pathlib import Path

from . import __version__, env, evidence, io
from .emit import kicad_pcb, kicad_sch, legacy_sch
from .fab import gate
from .ir import kicad, spec
from .ir.fusion import FusionArchive, FusionError
from .libs import resolve
from .synth import board, design
from .verify import erc, legibility, parity

from kicad_fusion.emit.fusion import FusionWriteError, repack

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


def _convert(args):
    """Read a Fusion archive and write a KiCad project: schematic and board."""
    outdir = Path(args.outdir) if args.outdir else Path(args.archive).with_suffix('')
    source = outdir / 'source'
    try:
        with FusionArchive(args.archive) as archive:
            written = archive.extract(source)
            description = archive.describe()
    except (FusionError, OSError) as error:
        print(f'kfr convert: {error}', file=sys.stderr)
        return EXIT_TOOLING

    name = args.name or _project_name(args.archive)
    print(f'archive  {description["name"]}')
    print(f'source   {written["schematic"].name}, {written["board"].name}')

    # The board goes first, because the schematic needs to know the footprint each
    # part carries.  KiCad binds the two halves through the symbol's Footprint
    # field, and an EAGLE schematic has no such field -- the package lives on the
    # board element.  Converted alone, every symbol comes out with an empty
    # footprint and KiCad rejects the lot when asked to reconcile them.
    component_map = None
    if not args.schematic_only:
        try:
            board = kicad_pcb.import_board(written['board'], outdir / f'{name}.kicad_pcb')
        except (kicad_pcb.BoardImportError, env.ConfigError, OSError) as error:
            print(f'kfr convert: board: {error}', file=sys.stderr)
            return EXIT_TOOLING
        stats = board['statistics'] or {}
        print(f'board      {Path(board["output_board"]).name}'
              + (f'  ({stats.get("footprints", "?")} footprints)' if stats else ''))
        for warning in board['warnings']:
            print(f'board      warning: {warning}')
        # The importer writes a thickness whatever the source says.  Said here,
        # every time, so the value in the board file is never read as the design's.
        thickness = board['board_thickness']
        written_mm = thickness['written_by_importer_mm']
        print(f'board      thickness '
              f'{"none" if written_mm is None else str(written_mm) + " mm"} written by '
              f'the importer ({thickness["board_carries"]}); {thickness["status"]}'
              + ((f' ({thickness["source_sum_basis"]}, not applied)'
                  if thickness['source_sum_basis'] else '')
                 + '; not_verified until a person sets it '
                   '(python -m kicad_fusion.board_thickness set)'
                 if not thickness.get('source_stack_applied') else
                 '; fabricator confirmation not_verified'))

        # An import that cannot be read back has not produced a usable board.
        problem = _board_load_problem(board['output_board'])
        if problem:
            print(f'kfr convert: the imported board does not load: {problem}', file=sys.stderr)
            return EXIT_TOOLING

        component_map = kicad.board_components(board['output_board'])
        print(f'board      loads in KiCad; {len(component_map)} parts placed')


    try:
        report = legacy_sch.convert_schematic(written['schematic'], outdir, name)
    except (legacy_sch.LegacyError, OSError, ValueError) as error:
        print(f'kfr convert: schematic: {error}', file=sys.stderr)
        return EXIT_TOOLING
    print(f'schematic  {report["sheet_count"]} sheets + {len(report["libraries"])} libraries')

    if component_map:
        attached = legacy_sch.attach_footprints(outdir, component_map)
        print(f'schematic  {attached} symbol(s) given the footprint their part carries '
              f'on the board')

        # The importer brings geometry across but not the design rules, so the board
        # would otherwise be checked against KiCad's defaults rather than the rules it
        # was designed to.  Done here, not in the board step, because the project file
        # is written by the schematic conversion.
        applied = kicad_pcb.apply_design_rules(outdir / f'{name}.kicad_pro', written['board'])
        print(f'project    design rules from source: '
              f'clearance {applied["rules"]["min_clearance"]} mm, '
              f'width {applied["rules"]["min_track_width"]} mm, '
              f'{len(applied["classes"])} netclass(es)')

    print(f'wrote   -> {report["project_dir"]}')

    if not args.parity:
        return EXIT_OK

    try:
        errors, _ = legacy_sch.check_parity(written['schematic'], outdir)
    except (OSError, ValueError, env.ConfigError) as error:
        print(f'kfr convert: parity could not run: {error}', file=sys.stderr)
        return EXIT_TOOLING
    if errors:
        print(f'parity: {len(errors)} sheet(s) disagree with the source schematic',
              file=sys.stderr)
        for line in errors[:20]:
            print(f'  {line}', file=sys.stderr)
        return EXIT_FINDINGS
    print('parity     every sheet matches the source schematic')
    return EXIT_OK


def _resolve(args):
    """Resolve a spec's parts to library symbols, reporting every rejection."""
    try:
        loaded = spec.load_spec(args.spec)
    except (spec.SpecError, OSError) as error:
        print(f'kfr resolve: {error}', file=sys.stderr)
        return EXIT_TOOLING

    summary = spec.spec_summary(loaded)
    print(f'spec       {summary["project"]}  {summary["component_count"]} part(s), '
          f'{summary["net_count"]} net(s), {summary["terminal_count"]} terminal(s)')

    try:
        result = resolve.resolve(loaded)
    except (resolve.ResolutionError, env.ConfigError, OSError) as error:
        print(f'kfr resolve: {error}', file=sys.stderr)
        return EXIT_TOOLING

    for ref in sorted(result['components']):
        record = result['components'][ref]
        print(f'  {"ok  " if record["ok"] else "FAIL"} {ref:6} '
              f'{record["lib_id"] or "-":38} '
              f'{len(record["pin_numbers"])} pin(s) via {record["selector_used"] or "-"}')
    for net in result['nets']:
        if not net['ok']:
            print(f'  FAIL {net["name"]:6} {len(net["terminals"])} terminal(s)')

    # The report is the anti-plausibility device, so it is written even when it is bad
    # news -- a run that resolved everything but recorded nothing cannot be audited.
    out = Path(args.out) if args.out else Path(args.spec).with_suffix('.resolve.json')
    try:
        io.write_json(out, result)
    except (OSError, RuntimeError) as error:
        print(f'kfr resolve: {error}', file=sys.stderr)
        return EXIT_TOOLING
    print(f'wrote   -> {out}')

    if not result['ok']:
        print(f'findings   {len(result["findings"])} problem(s); '
              f'{len(result["rejected"])} candidate(s) named and rejected', file=sys.stderr)
        for finding in result['findings'][:args.limit]:
            print(f'  {finding["ref"]}: {finding["kind"]}: {finding["detail"]}',
                  file=sys.stderr)
        return EXIT_FINDINGS
    print('resolved   every part, with no hand-supplied symbol')
    return EXIT_OK


def _synth_sch(args):
    """Synthesize a schematic from a spec, then let KiCad judge it.

    Two verdicts, two clauses.  Netlist parity asks whether the connectivity KiCad
    read back is the connectivity the spec asked for -- multiset equality, so
    "same number of nodes" is not mistaken for "same design".  ERC asks the separate
    question of whether the design is electrically sound, which a netlist cannot
    answer: a pin driven by nothing netlists exactly as intended.  Either can fail
    the run, and neither can pass it on its own.
    """
    try:
        loaded = spec.load_spec(args.spec)
    except (spec.SpecError, OSError) as error:
        print(f'kfr synth: {error}', file=sys.stderr)
        return EXIT_TOOLING

    try:
        symbols = resolve.symbol_index_for(loaded)
        result = resolve.resolve(loaded, symbols=symbols)
    except (resolve.ResolutionError, env.ConfigError, OSError, ValueError) as error:
        print(f'kfr synth: resolve: {error}', file=sys.stderr)
        return EXIT_TOOLING
    if not result['ok']:
        print(f'kfr synth: the spec did not resolve ({len(result["findings"])} '
              f'finding(s)); run "kfr resolve" to see them', file=sys.stderr)
        return EXIT_FINDINGS

    try:
        model, summary = design.build_model(loaded, result, symbols)
    except (design.DesignError, RuntimeError, ValueError) as error:
        print(f'kfr synth: {error}', file=sys.stderr)
        return EXIT_FINDINGS

    outdir = Path(args.outdir) if args.outdir else Path(args.spec).with_suffix('')
    try:
        written = design.emit(model, outdir)
    except (kicad_sch.SchEmitError, OSError) as error:
        print(f'kfr synth: {error}', file=sys.stderr)
        return EXIT_TOOLING

    print(f'spec       {summary["project"]}  {summary["components"]} part(s), '
          f'{summary["nets"]} net(s), {summary["terminals"]} terminal(s)')
    print(f'synth      {summary["wires"]} wire(s), {summary["labels"]} label(s), '
          f'{summary["lib_symbols"]} embedded symbol(s)')
    print(f'wrote   -> {written["schematic"]}')

    # How readable the drawing is -- reported, never a clause.  Nothing here changes the
    # exit code: a crowded sheet is a sheet nobody can check by eye, not a wrong design,
    # and docs/plan.md puts readability outside the correctness path on purpose.  Read
    # back off the emitted sheet so the number describes what KiCad was handed.
    legibility_report = legibility.measure(written['schematic'].read_text(encoding='utf-8'))
    print(legibility.summarize(legibility_report))
    try:
        io.write_json(outdir / 'legibility.json', legibility_report)
    except (OSError, RuntimeError) as error:
        print(f'kfr synth: legibility: {error}', file=sys.stderr)
        return EXIT_TOOLING

    try:
        cli = env.kicad_cli()
    except env.ConfigError as error:
        print(f'kfr synth: {error}', file=sys.stderr)
        return EXIT_TOOLING

    netlist = outdir / f'{summary["project"]}.net.xml'
    code, out, err = parity.export_netlist(written['schematic'], netlist, cli=cli)
    if code != 0:
        print(f'kfr synth: KiCad could not read the schematic we wrote '
              f'(exit {code}); it has not been verified', file=sys.stderr)
        print((out + err).strip()[-800:], file=sys.stderr)
        return EXIT_NOT_VERIFIED

    # The spec names nets; KiCad names a net after its label's sheet path.  A single
    # sheet design has exactly one path, "/", so the two spellings differ by that
    # prefix and nothing else -- partition refuses more than one sheet, so this is
    # exact rather than a normalisation that could hide a cross-sheet collision.
    intended = parity.Netlist(
        parity.nodes_from_pairs([(f'/{net}', ref, pin)
                                 for net, ref, pin in resolve.intended_nodes(result)]),
        {}, {})
    try:
        comparison = parity.compare(intended, netlist, check_components=False)
    except (parity.NetlistError, OSError, ValueError) as error:
        print(f'kfr synth: parity: {error}', file=sys.stderr)
        return EXIT_TOOLING

    verdicts = 0
    if comparison.ok:
        print(f'parity     KiCad netlists exactly the {summary["terminals"]} '
              f'terminal(s) the spec names')
    else:
        verdicts += 1
        print(f'parity     {comparison.summary()}', file=sys.stderr)
        for line in comparison.report(limit=args.limit).splitlines()[1:]:
            print(line, file=sys.stderr)

    erc_report = outdir / f'{summary["project"]}.erc.json'
    code, out, err = erc.run_erc(written['schematic'], erc_report, cli=cli)
    if not Path(erc_report).is_file():
        print(f'kfr synth: ERC produced no report (exit {code}); the sheet is '
              f'unverified, not clean', file=sys.stderr)
        print((out + err).strip()[-800:], file=sys.stderr)
        return EXIT_NOT_VERIFIED
    try:
        findings = erc.parse_erc_report(erc_report)
    except (erc.ErcError, OSError) as error:
        print(f'kfr synth: {error}', file=sys.stderr)
        return EXIT_NOT_VERIFIED
    print(f'erc        {erc.summarize(findings)}')
    if not findings['ok']:
        verdicts += 1
        for violation in findings['violations'][:args.limit]:
            where = violation['position'] or ''
            print(f'  {violation["severity"]}: {violation["type"]}: '
                  f'{violation["description"]} {where}', file=sys.stderr)

    report = {
        'project': summary['project'],
        'tool': {'kicad_version': env.kicad_version()},
        'stage': 'synth.sch',
        'summary': summary,
        'netlist': {
            'path': netlist.name,
            'nodes': intended.node_count,
            'comparison': comparison.summary(),
            'ok': comparison.ok,
        },
        'erc': {
            'path': erc_report.name,
            'count': findings['count'],
            'by_severity': findings['by_severity'],
            'violations': findings['violations'],
            'ok': findings['ok'],
        },
        'findings': [f'{violation["type"]}: {violation["description"]}'
                     for violation in findings['violations']],
        'ok': not verdicts,
    }
    try:
        report['bindings'] = evidence.bind(outdir, [written['schematic'], netlist])
        io.write_json(outdir / 'synth.json', report)
    except (evidence.EvidenceError, OSError, RuntimeError) as error:
        print(f'kfr synth: {error}', file=sys.stderr)
        return EXIT_TOOLING

    return EXIT_OK if not verdicts else EXIT_FINDINGS


def _route(args):
    """Synthesize a board from a spec, then let KiCad's DRC judge it.

    The board half of the slice: place the resolved footprints, route every net on
    two copper layers, and hand the result to ``pcb drc``.  Zero violations and
    zero unconnected items is the only passing verdict; anything else is reported,
    never papered over by relaxing a rule.
    """
    try:
        loaded = spec.load_spec(args.spec)
    except (spec.SpecError, OSError) as error:
        print(f'kfr route: {error}', file=sys.stderr)
        return EXIT_TOOLING

    try:
        symbols = resolve.symbol_index_for(loaded)
        result = resolve.resolve(loaded, symbols=symbols)
    except (resolve.ResolutionError, env.ConfigError, OSError, ValueError) as error:
        print(f'kfr route: resolve: {error}', file=sys.stderr)
        return EXIT_TOOLING
    if not result['ok']:
        print(f'kfr route: the spec did not resolve ({len(result["findings"])} '
              f'finding(s)); run "kfr resolve" to see them', file=sys.stderr)
        return EXIT_FINDINGS

    outdir = Path(args.outdir) if args.outdir else Path(args.spec).with_suffix('')
    try:
        model = board.build_board(loaded, result)
    except board.BoardError as error:
        print(f'kfr route: {error}', file=sys.stderr)
        return EXIT_FINDINGS
    try:
        written = kicad_pcb.write_board(model, outdir,
                                        fabnotes=loaded.get('fabnotes_text'))
    except (OSError, RuntimeError) as error:
        print(f'kfr route: {error}', file=sys.stderr)
        return EXIT_TOOLING

    print(f'board      {len(model["footprints"])} footprint(s), '
          f'{len(model["nets"])} net(s), {len(model["tracks"])} track(s)')
    print(f'wrote   -> {written["board"]}')
    thickness = written['board_thickness']
    print(f'thickness  {thickness["value_mm"]} mm ({thickness["label"]})')

    try:
        cli = env.kicad_cli()
    except env.ConfigError as error:
        print(f'kfr route: {error}', file=sys.stderr)
        return EXIT_TOOLING

    drc_report = outdir / 'fab' / f'{model["project"]}-drc.json'
    drc_report.parent.mkdir(parents=True, exist_ok=True)
    gate.run_drc(written['board'], drc_report, cli=cli)
    if not drc_report.is_file():
        print(f'kfr route: DRC produced no report; the board is unverified, not '
              f'clean', file=sys.stderr)
        return EXIT_NOT_VERIFIED
    drc = gate.parse_drc_report(drc_report)
    print(f'drc        {drc["count"]} violation(s), '
          f'{drc["unconnected_count"]} unconnected item(s)')
    if not drc['counts_reliable']:
        capped = [f'{kind} at 199' for kind in drc['types_at_cap']]
        if drc['unconnected_at_cap']:
            capped.append('unconnected at 499')
        print(f'drc        count(s) are lower bounds: {", ".join(capped)}',
              file=sys.stderr)
    if drc['ok']:
        if thickness['status'] != 'stated':
            # A clean DRC on a board whose thickness nobody decided is not a
            # pass: the board carries the engine default, and that is exit 6.
            print(f'kfr route: board thickness {thickness["value_mm"]} mm is '
                  f'{thickness["label"]}; not_verified -- state board_thickness_mm '
                  f'in the spec', file=sys.stderr)
            return EXIT_NOT_VERIFIED
        return EXIT_OK
    for violation in drc['violations'][:args.limit]:
        print(f'  {violation["severity"]}: {violation["type"]}: '
              f'{violation["description"]}', file=sys.stderr)
    for item in drc['unconnected_items'][:args.limit]:
        print(f'  unconnected: {item}', file=sys.stderr)
    return EXIT_FINDINGS


def _gate_fab(args):
    """Run the fabrication gate: the definition of fabrication-ready.

    The gate re-runs the schematic half (netlist parity + ERC), then checks the
    board half -- DRC, exports, outline, drill, PnP -- when a board exists, and
    reports the estimate clauses (impedance, ampacity, thermal, DFM, mechanical
    fit) as ``not_verified`` until a human waives them.  The exit code is the
    contract; nothing here ever folds a finding or a ``not_verified`` into 0.
    """
    registry = None
    # the repository's own registry by default, wherever the command runs from; a missing
    # registry is a tooling failure, never a silent run without failure-mode mapping
    registry_path = Path(args.registry) if args.registry else         Path(__file__).resolve().parents[2] / 'checks' / 'registry.yaml'
    if not registry_path.is_file():
        print(f'kfr gate: registry not found: {registry_path}', file=sys.stderr)
        return EXIT_TOOLING
    if registry_path.is_file():
        try:
            registry = gate.load_registry(registry_path)
            problems = gate.validate_registry(registry)
        except gate.GateError as error:
            print(f'kfr gate: registry: {error}', file=sys.stderr)
            return EXIT_TOOLING
        if problems:
            print('kfr gate: the failure-mode registry is not valid:', file=sys.stderr)
            for problem in problems[:args.limit]:
                print(f'  {problem}', file=sys.stderr)
            return EXIT_TOOLING

    try:
        manifest, code = gate.run_gate(args.spec, outdir=args.outdir,
                                       waivers_path=args.waivers, registry=registry)
    except gate.GateError as error:
        print(f'kfr gate: {error}', file=sys.stderr)
        return EXIT_TOOLING

    outdir = Path(args.outdir) if args.outdir else Path(args.spec).with_suffix('')
    print(gate.summarize(manifest))
    for clause in manifest['clauses']:
        note = ''
        if clause['status'] == 'not_verified':
            note = ' -- ' + (clause['reason'] or 'not verified')
        elif clause['status'] == 'waived':
            waiver = clause['waiver'] or {}
            note = (f' -- waived by {waiver.get("authorized_by", "?")} '
                    f'on {waiver.get("date", "?")}')
        print(f'  {clause["id"]:16} {clause["status"]:12}{note}')
    if manifest['findings']:
        print(f'findings   {len(manifest["findings"])} problem(s)')
        for finding in manifest['findings'][:args.limit]:
            detail = finding.get('detail')
            print(f'  {finding["clause"]}: {finding["type"]} '
                  f'({finding.get("count", 1)}) {detail}')
    if manifest['not_verified']:
        print(f'not_verified  {len(manifest["not_verified"])} clause(s) with no waiver')
    print(f'wrote   -> {outdir / "fabrication_manifest.json"}')
    return code


def _board_load_problem(board_path):
    """Return None if KiCad can read the board back, else the reason it cannot.

    Reads it with the same tool that wrote it, so a failure here is a real
    property of the file rather than a version disagreement.
    """
    try:
        cli = env.kicad_cli()
    except env.ConfigError:
        return None
    result = env.run_hidden(
        [str(cli), 'pcb', 'export', 'stats', '-o', str(Path(board_path).with_suffix('.stats.txt')),
         str(board_path)], timeout=300)
    if result.returncode == 0:
        return None
    message = (result.stdout + result.stderr).strip()
    return message.splitlines()[-1] if message else f'exit {result.returncode}'


def _project_name(archive):
    """A KiCad-safe project name from the archive filename.

    KiCad uses this as a filename and as the root sheet's project token, so
    spaces and version suffixes are dropped rather than escaped.
    """
    stem = Path(archive).name
    for suffix in ('.f3z', '.zip'):
        if stem.lower().endswith(suffix):
            stem = stem[: -len(suffix)]
    return re.sub(r'[^A-Za-z0-9._-]+', '_', stem).strip('_') or 'design'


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

    resolving = subcommands.add_parser(
        'resolve', help='resolve a spec\'s parts to KiCad library symbols')
    resolving.add_argument('spec', help='a board spec, e.g. boards/blink.yaml')
    resolving.add_argument('--out', help='where to write the resolution report')
    resolving.add_argument('--limit', type=int, default=20,
                           help='how many findings to print')
    resolving.set_defaults(handler=_resolve)

    synthesizing = subcommands.add_parser(
        'synth', help='synthesize a design from a spec (no source project needed)')
    synth_kinds = synthesizing.add_subparsers(dest='synth_kind', required=True)

    synth_sch = synth_kinds.add_parser(
        'sch', help='a spec -> a schematic KiCad loads, netlists and passes ERC on')
    synth_sch.add_argument('spec', help='a board spec, e.g. boards/blink.yaml')
    synth_sch.add_argument('--outdir', help='where to write the project '
                                            '(default: beside the spec)')
    synth_sch.add_argument('--limit', type=int, default=20,
                           help='how many findings to print')
    synth_sch.set_defaults(handler=_synth_sch)

    routing = subcommands.add_parser(
        'route', help='synthesize a board from a spec and run DRC on it')
    routing.add_argument('spec', help='a board spec, e.g. boards/blink.yaml')
    routing.add_argument('--outdir', help='where to write the board '
                                          '(default: beside the spec)')
    routing.add_argument('--limit', type=int, default=20,
                         help='how many findings to print')
    routing.set_defaults(handler=_route)

    gating = subcommands.add_parser(
        'gate', help='prove a design is fabrication-ready, or say it is not')
    gate_kinds = gating.add_subparsers(dest='gate_kind', required=True)

    gate_fab = gate_kinds.add_parser(
        'fab', help='the fabrication gate: exports, DRC, stackup, ampacity, impedance')
    gate_fab.add_argument('spec', help='a board spec, e.g. boards/blink.yaml')
    gate_fab.add_argument('--outdir', help='where to write the project and manifest '
                                           '(default: beside the spec)')
    gate_fab.add_argument('--waivers', help='a waivers file (default: waivers.yaml '
                                            'beside the spec)')
    gate_fab.add_argument('--registry', help='the failure-mode registry '
                                             '(default: checks/registry.yaml)')
    gate_fab.add_argument('--limit', type=int, default=20,
                          help='how many findings to print')
    gate_fab.set_defaults(handler=_gate_fab)

    convert = subcommands.add_parser(
        'convert', help='read a Fusion archive and write a KiCad project')
    convert.add_argument('archive', help='a .f3z archive')
    convert.add_argument('--outdir', help='where to write the project (default: beside the archive)')
    convert.add_argument('--name', help='KiCad project name (default: derived from the archive)')
    convert.add_argument('--parity', action='store_true',
                         help='also prove each sheet\'s netlist against the source schematic')
    convert.add_argument('--schematic-only', action='store_true',
                         help='convert the schematic but not the board')
    convert.set_defaults(handler=_convert)

    reviewing = subcommands.add_parser(
        'review', help='build, verify and serve a hash-bound release review')
    review_kinds = reviewing.add_subparsers(dest='review_kind', required=True)
    for name, help_text in (('refresh', 'build the immutable delivery and publish the pointer'),
                            ('status', 'report the current gate workflow'),
                            ('verify', 're-check every pinned hash of the current review'),
                            ('serve', 'serve the current review on loopback with the task queue')):
        sub = review_kinds.add_parser(name, help=help_text)
        sub.add_argument('--root', required=True, help='the review project root')
        sub.add_argument('--source', default='review-source.json',
                         help='the review source contract (default: review-source.json)')
        if name == 'refresh':
            sub.add_argument('--prepare-only', action='store_true',
                             help='build and verify without publishing the pointer')
            sub.add_argument('--allow-older-tools', action='store_true',
                             help='publish even if this checkout lacks the tool commit of the current publication')
        if name == 'serve':
            sub.add_argument('--port', type=int, default=8770)
            sub.add_argument('--mode', choices=('board', 'review'), default='review')
            sub.add_argument('--allow-no-chat', action='store_true',
                             help='serve an EPDP review although its page chat cannot start')
        sub.set_defaults(handler=_review)
    from .review import board3d as review_board3d
    sub = review_kinds.add_parser(
        'board3d', help='build the interactive board 3D model and its views3d record')
    sub.add_argument('--root', required=True, help='the review project root')
    sub.add_argument('--source', default='review-source.json',
                     help='the review source contract (default: review-source.json)')
    sub.add_argument('--board', default=None,
                     help='override the bound board path (sha still verified against the contract)')
    sub.add_argument('--model-map', default=None,
                     help='the model map JSON (default: review/model-map.json)')
    sub.set_defaults(handler=_review_board3d)

    sub = review_kinds.add_parser(
        'playground',
        help='derive a data-only review playground from a KiCad/Fusion project')
    sub.add_argument('--root', required=True,
                     help='a new or empty playground directory (data only)')
    sub.add_argument('--project',
                     help='the KiCad project directory to derive from '
                          '(omit when --fusion is the only input)')
    sub.add_argument('--fusion',
                     help='the Fusion archive to bind as provenance (copied, not edited)')
    sub.add_argument('--schematic',
                     help='an optional source schematic override (project-relative or absolute)')
    sub.add_argument('--strip-copper', action='store_true',
                     help='derive a bare review board by removing tracks, vias and pours')
    sub.add_argument('--review-id', help='the review identity (default: project name)')
    sub.add_argument('--title', help='the review title')
    sub.add_argument('--scope', help='the review scope note')
    sub.add_argument('--no-publish', action='store_true',
                     help='build and verify without moving the review pointer')
    sub.add_argument('--no-3d', action='store_true',
                     help='skip the engine 3D export and its views3d record')
    sub.add_argument('--rebind',
                     help='re-publish an existing playground against this project '
                          'directory inside it (e.g. project-routed)')
    sub.add_argument('--routing',
                     help='with --rebind: the campaign.json that produced the board '
                          '(playground-relative; must name the board by hash)')
    sub.set_defaults(handler=_review_playground)

    autorouting = subcommands.add_parser(
        'autoroute',
        help='route a placed board with the general router; accepted only by '
             'the two-truths gate (exit 0 complete, 5 partial or refused)')
    autorouting.add_argument('board', type=Path, help='the placed .kicad_pcb (not modified)')
    autorouting.add_argument('--profile', type=Path, required=True,
                             help='routing profile JSON (power nets, passes; never a rule)')
    autorouting.add_argument('--work', type=Path, required=True,
                             help='directory for the DSN, session, candidate and campaign.json')
    autorouting.add_argument('--out', type=Path, required=True,
                             help='the routed board, written only on accept')
    autorouting.add_argument('--publish-root', type=Path,
                    help='a review playground: publish the pass output there when it writes a board')
    autorouting.set_defaults(handler=_autoroute)

    stitching = subcommands.add_parser(
        'stitch-islands',
        help='join a net\'s stranded fill islands with contact vias, each gated '
             '(exit 0 no opens left, 5 otherwise)')
    stitching.add_argument('board', type=Path, help='the routed .kicad_pcb (not modified)')
    stitching.add_argument('--net', help='the poured net (default: the board\'s most-poured net)')
    stitching.add_argument('--work', type=Path, required=True,
                           help='directory for every trial board, DRC and stitch.json')
    stitching.add_argument('--out', type=Path, required=True,
                           help='the stitched board, written only if a via is kept')
    stitching.add_argument('--publish-root', type=Path,
                    help='a review playground: publish the pass output there when it writes a board')
    stitching.set_defaults(handler=_stitch_islands)

    linking = subcommands.add_parser(
        'close-links',
        help='close the remaining open links with the short-link maze, each gated '
             '(exit 0 no opens left, 5 otherwise)')
    linking.add_argument('board', type=Path, help='the routed .kicad_pcb (not modified)')
    linking.add_argument('--profile', type=Path, required=True,
                         help='routing profile JSON (power nets and width)')
    linking.add_argument('--work', type=Path, required=True,
                         help='directory for every trial board, DRC and links.json')
    linking.add_argument('--out', type=Path, required=True,
                         help='the linked board, written only if a link is kept')
    linking.add_argument('--max-seconds', type=float, default=300.0,
                         help='search budget per attempt (default 300)')
    linking.add_argument('--publish-root', type=Path,
                    help='a review playground: publish the pass output there when it writes a board')
    linking.set_defaults(handler=_close_links)

    native = subcommands.add_parser(
        'pns-links',
        help='close open pad-to-pad links with KiCad\'s own push-and-shove router '
             '(native adapter in WSL), each gated (exit 0 no opens left, 5 otherwise)')
    native.add_argument('board', type=Path, help='the routed .kicad_pcb (not modified)')
    native.add_argument('--profile', type=Path, required=True,
                        help='routing profile JSON (power/ground nets and width)')
    native.add_argument('--work', type=Path, required=True,
                        help='directory for every request, candidate, DRC and pns.json')
    native.add_argument('--out', type=Path, required=True,
                        help='the routed board, written only if a link is kept')
    native.add_argument('--distro', default='Ubuntu-24.04', help='the WSL distribution')
    native.add_argument('--publish-root', type=Path,
                    help='a review playground: publish the pass output there when it writes a board')
    native.set_defaults(handler=_pns_links)

    shortening = subcommands.add_parser(
        'pns-shorten',
        help='re-route detoured two-pad nets shorter with the native KiCad router (vias allowed); '
             'keeps only gated, shorter results')
    shortening.add_argument('board', type=Path, help='the routed .kicad_pcb (not modified)')
    shortening.add_argument('--profile', type=Path, required=True, help='routing profile JSON')
    shortening.add_argument('--work', type=Path, required=True, help='work directory')
    shortening.add_argument('--out', type=Path, required=True,
                            help='the shortened board, written only if a net got shorter')
    shortening.add_argument('--net', action='append', help='limit to these nets (repeatable)')
    shortening.add_argument('--distro', default='Ubuntu-24.04', help='the WSL distribution')
    shortening.add_argument('--publish-root', type=Path,
                    help='a review playground: publish the pass output there when it writes a board')
    shortening.set_defaults(handler=_pns_shorten)

    unlooping = subcommands.add_parser(
        'remove-loops',
        help='delete redundant same-net copper loops, one gated branch at a time')
    unlooping.add_argument('board', type=Path, help='the routed .kicad_pcb (not modified)')
    unlooping.add_argument('--work', type=Path, required=True, help='work directory')
    unlooping.add_argument('--out', type=Path, required=True,
                           help='the cleaned board, written only if a loop was removed')
    unlooping.add_argument('--publish-root', type=Path,
                    help='a review playground: publish the pass output there when it writes a board')
    unlooping.set_defaults(handler=_remove_loops)

    silking = subcommands.add_parser(
        'silk-clear',
        help='clear silkscreen DRC warnings by trimming silk off pad openings and moving '
             'colliding Value fields to Fab; gated by DRC, rules untouched')
    silking.add_argument('board', type=Path, help='the .kicad_pcb (not modified)')
    silking.add_argument('--work', type=Path, required=True, help='work directory')
    silking.add_argument('--out', type=Path, required=True,
                         help='the cleared board, written only if the gate accepts it')
    silking.add_argument('--publish-root', type=Path,
                    help='a review playground: publish the pass output there when it writes a board')
    silking.set_defaults(handler=_silk_clear)

    piping = subcommands.add_parser(
        'route-board',
        help='the whole gated routing chain in one command: general-router passes, '
             'pour stitching, native links, rip-up, loop removal and detour shortening')
    piping.add_argument('board', type=Path, help='the placed (or bare) .kicad_pcb (not modified)')
    piping.add_argument('--profile', type=Path, required=True, help='routing profile JSON')
    piping.add_argument('--work', type=Path, required=True, help='work directory for all steps')
    piping.add_argument('--publish-root', type=Path,
                        help='a review playground: republish after every accepted step')
    piping.add_argument('--distro', default='Ubuntu-24.04', help='the WSL distribution')
    piping.set_defaults(handler=_route_board)

    ripping = subcommands.add_parser(
        'pns-ripup',
        help='close one stubborn link by ripping one blocking net and re-routing it '
             'with KiCad\'s router; kept only if the final board beats the original')
    ripping.add_argument('board', type=Path, help='the routed .kicad_pcb (not modified)')
    ripping.add_argument('--net', required=True, help='the open net to close')
    ripping.add_argument('--profile', type=Path, required=True, help='routing profile JSON')
    ripping.add_argument('--work', type=Path, required=True, help='work directory')
    ripping.add_argument('--out', type=Path, required=True,
                         help='the routed board, written only on an accepted rip-up')
    ripping.add_argument('--max-blockers', type=int, default=6)
    ripping.add_argument('--distro', default='Ubuntu-24.04', help='the WSL distribution')
    ripping.add_argument('--publish-root', type=Path,
                    help='a review playground: publish the pass output there when it writes a board')
    ripping.set_defaults(handler=_pns_ripup)

    packing = subcommands.add_parser(
        'fusion-pack',
        help='write a Fusion archive back, replacing only the schematic/board '
             '(unverified: no Fusion round trip has been run)')
    packing.add_argument('archive', help='the source .f3z archive')
    packing.add_argument('--board', help='EAGLE board XML to install')
    packing.add_argument('--schematic', help='EAGLE schematic XML to install')
    packing.add_argument('-o', '--out', help='the archive to write '
                                             '(default: <archive>-packed.f3z)')
    packing.set_defaults(handler=_fusion_pack)

    outlining = subcommands.add_parser(
        'fab-outlines',
        help='write each family STEP model\'s plan silhouette as Fab '
             'body outlines onto a board, behind the pad referee '
             '(plan-only by default; --apply writes)')
    outlining.add_argument('--board', type=Path, required=True)
    outlining.add_argument(
        '--models', type=Path, required=True,
        help='the step-models.json family record (path, anchor_ref, '
             'anchor_side, instances)')
    outlining.add_argument('--models-dir', type=Path,
                           help='override the record-resolved models directory')
    outlining.add_argument('--output', type=Path, help='report path')
    outlining.add_argument('--apply', action='store_true',
                           help='write the board (default: referee-only report)')
    outlining.set_defaults(handler=_fab_outlines)

    from .roundtrip.commands import register
    register(subcommands)
    return parser


def _review_board3d(args):
    from .review import board3d as review_board3d
    try:
        record = review_board3d.build(args.root, board_path=args.board,
                                      model_map_path=args.model_map,
                                      source_name=args.source)
    except (OSError, ValueError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    print(json.dumps({'views3d': record, 'rows': len(record['rows'])}, indent=2))
    return 0


def _review_playground(args):
    from .review import playground
    if args.rebind:
        try:
            result = playground.rebind({
                'root': args.root, 'rebind': args.rebind, 'routing': args.routing,
                'review_id': args.review_id, 'title': args.title, 'scope': args.scope,
                'no_publish': args.no_publish, 'no_3d': args.no_3d,
            })
        except (OSError, ValueError, RuntimeError) as error:
            print(json.dumps({'error': str(error)}), file=sys.stderr)
            return 2
        print(json.dumps(result, indent=2))
        # Published, but open connections are findings: 5, never 0.
        return EXIT_FINDINGS if result['drc']['unconnected'] else EXIT_OK
    try:
        result = playground.derive({
            'root': args.root, 'project': args.project,
            'fusion': args.fusion, 'schematic': args.schematic,
            'strip_copper': args.strip_copper, 'review_id': args.review_id,
            'title': args.title, 'scope': args.scope,
            'no_publish': args.no_publish, 'no_3d': args.no_3d,
        })
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


def _publish_pass(args, report):
    """Republish the playground review when a pass wrote a board (--publish-root)."""
    if not getattr(args, 'publish_root', None) or not (report or {}).get('output'):
        return
    from .review import playground
    revision = playground.promote(args.publish_root, report['output']['path'], args.work)
    print(json.dumps({'published': revision['review']['review_page'],
                      'unconnected': revision['drc']['unconnected']}))


def _autoroute(args):
    from .autoroute import AutorouteError, campaign
    try:
        profile = campaign.load_profile(args.profile)
        if profile.get('stages'):
            code, report = campaign.route_staged(args.board, args.work, args.out, profile)
            print(json.dumps(report, indent=2))
            _publish_pass(args, report)
            return code
        code, report = campaign.route(args.board, args.work, args.out, profile)
    except (AutorouteError, OSError, ValueError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING
    print(json.dumps({key: report.get(key) for key in
                      ('verdict', 'baseline', 'candidate', 'clauses', 'output')},
                     indent=2))
    _publish_pass(args, report)
    return code


def _stitch_islands(args):
    from .autoroute import AutorouteError, contact_via
    try:
        code, report = contact_via.stitch(args.board, args.work, args.out, net=args.net)
    except (AutorouteError, OSError, ValueError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING
    print(json.dumps({key: report.get(key) for key in
                      ('verdict', 'baseline', 'final', 'kept_vias', 'output')}, indent=2))
    _publish_pass(args, report)
    return code


def _close_links(args):
    from .autoroute import AutorouteError, campaign, links
    try:
        code, report = links.close(args.board, args.work, args.out,
                                   campaign.load_profile(args.profile),
                                   max_seconds=args.max_seconds)
    except (AutorouteError, OSError, ValueError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING
    print(json.dumps({key: report.get(key) for key in
                      ('verdict', 'baseline', 'final', 'kept_links', 'output')}, indent=2))
    for link in report['links']:
        print(link['net'], 'accepted' if link.get('accepted') else 'not closed',
              [t['result'] for t in link['tries']])
    _publish_pass(args, report)
    return code


def _pns_links(args):
    from .autoroute import AutorouteError, campaign, pns
    try:
        code, report = pns.close(args.board, args.work, args.out,
                                 campaign.load_profile(args.profile), distro=args.distro)
    except (AutorouteError, OSError, ValueError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING
    print(json.dumps({key: report.get(key) for key in
                      ('verdict', 'baseline', 'final', 'kept_links', 'output')}, indent=2))
    for link in report['links']:
        print(link['net'], 'accepted' if link['accepted'] else 'not closed',
              [(t['layer'], t['mode'], t['exit'], t.get('failure')) for t in link['tries']])
    _publish_pass(args, report)
    return code


def _pns_shorten(args):
    from .autoroute import AutorouteError, campaign, pns
    try:
        code, report = pns.shorten(args.board, args.work, args.out,
                                   campaign.load_profile(args.profile), nets=args.net,
                                   distro=args.distro)
    except (AutorouteError, OSError, ValueError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING
    print(json.dumps({key: report.get(key) for key in
                      ('verdict', 'quality_before', 'quality_after', 'final', 'output')}, indent=2))
    for net in report['nets']:
        print(net['net'], 'shortened %.1f -> %.1f mm' % (net['length_before_mm'], net['length_after_mm'])
              if net.get('accepted') else 'kept (%s)' % net.get('skipped', 'no shorter gated route'))
    _publish_pass(args, report)
    return code


def _remove_loops(args):
    from .autoroute import AutorouteError, loops
    try:
        code, report = loops.remove(args.board, args.work, args.out)
    except (AutorouteError, OSError, ValueError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING
    print(json.dumps({key: report.get(key) for key in
                      ('verdict', 'loops_before', 'loops_after', 'final', 'output')}, indent=2))
    _publish_pass(args, report)
    return code


def _silk_clear(args):
    from .autoroute import AutorouteError, silk
    try:
        code, report = silk.clear(args.board, args.work, args.out)
    except (AutorouteError, OSError, ValueError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING
    print(json.dumps({key: report.get(key) for key in
                      ('verdict', 'plan', 'baseline', 'final', 'clauses', 'edit', 'output')},
                     indent=2))
    _publish_pass(args, report)
    return code


def _route_board(args):
    from .autoroute import AutorouteError, campaign, pipeline
    try:
        summary = pipeline.run(args.board, args.work, campaign.load_profile(args.profile, chain=True),
                               publish_root=args.publish_root, distro=args.distro)
    except (AutorouteError, OSError, ValueError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING
    shown = {'opens': summary['opens'], 'output': summary['output']}
    shown.update({key: summary[key] for key in ('pairs', 'length_match') if key in summary})
    print(json.dumps(shown, indent=2))
    # 0, 5, 6 or 2: an unrouted pair or an unconfirmed length is not a pass
    return pipeline.exit_code(summary)


def _pns_ripup(args):
    from .autoroute import AutorouteError, campaign, pns
    try:
        code, report = pns.rip_and_route(args.board, args.work, args.out,
                                         campaign.load_profile(args.profile), args.net,
                                         distro=args.distro, max_blockers=args.max_blockers)
    except (AutorouteError, OSError, ValueError, KeyError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING
    print(json.dumps({key: report.get(key) for key in
                      ('verdict', 'baseline', 'final', 'blockers', 'output')}, indent=2))
    for attempt in report['attempts']:
        print(attempt['blocker'], 'accepted' if attempt.get('accepted') else 'refused',
              attempt.get('after'), attempt['links'])
    _publish_pass(args, report)
    return code


def _review(args):
    from .review import build as review_build
    from .review import prepare as review_prepare
    from .review import server as review_server
    from .review import state as review_state
    from .review.tasks import TaskStore

    root = Path(args.root).resolve()
    source = root / args.source
    try:
        cfg = review_build.load_source(root, source)
        policy = review_build.load_policy(root, cfg)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return 2
    pointer_path = review_build.local(root, policy['pointer'])

    if args.review_kind == 'refresh':
        from .review import checks as review_checks
        from .review import publish_guard
        if not args.prepare_only:
            allowed, why = publish_guard.check(root)
            if not allowed and not args.allow_older_tools:
                print(json.dumps({'error': 'refused to publish: ' + why}), file=sys.stderr)
                return 2
        try:
            result = review_build.build(root, args.source, publish=not args.prepare_only,
                                        prepare=lambda r, c, p, pl, publish=False: review_prepare.build_preparation(
                                            r, c, p, pl, publish=publish,
                                            runner=review_checks.kicad_runner))
        except (OSError, ValueError) as error:
            print(json.dumps({'error': str(error)}), file=sys.stderr)
            return 2
        if not args.prepare_only:
            publish_guard.record(root)
        print(json.dumps(result, indent=2))
        return 0

    if not pointer_path.exists():
        print(json.dumps({'error': 'no current review pointer; run kfr review refresh first'}),
              file=sys.stderr)
        return 2
    pointer = json.loads(pointer_path.read_bytes())

    if args.review_kind in ('status', 'verify'):
        try:
            review_build.verify_delivery(root, pointer)
        except (OSError, ValueError) as error:
            print(json.dumps({'error': str(error)}), file=sys.stderr)
            return 2
        prep = review_build.local(root, pointer['preparation'])
        checks = json.loads((prep / 'gate-status.json').read_bytes())
        workflow = review_state.describe(json.loads((prep / 'review-context.json').read_bytes()),
                                         checks, policy.get('gates'))
        # Preparation enriches the workflow with product-ledger metadata.
        # Reconstruct it from the manifest-verified snapshot too, so verification
        # compares the same full contract rather than rejecting every ledger review.
        if policy.get('page', {}).get('ledger'):
            from .review.prepare import ledger_view, LEDGER_FILE
            ledger_path = prep / LEDGER_FILE
            ledger = ledger_view(policy, ledger_path)
            for gate in workflow['gates']:
                gate.update(ledger[1].get(gate['id'], {'ledger_gates': [], 'features': []}))
            workflow['ledger'] = {'file': LEDGER_FILE, 'sha256': review_build.sha(ledger_path),
                                  'unmapped': ledger[2]}
        if args.review_kind == 'status':
            code = review_status_code(checks)
            print(json.dumps(workflow, indent=2))
            return code
        report_file = prep / 'release-workflow.json'
        if report_file.exists() and json.loads(report_file.read_bytes()) != workflow:
            print(json.dumps({'error': 'release workflow differs from the current gate evidence'}),
                  file=sys.stderr)
            return 5
        print(json.dumps({'passed': True, 'source_id': pointer.get('source_id'),
                          'review_page': pointer['review_page']}, indent=2))
        return 0

    if args.review_kind == 'serve':
        try:
            files = review_server.FollowPointerFiles(
                root, pointer_path, review_build.verify_delivery,
                mode=args.mode, stale_prefixes=tuple(policy.get('stale_prefixes', ('releases/preparations/',))),
                alias_names=tuple(policy.get('alias_names', ('review.html', 'board-review.html'))))
        except (OSError, ValueError) as error:
            print(json.dumps({'error': str(error)}), file=sys.stderr)
            return 2
        # The EPDP page is built around its chat: a review that has the page and no chat that can
        # start is refused here, with the reason, instead of serving a page that says "not connected"
        if (policy.get('page') or {}).get('workbench') and not args.allow_no_chat:
            from .review.codex_chat import readiness, template_path
            ready, problems, _providers = readiness(root)
            if not ready:
                print(json.dumps({'error': 'the EPDP page chat cannot start: ' + '; '.join(problems),
                                  'fix': 'python -m kicad_fusion.review.workbench bind --root <playground> writes '
                                         'review-chat.json from %s; or serve with --allow-no-chat' % template_path()}),
                      file=sys.stderr)
                return 2
        store = TaskStore(root / '.tools/review/tasks.sqlite3')
        try:
            server_cm = review_server.make_server(files, args.port, store, allow_no_chat=args.allow_no_chat)
        except OSError as error:
            print(json.dumps({'error': 'port %d is in use (another review server?): %s' % (args.port, error)}),
                  file=sys.stderr)
            return 2
        except (ValueError, KeyError, TypeError) as error:
            print(json.dumps({'error': 'review server cannot start: ' + str(error)}), file=sys.stderr)
            return 2
        with server_cm as server:
            print(json.dumps({'url': f'http://127.0.0.1:{server.server_port}/', **files.health}),
                  flush=True)
            server.serve_forever()
        return 0
    return 2


def _fab_outlines(args):
    """The Fab outline writer, plan-only by default (exit 0/5/2 from the module)."""
    from .emit import fab_outlines
    argv = ['--board', str(args.board), '--models', str(args.models)]
    if args.models_dir:
        argv += ['--models-dir', str(args.models_dir)]
    if args.output:
        argv += ['--output', str(args.output)]
    if args.apply:
        argv.append('--apply')
    try:
        return fab_outlines.main(argv)
    except (OSError, ValueError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING


def _fusion_pack(args):
    """Install documents into a Fusion archive, changing nothing else.

    Always exit 6. The write itself is checked -- every other member is compared
    byte-for-byte -- but the archive has never been through a real Fusion round
    trip, so "the bytes are right" is all this can claim. Reporting 0 here would
    say the upload works, which nobody has established.
    """
    from pathlib import Path
    import json

    source = Path(args.archive)
    out = Path(args.out) if args.out else source.with_name(source.stem + '-packed.f3z')
    if not (args.board or args.schematic):
        print('nothing to write: give --board, --schematic, or both')
        return EXIT_TOOLING
    try:
        report = repack(
            source, out,
            board=Path(args.board).read_bytes() if args.board else None,
            schematic=Path(args.schematic).read_bytes() if args.schematic else None)
    except (FusionWriteError, OSError) as error:
        print(f'fusion-pack failed: {error}')
        return EXIT_TOOLING

    replaced = [n for n, m in report['members'].items() if m['action'] == 'replaced']
    preserved = [n for n, m in report['members'].items() if m['action'] == 'preserved']
    print(f'wrote {out}')
    for name in replaced:
        print(f'  replaced  {name}')
    print(f'  preserved {len(preserved)} other member(s), byte-for-byte')
    sidecar = out.with_suffix('.pack.json')
    sidecar.write_text(json.dumps(report, indent=2) + chr(10), encoding="utf-8")
    print(f'  report    {sidecar}')
    print('not_verified: no Fusion round trip has been run, so this archive is '
          'unqualified -- see docs/plan.md')
    return EXIT_NOT_VERIFIED


def review_status_code(checks):
    """Exit code of ``review status``: 5 when a check failed or is blocked; 0 only when there
    are checks and every one passed (or was waived); anything else -- an unknown status, a
    pending or not verified check, no check at all -- is 6, never a pass."""
    states = {c['status'] for c in checks}
    if states & {'failed', 'blocked'}:
        return 5
    if checks and states <= {'passed', 'waived'}:
        return 0
    return 6


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.handler(args)


if __name__ == '__main__':
    raise SystemExit(main())

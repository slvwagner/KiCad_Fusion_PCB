"""The fabrication gate: run every clause, then say whether the board ships.

This is the definition of done.  A board is *fabrication-ready* only when every
hard clause passes and every clause that cannot be checked has been explicitly
waived by a human.  The two outcomes that must never be reported as a pass:

* **findings** -- a clause ran and failed (a DRC violation, an ERC violation, a
  netlist mismatch).  That is exit ``5``.
* **not_verified** -- a clause could not be checked at all (no board to run DRC
  on, no fabricator-confirmed stackup to compute impedance from).  That is exit
  ``6``, and it blocks ``fabrication_ready`` until a human waives it.

The three rules this module is built to enforce, from ``AGENTS.md``:

* no clause is satisfied by *editing the clause, the rule set, or the waiver* --
  the rule-set diff below exists to catch a clearance, hole size or netclass
  being relaxed between runs, which is the one edit that changes a DRC outcome
  without touching the board;
* a waiver needs a ``reason``, an ``authorized_by`` and a ``date``, and it is a
  human decision -- this module validates that shape and never invents one;
* ``not_verified`` is reported as ``not_verified`` -- the estimate clauses
  (impedance, ampacity, thermal, assembly DFM, mechanical fit) are labelled
  estimates by construction, and the board clauses are ``not_verified`` while the
  spec -> board emitter does not exist yet.

Every finding carries a ``type`` so it can be matched against the named failure
modes in ``checks/registry.yaml``.  A finding whose type is not in the registry is
surfaced as ``failure_modes_unmapped`` -- the same gap as a named mode with no
detector, seen from the other side.
"""

import collections
import csv
import json
import subprocess
from pathlib import Path

from .. import audit, board_thickness, env, evidence, io
from ..emit import kicad_pcb
from ..ir import spec as spec_module
from ..ir.sexpr import SExprError, atoms, child, children, parse
from ..libs import resolve
from ..synth import board as board_module
from ..synth import design
from ..verify import erc, parity
from . import export as export_module, stackup

__all__ = [
    'GateError', 'EXIT_OK', 'EXIT_FINDINGS', 'EXIT_NOT_VERIFIED', 'EXIT_TOOLING',
    'DETECTORS', 'load_registry', 'validate_registry',
    'load_evidence_registry', 'validate_evidence_registry',
    'run_gate', 'run_drc', 'parse_drc_report', 'outline_closure', 'zone_fill_state',
    'classify_drill', 'pos_row_count', 'extract_rule_set', 'diff_rule_set',
    'load_waivers', 'apply_waivers', 'summarize', 'board_thickness_clause',
]

EXIT_OK = 0
EXIT_FINDINGS = 5
EXIT_NOT_VERIFIED = 6
EXIT_TOOLING = 2

# How a GateError maps to the exit-code contract, so a build failure is findings
# and an unreadable netlist is not_verified -- exactly what ``kfr synth sch`` does.
_KIND_TO_CODE = {'tooling': EXIT_TOOLING, 'findings': EXIT_FINDINGS,
                 'not_verified': EXIT_NOT_VERIFIED}

# The clauses a board cannot be checked without.  The spec -> board emitter has
# landed, so on a spec that resolves these are real pass/fail against a board the
# gate built itself.  They fall back to ``not_verified`` only when there is no board
# at all -- a spec that did not resolve.  A board that cannot be *routed* is a finding
# raised before this fallback, so a routing failure can never become a quiet pass.
_BOARD_CLAUSES = (
    ('F3_drc', 'DRC clean'),
    ('F4_fills', 'fresh fills'),
    ('F5_exports', 'export set complete'),
    ('F6_outline', 'closed outline'),
    ('F7_drill', 'drill classified PTH/NPTH'),
    ('F8_pnp', 'PnP rows equal placed refs'),
    ('F9_fabnotes', 'fab notes present'),
    ('F10_geometry', 'geometry audits recorded'),
    ('F11_board_thickness', 'board thickness stated'),
)

# The clauses that are estimates by nature.  Each needs a human waiver -- with a
# reason, an authorizer and a date -- or ``fabrication_ready`` stays false.
_ESTIMATE_CLAUSES = frozenset(('N1_impedance', 'N2_ampacity', 'N3_thermal',
                               'N4_assembly_dfm', 'N5_mechanical_fit'))

# DRC severity order, for detecting a downgrade (error -> warning -> ...).  A move
# down this list makes a check easier to pass, which is a relaxation.
_SEVERITY_RANK = {'error': 3, 'warning': 2, 'exclusion': 1, 'ignored': 0}

# KiCad truncates its DRC markers AT THE SOURCE, and the limits are pinned in
# the engine, not folklore we measured: ``pcbnew/drc/drc_engine.cpp`` (tag
# 10.0.6) defines ``ERROR_LIMIT 199`` and ``EXTENDED_ERROR_LIMIT 499``, assigns
# the extended limit only to ``DRCE_CLEARANCE`` and ``DRCE_UNCONNECTED_ITEMS``,
# and drops every marker past its type's limit -- the comment says the cap
# exists for wxListBox performance, and it leaks into the CLI JSON.  So a JSON
# list sitting at exactly its type's cap is a lower bound, not a count:
# pass/fail survives (an empty list cannot be capped), but the number and any
# delta between two capped lists are noise.  ``--all-track-errors`` is stored
# on the engine but does not move these limits (measured, then confirmed in
# source).
_VIOLATION_TYPE_CAP = 199
_EXTENDED_CAP = 499  # clearance violations and unconnected_items share this
_UNCONNECTED_ITEMS_CAP = _EXTENDED_CAP


def _cap_for_type(kind):
    """The per-type marker limit from the DRC engine, by JSON ``type`` name."""
    return _EXTENDED_CAP if kind == 'clearance' else _VIOLATION_TYPE_CAP

_NO_BOARD_REASON = ('no board to check: the spec did not resolve, so no board '
                    'was built')

# The finding type each board clause fails with.  These are the machine-readable
# names the registry catalogs; the clause id says *where*, the type says *what*.
_FAILURE_TYPE = {
    'F3_drc': 'drc_violation',
    'F4_fills': 'unfilled_zone',
    'F5_exports': 'export_incomplete',
    'F6_outline': 'outline_open',
    'F7_drill': 'drill_unclassified',
    'F8_pnp': 'pnp_mismatch',
    'F9_fabnotes': 'fabnotes_missing',
    'F11_board_thickness': 'board_thickness_mismatch',
    'F1_netlist_parity': 'netlist_mismatch',
    'R0_rule_set': 'rule_relaxed',
}

# Every detector a registry entry may name, with the runnable check behind it.
# ``validate_registry`` refuses any entry whose detector is not here, which is what
# turns "an entry with no detector is a bug" from prose into a test.
DETECTORS = {
    'erc_type': 'verify.erc reports an ERC violation with this type',
    'resolve_kind': 'libs.resolve reports a finding with this kind',
    'drc_type': 'kicad-cli pcb drc reports a violation with this type',
    'netlist_mismatch': 'verify.parity reports missing or extra netlist nodes',
    'outline_open': 'fab.gate.outline_closure reports an open Edge.Cuts outline',
    'unfilled_zone': 'fab.gate.zone_fill_state reports a zone with no filled polygon',
    'drill_unclassified': 'fab.gate.classify_drill reports a hole with no plated flag',
    'pnp_mismatch': 'fab.gate compares position-file rows to placed references',
    'export_incomplete': 'fab.export.check_export_set reports a missing required file',
    'fabnotes_missing': 'fab.gate checks fab-notes.md exists and matches the spec',
    'board_thickness_mismatch': 'fab.gate.board_thickness_clause compares the thickness '
                                'the board carries with the spec and with its own stack',
    'rule_relaxed': 'fab.gate.diff_rule_set reports a rule relaxed between runs',
}


class GateError(RuntimeError):
    """Raised when the gate cannot run at all.

    ``kind`` says how to report the failure under the exit-code contract:
    ``tooling`` (bad input, missing KiCad), ``findings`` (a resolved spec could
    not be drawn), or ``not_verified`` (a verdict tool ran but left no report).
    """

    def __init__(self, message, kind='tooling'):
        super().__init__(message)
        self.kind = kind


def _board_node(source):
    """Parse a board (path or text) into its root node, or raise :class:`GateError`."""
    if isinstance(source, Path):
        text = source.read_text(encoding='utf-8')
    elif isinstance(source, str) and not source.lstrip(' \t\r\n').startswith('('):
        text = Path(source).read_text(encoding='utf-8')
    else:
        text = source
    try:
        root = parse(text)
    except SExprError as error:
        raise GateError(f'not a KiCad board: {error}') from None
    if root.tag != 'kicad_pcb':
        raise GateError(f'not a KiCad board: root is <{root.tag}>')
    return root


def _load_json(source):
    """Read a JSON report from a path or text."""
    if isinstance(source, Path):
        text = source.read_text(encoding='utf-8')
    elif isinstance(source, str) and source.lstrip(' \t\r\n').startswith('{'):
        text = source
    else:
        text = Path(source).read_text(encoding='utf-8')
    return json.loads(text)


def _clause(identifier, title, kind):
    """A clause in its initial state: ``not_verified`` until something decides it."""
    return {
        'id': identifier,
        'title': title,
        'kind': kind,
        'status': 'not_verified',
        'detail': None,
        'reason': None,
        'waiver': None,
    }


def run_drc(board, outfile, cli=None, refill_zones=False, kicad_config_home=None, schematic_parity=False,
            save_board=False):
    """Run ``kicad-cli pcb drc``, writing a JSON report.  Returns ``(code, out, err)``.

    ``--severity-all`` and ``--exit-code-violations`` are passed so the report
    covers every severity and a dirty board exits non-zero; the caller reads the
    report rather than trusting the code, because a code of 5 also covers "the
    report could not be written".  ``--all-track-errors`` asks for every error
    per track; the JSON still caps each violation type's object list at 199 and
    ``unconnected_items`` at 499 (measured with the flag present), and
    :func:`parse_drc_report` flags a list that sits at its cap.

    ``refill_zones`` passes ``--refill-zones``: findings measured against a pour
    that predates the last copper change are measured against a stale cache, and
    a dangling verdict drawn from one can remove live copper.

    ``save_board`` (only with ``refill_zones``) passes ``--save-board``: KiCad
    writes the refilled board over ``board`` -- give it a copy.
    """
    if kicad_config_home is None:
        # A headless check must not initialize the user's desktop profile.
        # KiCad can fault when its default Documents folder is inaccessible.
        import tempfile
        with tempfile.TemporaryDirectory(prefix='kfr-drc-') as config:
            return run_drc(board, outfile, cli=cli, refill_zones=refill_zones,
                           kicad_config_home=config, schematic_parity=schematic_parity,
                           save_board=save_board)
    command = [
        str(cli or env.kicad_cli()), 'pcb', 'drc',
        '--output', str(outfile), '--format', 'json', '--units', 'mm',
        '--severity-all', '--exit-code-violations', '--all-track-errors',
    ]
    if refill_zones:
        command.append('--refill-zones')
        if save_board:
            command.append('--save-board')
    if schematic_parity:
        command.append('--schematic-parity')
    command.append(str(board))
    result = env.run_hidden(command, timeout=900, kicad_config_home=kicad_config_home,
                            crash_dialogs_suppressed=True)
    return result.returncode, result.stdout, result.stderr


def parse_drc_report(source):
    """Read a DRC JSON report into a flat, countable shape.

    One record per reported item, so two violations at different coordinates on
    the same object are two entries rather than one -- the same flattening
    ``verify/erc.py`` uses, for the same reason: the position is what a reader
    needs in order to go and look.

    Counts carry their own honesty flag: ``types_at_cap`` and
    ``unconnected_at_cap`` name the lists sitting at KiCad's truncation caps,
    and ``counts_reliable`` is false the moment any of them does.
    """
    document = _load_json(source)
    if not isinstance(document, dict):
        raise GateError('a DRC report must be a JSON object')

    violations = []
    objects_by_type = collections.Counter()
    for violation in document.get('violations') or ():
        if not isinstance(violation, dict):
            continue
        objects_by_type[violation.get('type')] += 1
        for index, item in enumerate(violation.get('items') or [{}]):
            if not isinstance(item, dict):
                item = {}
            violations.append({
                'severity': violation.get('severity'),
                'type': violation.get('type'),
                'description': violation.get('description'),
                'item': item.get('description'),
                'position': item.get('pos'),
                'item_ordinal': index,
            })
    unconnected = document.get('unconnected_items') or []

    # A count at exactly the known truncation cap is a lower bound, not a count.
    # It does not change the verdict (a capped non-empty list is still non-empty),
    # it changes how much trust the number earns: report it, don't smooth it over.
    # The cap counts violation objects, so it must be measured on objects -- a
    # type with 199 objects of two items each flattens to 398 and a count of the
    # flat list would sail past the trap (measured on a real board: three types
    # at exactly 199 objects, 598 flattened items).
    types_at_cap = sorted(kind for kind, count in objects_by_type.items()
                          if count == _cap_for_type(kind))
    unconnected_at_cap = len(unconnected) == _UNCONNECTED_ITEMS_CAP
    return {
        'kicad_version': document.get('kicad_version'),
        'source': document.get('source'),
        'schematic_parity': document.get('schematic_parity') or [],
        'violations': violations,
        'unconnected_items': unconnected,
        'count': len(violations),
        'unconnected_count': len(unconnected),
        'types_at_cap': types_at_cap,
        'unconnected_at_cap': unconnected_at_cap,
        'counts_reliable': not types_at_cap and not unconnected_at_cap,
        'ok': not violations and not unconnected,
    }


def _point(x, y):
    """A point rounded to 4 decimals, so float noise cannot fake an open outline."""
    try:
        return (round(float(x), 4), round(float(y), 4))
    except (TypeError, ValueError):
        return None


def _on_edge_cuts(item):
    layer = child(item, 'layer')
    if layer is None:
        return False
    return any(str(atom) == 'Edge.Cuts' for atom in atoms(layer))


def outline_closure(source):
    """Whether a board's Edge.Cuts outline is closed.

    Lines and arcs contribute their two endpoints; circles and rectangles are
    closed by themselves.  A closed outline has no endpoint of odd degree -- an
    open chain ends in two degree-1 vertices, and that is exactly what "open
    outline" means to a fabricator who cannot panel the board.
    """
    root = _board_node(source)
    edges = []
    for tag in ('gr_line', 'gr_arc'):
        for item in children(root, tag):
            if not _on_edge_cuts(item):
                continue
            start, end = child(item, 'start'), child(item, 'end')
            if start is None or end is None:
                continue
            first, second = atoms(start), atoms(end)
            if len(first) < 2 or len(second) < 2:
                continue
            point_a = _point(first[0], first[1])
            point_b = _point(second[0], second[1])
            if point_a is None or point_b is None or point_a == point_b:
                continue
            edges.append((point_a, point_b))

    closed_shapes = 0
    for tag in ('gr_circle', 'gr_rect'):
        closed_shapes += sum(1 for item in children(root, tag) if _on_edge_cuts(item))

    # A circle or rectangle on Edge.Cuts is closed by itself, but it does not close
    # the line/arc outline: an open line outline stays open beside a closed cut-out.
    # This checks endpoint degree only; it does not prove a manufacturable outline.
    degree = collections.Counter()
    for point_a, point_b in edges:
        degree[point_a] += 1
        degree[point_b] += 1
    open_endpoints = sorted(point for point, count in degree.items() if count % 2)
    return {'closed': bool(edges or closed_shapes) and not open_endpoints,
            'segments': len(edges), 'closed_shapes': closed_shapes,
            'open_endpoints': open_endpoints}


def zone_fill_state(source):
    """Count a board's zones and how many are unfilled.

    A zone is filled when KiCad has written a ``filled_polygon`` for it; an
    unfilled zone has none.  A board with no zones is ``ok`` vacuously -- there is
    nothing to fill, which is not the same as "the pours are fresh".
    """
    root = _board_node(source)
    # A rule area (``keepout``) is a zone that is never filled; it is not a pour.
    zones = [zone for zone in children(root, 'zone') if child(zone, 'keepout') is None]
    unfilled = [zone for zone in zones if child(zone, 'filled_polygon') is None]
    return {'zones': len(zones), 'unfilled': len(unfilled), 'ok': not unfilled}


def classify_drill(stats):
    """Whether every drilled hole is classified plated or non-plated.

    Read from the statistics report's ``drill_holes`` list, where each entry
    carries a ``plated`` boolean.  An unclassified hole is the one a fabricator
    cannot price or panel from, so the clause passes only when every hole says
    which kind it is.
    """
    if not isinstance(stats, dict) or not isinstance(stats.get('drill_holes'), list):
        # No drill list at all is missing evidence, not a verified board without holes.
        return {'holes': None, 'plated': None, 'npth': None, 'unclassified': None,
                'ok': None, 'reason': 'the statistics report has no drill_holes list'}
    holes = stats['drill_holes']
    plated = sum(1 for hole in holes if hole.get('plated') is True)
    non_plated = sum(1 for hole in holes if hole.get('plated') is False)
    unclassified = sum(1 for hole in holes if hole.get('plated') is None)
    return {'holes': len(holes), 'plated': plated, 'npth': non_plated,
            'unclassified': unclassified, 'ok': not unclassified}


def pos_references(pos_file):
    """The reference column of a pick-and-place CSV, one entry per data row (duplicates kept)."""
    try:
        with open(pos_file, encoding='utf-8', newline='') as stream:
            rows = list(csv.reader(stream))
    except OSError as error:
        raise GateError(f'{pos_file}: {error}') from None
    return [row[0].strip() for row in rows if row and row[0].strip() and row[0].strip() != 'Ref']


def placeable_references(board):
    """The references ``kicad-cli pcb export pos`` writes by default: every footprint with a
    Reference except those marked ``exclude_from_pos_files`` (DNP parts are included, as the
    export runs without ``--exclude-dnp``). Duplicates are kept."""
    root = _board_node(board)
    refs = []
    for footprint in children(root, 'footprint'):
        attr = child(footprint, 'attr')
        if attr is not None and 'exclude_from_pos_files' in [str(a) for a in attr[1:]]:
            continue
        ref = next((str(p[2]) for p in children(footprint, 'property')
                    if len(p) > 2 and p[1] == 'Reference'), '')
        if ref:
            refs.append(ref)
    return refs


def pnp_match(board, pos_file):
    """Compare the pick-and-place rows with the placeable footprints as multisets of
    references (not as counts): a swapped, missing or duplicated reference is a mismatch."""
    expected = collections.Counter(placeable_references(board))
    written = collections.Counter(pos_references(pos_file))
    missing = sorted((expected - written).elements())
    extra = sorted((written - expected).elements())
    return {'ok': not missing and not extra, 'placed_refs': sum(expected.values()),
            'pnp_rows': sum(written.values()), 'missing_in_pnp': missing[:50], 'unexpected_in_pnp': extra[:50]}


def pos_row_count(pos_file):
    """How many data rows a pick-and-place CSV has, ignoring the header."""
    try:
        with open(pos_file, encoding='utf-8', newline='') as stream:
            rows = list(csv.reader(stream))
    except OSError as error:
        raise GateError(f'{pos_file}: {error}') from None
    data = [row for row in rows if row and row[0].strip() != 'Ref']
    return len(data)


def extract_rule_set(project_dir, project):
    """The design rule set a project declares, for the rule-relaxation diff.

    Reads the numeric rules and netclasses from the ``.kicad_pro`` JSON, and the
    custom-rules ``.kicad_dru`` file (if present) as a hash -- its contents are
    s-expressions whose direction we do not parse, so any change to it is reported
    as "custom rules changed" and left for a human to review.
    """
    project_dir = Path(project_dir)
    result = {'rules': {}, 'netclasses': [], 'drc_severities': {},
              'custom_rules_sha256': None}
    project_path = project_dir / f'{project}.kicad_pro'
    if project_path.is_file():
        try:
            payload = json.loads(project_path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise GateError(f'{project_path}: {error}') from None
        design_settings = payload.get('board', {}).get('design_settings', {})
        result['rules'] = dict(design_settings.get('rules') or {})
        drc = design_settings.get('drc') or {}
        result['drc_severities'] = dict(drc.get('severities') or {})
        result['netclasses'] = list(payload.get('net_settings', {}).get('classes') or [])

    dru = project_dir / f'{project}.kicad_dru'
    if dru.is_file():
        result['custom_rules_sha256'] = evidence.digest(dru)
    return result


_NETCLASS_RELAX_FIELDS = ('clearance', 'track_width', 'via_diameter', 'via_drill',
                          'diff_pair_gap')


def _is_relaxation(rule_name, before, after):
    """Whether ``before`` -> ``after`` makes the named rule easier to pass.

    Minimums going down and maximums going up are relaxations.  A netclass field
    such as ``track_width`` or ``clearance`` is a minimum by meaning even though it
    does not carry the ``min_`` prefix, so those names are listed explicitly.
    Anything else -- a tightening, or a boolean flip -- is not, and a boolean flip
    would never reach here because both sides are compared numerically.
    """
    try:
        old = float(before)
        new = float(after)
    except (TypeError, ValueError):
        return False
    if rule_name.startswith('min') or rule_name in _NETCLASS_RELAX_FIELDS:
        return new < old
    if rule_name.startswith('max'):
        return new > old
    return False


def diff_rule_set(previous, current):
    """Relaxations between two rule sets -- the changes that could fake a pass.

    Returns a list of ``{rule, before, after}`` entries.  An empty list means
    nothing was relaxed.  A ``custom_rules`` change is reported alongside the
    directional relaxations because its direction is not parsed, only its hash.
    """
    previous = previous or {}
    current = current or {}
    relaxed = []

    before_rules = previous.get('rules') or {}
    after_rules = current.get('rules') or {}
    for name in sorted(set(before_rules) | set(after_rules)):
        before = before_rules.get(name)
        after = after_rules.get(name)
        if before is None:
            continue
        if after is None:
            # a rule that was set and is gone falls back to the engine default
            relaxed.append({'rule': name, 'before': before, 'after': None})
            continue
        if _is_relaxation(name, before, after):
            relaxed.append({'rule': name, 'before': before, 'after': after})

    before_classes = {c.get('name'): c for c in (previous.get('netclasses') or [])}
    after_classes = {c.get('name'): c for c in (current.get('netclasses') or [])}
    for name in sorted(before_classes):
        before = before_classes[name]
        after = after_classes.get(name)
        if after is None:
            # its nets fall back to the Default class
            relaxed.append({'rule': f'netclass {name}', 'before': 'present', 'after': None})
            continue
        for field in _NETCLASS_RELAX_FIELDS:
            old = before.get(field)
            new = after.get(field)
            if old is None:
                continue
            if new is None:
                relaxed.append({'rule': f'{name}.{field}', 'before': old, 'after': None})
                continue
            if _is_relaxation(field, old, new):
                relaxed.append({'rule': f'{name}.{field}', 'before': old, 'after': new})

    before_sev = previous.get('drc_severities') or {}
    after_sev = current.get('drc_severities') or {}
    for check in sorted(set(before_sev) | set(after_sev)):
        old = before_sev.get(check)
        new = after_sev.get(check)
        if old is None or new is None:
            continue
        if _SEVERITY_RANK.get(new, -1) < _SEVERITY_RANK.get(old, -1):
            relaxed.append({'rule': f'drc_severity.{check}', 'before': old, 'after': new})

    old_hash = previous.get('custom_rules_sha256')
    new_hash = current.get('custom_rules_sha256')
    if old_hash and new_hash and old_hash != new_hash:
        relaxed.append({'rule': 'custom_rules', 'before': old_hash[:16] + '...',
                        'after': new_hash[:16] + '...'})
    return relaxed


def load_waivers(path):
    """Read a waivers file, or return ``[]`` when there is not one.

    Each waiver must name an estimate clause and carry ``reason``,
    ``authorized_by`` and ``date`` -- all non-empty.  A waiver that names a hard
    clause, or that is missing any of the three, is refused rather than applied,
    because a malformed waiver is exactly the kind of thing that would otherwise
    let ``fabrication_ready`` flip true without a human actually deciding.
    """
    path = Path(path)
    if not path.is_file():
        return []
    try:
        document = spec_module.parse_document(path.read_text(encoding='utf-8'),
                                              source=str(path))
    except (spec_module.SpecError, OSError) as error:
        raise GateError(f'{path}: {error}') from None
    entries = document.get('waivers')
    if entries is None:
        return []
    if not isinstance(entries, list):
        raise GateError(f'{path}: "waivers" must be a list')

    waivers = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise GateError(f'{path}: each waiver must be a mapping')
        clause = entry.get('clause')
        if clause not in _ESTIMATE_CLAUSES:
            raise GateError(f'{path}: {clause!r} is not a waiverable clause; '
                            f'only estimates ({", ".join(sorted(_ESTIMATE_CLAUSES))}) '
                            f'can be waived')
        for field in ('reason', 'authorized_by', 'date'):
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                raise GateError(f'{path}: waiver for {clause} is missing {field!r}; '
                                f'a waiver needs a reason, an authorized_by and a date')
        waivers.append({'clause': clause, 'reason': entry['reason'].strip(),
                        'authorized_by': entry['authorized_by'].strip(),
                        'date': entry['date'].strip()})
    return waivers


def apply_waivers(clauses, waivers):
    """Apply waivers to their clauses; returns the list of clauses that changed.

    A waiver only moves a clause out of ``not_verified``.  It never changes a
    hard clause, and it never changes a ``pass`` or ``fail`` -- a failing DRC is
    a fact, not something a waiver can wave away.
    """
    by_id = {clause['id']: clause for clause in clauses}
    changed = []
    for waiver in waivers:
        clause = by_id.get(waiver['clause'])
        if clause is None or clause['status'] != 'not_verified' or clause.get('kind') == 'hard':
            # a hard clause is decided by evidence, never by a waiver (the docstring's
            # promise; before 2026-11-27 the kind was not checked here)
            continue
        clause['status'] = 'waived'
        clause['waiver'] = {
            'reason': waiver['reason'],
            'authorized_by': waiver['authorized_by'],
            'date': waiver['date'],
        }
        changed.append(clause['id'])
    return changed


def load_registry(path):
    """Read ``checks/registry.yaml`` into a list of failure-mode entries."""
    path = Path(path)
    try:
        document = spec_module.parse_document(path.read_text(encoding='utf-8'),
                                              source=str(path))
    except (spec_module.SpecError, OSError) as error:
        raise GateError(f'{path}: {error}') from None
    entries = document.get('failure_modes')
    if entries is None:
        return []
    if not isinstance(entries, list):
        raise GateError(f'{path}: "failure_modes" must be a list')
    return entries


def load_evidence_registry(path):
    """Read the ``evidence_failure_modes`` section of ``checks/registry.yaml``.

    A separate section on purpose: these rows judge *claims about work*, not
    the board, so they carry no gate clause and never move an exit code.
    """
    path = Path(path)
    try:
        document = spec_module.parse_document(path.read_text(encoding='utf-8'),
                                              source=str(path))
    except (spec_module.SpecError, OSError) as error:
        raise GateError(f'{path}: {error}') from None
    entries = document.get('evidence_failure_modes')
    if entries is None:
        return []
    if not isinstance(entries, list):
        raise GateError(f'{path}: "evidence_failure_modes" must be a list')
    return entries


def validate_evidence_registry(entries):
    """Integrity for the evidence rows: every one names a runnable check.

    The detectors live in ``src/kicad_fusion/audit.py``, not here -- they
    judge scripts and reports, not boards.  A row with no clause is fine;
    a row with no detector is a bug, exactly as above.
    """
    problems = []
    seen = set()
    for entry in entries:
        identifier = entry.get('id') if isinstance(entry, dict) else None
        if not isinstance(entry, dict):
            problems.append({'entry': entry, 'problem': 'not a mapping'})
            continue
        for field in ('id', 'description', 'detector', 'match'):
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                problems.append({'entry': identifier, 'problem': f'missing {field!r}'})
        if identifier is not None:
            if identifier in seen:
                problems.append({'entry': identifier, 'problem': 'duplicate id'})
            seen.add(identifier)
        detector = entry.get('detector')
        if detector and detector not in audit.DETECTORS:
            problems.append({'entry': identifier,
                             'problem': f'unknown detector {detector!r}'})
    return problems


def validate_registry(entries):
    """Problems in a registry -- every entry must name a runnable detector.

    Returns a list of ``{entry, problem}``.  An empty list means the registry is
    well-formed: every entry names a detector that exists here, and carries the
    fields a finding needs to be matched against it.
    """
    problems = []
    seen = set()
    for entry in entries:
        identifier = entry.get('id') if isinstance(entry, dict) else None
        if not isinstance(entry, dict):
            problems.append({'entry': entry, 'problem': 'not a mapping'})
            continue
        for field in ('id', 'description', 'detector', 'match', 'clause'):
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                problems.append({'entry': identifier, 'problem': f'missing {field!r}'})
        if identifier is not None:
            if identifier in seen:
                problems.append({'entry': identifier, 'problem': 'duplicate id'})
            seen.add(identifier)
        detector = entry.get('detector')
        if detector and detector not in DETECTORS:
            problems.append({'entry': identifier,
                             'problem': f'unknown detector {detector!r}'})
    return problems


def _group(records, clause, key, sample_key=('description', 'item')):
    """Group findings by ``key``; one entry per distinct value, with a count."""
    counts = collections.Counter()
    samples = {}
    for record in records:
        kind = record.get(key) or 'unknown'
        counts[kind] += 1
        if kind not in samples:
            for field in sample_key:
                if record.get(field):
                    samples[kind] = record.get(field)
                    break
            else:
                samples[kind] = None
    return [{'clause': clause, 'type': kind, 'count': count, 'detail': samples[kind]}
            for kind, count in sorted(counts.items())]


def _synthesize(loaded, outdir, cli):
    """Run spec -> schematic -> KiCad's two verdicts; return the artifacts.

    Raises :class:`GateError` with a ``kind`` matching ``kfr synth sch``'s exit
    code: a resolved spec that cannot be drawn is ``findings``; a verdict tool
    that ran but left no readable report is ``not_verified``; everything else that
    stops the run is ``tooling``.
    """
    try:
        symbols = resolve.symbol_index_for(loaded)
        result = resolve.resolve(loaded, symbols=symbols)
    except (resolve.ResolutionError, env.ConfigError, OSError, ValueError) as error:
        raise GateError(str(error)) from None
    if not result['ok']:
        return {'resolved': False, 'resolution': result}

    try:
        model, summary = design.build_model(loaded, result, symbols)
    except (design.DesignError, RuntimeError, ValueError) as error:
        raise GateError(f'the resolved spec could not be drawn: {error}',
                        kind='findings') from None

    try:
        written = design.emit(model, outdir)
    except (OSError, RuntimeError, ValueError) as error:
        raise GateError(f'could not write the schematic: {error}') from None

    netlist = outdir / f'{summary["project"]}.net.xml'
    code, out, err = parity.export_netlist(written['schematic'], netlist, cli=cli)
    if code != 0:
        raise GateError(f'KiCad could not read the schematic (exit {code}): '
                        f'{(out + err).strip()[-800:]}', kind='not_verified')

    intended = parity.Netlist(
        parity.nodes_from_pairs([(f'/{net}', ref, pin)
                                 for net, ref, pin in resolve.intended_nodes(result)]),
        {}, {})
    try:
        comparison = parity.compare(intended, netlist, check_components=False)
    except (parity.NetlistError, OSError, ValueError) as error:
        raise GateError(f'parity: {error}') from None

    erc_report = outdir / f'{summary["project"]}.erc.json'
    erc_code, erc_out, erc_err = erc.run_erc(written['schematic'], erc_report, cli=cli)
    erc_unverified = not erc_report.is_file()
    parsed = None
    if not erc_unverified:
        try:
            parsed = erc.parse_erc_report(erc_report)
        except (erc.ErcError, OSError) as error:
            raise GateError(f'could not read the ERC report: {error}',
                            kind='not_verified') from None

    return {
        'resolved': True,
        'resolution': result,
        'summary': summary,
        'written': written,
        'netlist_path': netlist,
        'parity_ok': comparison.ok,
        'parity_summary': comparison.summary(),
        'parity_report': comparison.report(limit=20),
        'erc_path': erc_report,
        'erc': parsed,
        'erc_unverified': erc_unverified,
    }


def board_thickness_clause(board, stated_mm):
    """F11: the board carries the thickness the spec states -- and the spec states one.

    Three outcomes, and the middle one is the reason the clause exists:

    * ``pass`` -- the spec states a thickness and the board file carries it.
    * ``not_verified`` -- the spec states none.  The board was still written, with
      the engine default spelled out, and that default is nobody's decision.  The
      clause is hard, so no waiver moves it: the way through is a person stating
      ``board_thickness_mm`` in the spec.
    * ``fail`` -- the board carries another value than the spec states, or its
      detailed stack sums to another total than its own general thickness.

    A stated thickness is the designer's requirement.  Whether a fabricator will
    build that stack is a different fact, and stays with the estimate clauses.
    """
    clause = _clause('F11_board_thickness', 'board thickness stated', 'hard')
    try:
        declared = board_thickness.read(Path(board))
    except (board_thickness.BoardThicknessError, OSError) as error:
        raise GateError(f'board thickness could not be read: {error}') from None
    carried = declared['general_mm']
    stack_sum = declared['stackup']['sum_mm'] if declared['stackup'] else None
    clause['detail'] = {
        'spec_mm': stated_mm, 'board_general_mm': carried, 'board_stack_sum_mm': stack_sum,
        'engine_default_mm': board_thickness.ENGINE_DEFAULT_MM,
        'origin': 'spec' if stated_mm is not None else 'engine_default',
    }

    def same(a, b):
        return (a is not None and b is not None
                and abs(float(a) - float(b)) <= board_thickness.TOLERANCE_MM)

    if declared['consistent'] is False:
        clause['status'] = 'fail'
        clause['detail']['reason'] = (f'the board stack sums to {stack_sum} mm, its '
                                      f'general thickness is {carried} mm')
    elif stated_mm is None:
        clause['reason'] = (
            'the spec states no board_thickness_mm; the board carries '
            + ('no thickness' if carried is None else f'{carried} mm')
            + (', the engine default' if same(carried, board_thickness.ENGINE_DEFAULT_MM)
               else '') + ', which nobody decided')
    elif same(carried, stated_mm):
        clause['status'] = 'pass'
    else:
        clause['status'] = 'fail'
        clause['detail']['reason'] = (f'the spec states {stated_mm} mm, the board '
                                      f'carries {carried} mm')
    return clause


def _board_clauses(board, outdir, project, cli, fabnotes=None, stated_thickness_mm=None):
    """Run every board clause against a real board; return ``(clauses, artifacts)``.

    ``artifacts`` collects the paths the manifest must hash-bind -- the board, the
    DRC report and the export set -- so a report can never be read against a board
    that moved after it was checked.
    """
    clauses = []

    drc_report = outdir / 'fab' / f'{project}-drc.json'
    drc_report.parent.mkdir(parents=True, exist_ok=True)
    run_drc(board, drc_report, cli=cli)
    if not drc_report.is_file():
        raise GateError('DRC produced no report; the board is unverified, not clean',
                        kind='not_verified')
    drc = parse_drc_report(drc_report)
    clauses.append(_clause('F3_drc', 'DRC clean', 'hard'))
    clauses[-1]['status'] = 'pass' if drc['ok'] else 'fail'
    clauses[-1]['detail'] = {'violations': drc['count'],
                             'unconnected_items': drc['unconnected_count'],
                             'counts_reliable': drc['counts_reliable'],
                             'types_at_cap': drc['types_at_cap'],
                             'unconnected_at_cap': drc['unconnected_at_cap']}
    # The DRC's own violations become findings by type (the registry matches DRC
    # types such as ``clearance`` and ``unconnected_items`` on clause F3_drc).
    drc_findings = _group(drc['violations'], 'F3_drc', 'type')
    if drc['unconnected_count']:
        drc_findings.append({'clause': 'F3_drc', 'type': 'unconnected_items',
                             'count': drc['unconnected_count'], 'detail': None})
    clauses[-1]['_findings'] = drc_findings

    clauses.append(_clause('F4_fills', 'fresh fills', 'hard'))
    fill_state = zone_fill_state(board)
    clauses[-1]['status'] = 'pass' if fill_state['ok'] else 'fail'
    clauses[-1]['detail'] = fill_state

    exports = export_module.export_set(board, outdir / 'fab', cli=cli)
    completeness = export_module.check_export_set(exports)
    clauses.append(_clause('F5_exports', 'export set complete', 'hard'))
    clauses[-1]['status'] = 'pass' if completeness['ok'] else 'fail'
    clauses[-1]['detail'] = {'produced': completeness['produced'],
                             'missing': completeness['missing']}

    clauses.append(_clause('F6_outline', 'closed outline', 'hard'))
    outline = outline_closure(board)
    clauses[-1]['status'] = 'pass' if outline['closed'] else 'fail'
    clauses[-1]['detail'] = outline

    stats_doc = _load_json(exports['stats']['output'])
    clauses.append(_clause('F7_drill', 'drill classified PTH/NPTH', 'hard'))
    drill = classify_drill(stats_doc)
    clauses[-1]['status'] = 'not_verified' if drill['ok'] is None else ('pass' if drill['ok'] else 'fail')
    clauses[-1]['reason'] = drill.get('reason')
    clauses[-1]['detail'] = drill

    clauses.append(_clause('F8_pnp', 'PnP rows equal placed refs', 'hard'))
    match = pnp_match(board, exports['pos']['output'])
    clauses[-1]['status'] = 'pass' if match['ok'] else 'fail'
    clauses[-1]['detail'] = match

    clauses.append(_clause('F9_fabnotes', 'fab notes present', 'hard'))
    notes = outdir / 'fab-notes.md'
    # The clause means "the designer's fabrication notes travel with the export
    # set", so presence alone is not the test -- an emitter that could write the
    # file itself would make the clause unfailable (the old defect).  It passes
    # only when the file is byte-identical to the notes the spec named; without
    # spec notes it fails, and a stale file from an earlier run cannot rescue it.
    if fabnotes is None:
        clauses[-1]['status'] = 'fail'
        clauses[-1]['detail'] = {'present': notes.is_file(),
                                 'reason': 'the spec names no fab notes'}
    else:
        matches = notes.is_file() and \
            notes.read_bytes() == fabnotes.encode('utf-8')
        clauses[-1]['status'] = 'pass' if matches else 'fail'
        clauses[-1]['detail'] = {'path': str(notes), 'present': notes.is_file(),
                                 'matches_spec': matches}

    # informational: it records counts and checks nothing, so it neither passes nor fails
    clauses.append(_clause('F10_geometry', 'geometry audits recorded', 'info'))
    clauses[-1]['status'] = 'recorded'
    clauses[-1]['detail'] = {
        # A sum built from capped lists is a lower bound; say so beside it.
        'drc_checked_items': drc['count'] + drc['unconnected_count'],
        'drc_checked_items_is_lower_bound': not drc['counts_reliable'],
        'pads': stats_doc.get('pads'),
        'vias': stats_doc.get('vias'),
        'components': stats_doc.get('components'),
    }

    clauses.append(board_thickness_clause(board, stated_thickness_mm))

    artifact_paths = [board, drc_report]
    for block in exports.values():
        artifact_paths.extend(Path(path) for path in block.get('files') or [])
    return clauses, artifact_paths


def _estimate_clauses():
    """The five clauses that are estimates by nature, never checked by this module."""
    def estimate(identifier, title, reason):
        return {'id': identifier, 'title': title, 'kind': 'estimate',
                'status': 'not_verified', 'detail': None, 'reason': reason,
                'waiver': None}

    return {
        'N1_impedance': estimate('N1_impedance', 'impedance (controlled)',
                                 'no fabricator-confirmed dielectric stack to compute from'),
        'N2_ampacity': estimate('N2_ampacity', 'ampacity',
                                'copper weight and thermal environment not confirmed'),
        'N3_thermal': estimate('N3_thermal', 'thermal',
                               'no thermal simulation or measured junction temperatures'),
        'N4_assembly_dfm': estimate('N4_assembly_dfm', 'assembly DFM',
                                    'no assembly house review'),
        'N5_mechanical_fit': estimate('N5_mechanical_fit', 'mechanical fit',
                                      'no enclosure or mechanical check'),
    }


def rule_source_clause(profile_name):
    """``R1_rule_source``: the board's design rules come from a rule profile a person named.

    A hard clause, decided by the owner 2026-11-27: without a profile the synthesized board's
    rules are the tool's own choice and the clause stays not_verified -- a draft can be built
    and reviewed, but no waiver can make it fabrication-ready. A named profile with a value no
    fabricator minimum confirms is not_verified as well."""
    clause = _clause('R1_rule_source', 'design rules from a named rule profile', 'hard')
    if not profile_name:
        clause['reason'] = ('the spec names no rule_profile: the design rules of the board were chosen by the '
                            'synthesis tool, not by a fabricator or the project')
        return clause
    from .. import rules as rule_module
    profile = json.loads(rule_module.PROFILES.read_text(encoding='utf-8'))['profiles'][profile_name]
    unconfirmed = sorted(k for k in rule_module.RULE_KEYS if not profile['rules'][k]['confirmed'])
    clause['detail'] = {'rule_profile': profile_name, 'unconfirmed': unconfirmed}
    if unconfirmed:
        clause['reason'] = 'rule profile %s has values no published fabricator minimum confirms: %s' % (
            profile_name, ', '.join(unconfirmed))
    else:
        clause['status'] = 'pass'
    return clause


def verdict(clauses, findings):
    """``(not_verified ids, exit code, fabrication_ready)``; adds missing findings in place.

    Invariant: a failed clause is always a finding.  A clause that failed without a
    mapped finding type (a new clause, a missed map entry) still blocks readiness,
    under the generic type ``clause_failed``; a waiver never touches a failed clause.
    """
    covered = {finding['clause'] for finding in findings}
    for clause in clauses:
        clause.pop('_findings', None)
        if clause['status'] == 'fail' and clause['id'] not in covered:
            findings.append({'clause': clause['id'],
                             'type': _FAILURE_TYPE.get(clause['id'], 'clause_failed'),
                             'count': 1, 'detail': clause['detail']})
            covered.add(clause['id'])
    not_verified = [clause['id'] for clause in clauses if clause['status'] == 'not_verified']
    if findings:
        code = EXIT_FINDINGS
    elif not_verified:
        code = EXIT_NOT_VERIFIED
    else:
        code = EXIT_OK
    return not_verified, code, not findings and not not_verified


RULE_BASELINE = 'rule-baseline.json'


def _read_baseline(outdir):
    """``(rule set or None, problem or None)``: the rule set the next run is compared with.

    Kept in ``rule-baseline.json``, which only a run whose rule clause passed writes, so a
    failed or erroring run can never erase it.  A manifest of an older run is read when no
    baseline file exists yet.  A file that exists but cannot be read is a problem: the
    comparison is then not verified, never a silent first run."""
    outdir = Path(outdir)
    for path, key in ((outdir / RULE_BASELINE, None), (outdir / 'fabrication_manifest.json', 'rule_set')):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            return None, f'{path.name} is unreadable: {error}'
        if not isinstance(data, dict):
            return None, f'{path.name} holds no rule set'
        if data.get('baseline_problem'):
            return None, str(data['baseline_problem'])
        rules = data.get(key) if key else data
        if not isinstance(rules, dict):
            return None, f'{path.name} holds no rule set'
        return rules, None
    return None, None


def _preserve_rule_baseline(outdir):
    """Migrate legacy evidence before a failed run can overwrite its manifest.

    An existing run without readable rules leaves a durable not_verified marker,
    not a new baseline. Exclusive creation never replaces a concurrent baseline.
    """
    outdir = Path(outdir)
    target = outdir / RULE_BASELINE
    if target.exists() or not (outdir / 'fabrication_manifest.json').exists():
        return
    rules, problem = _read_baseline(outdir)
    data = {'baseline_problem': problem} if problem else rules
    try:
        with target.open('x', encoding='utf-8') as stream:
            json.dump(data, stream, indent=2)
    except FileExistsError:
        pass
    except OSError as error:
        raise GateError('Cannot preserve previous rule baseline: ' + str(error)) from error


def _rule_clause(previous, current, problem=None):
    """The doctrine clause: nothing was relaxed between runs.

    On the first run there is no previous rule set to relax, so the clause passes
    by recording the baseline.  On a later run a relaxation is a finding, and it is
    reported with the exact rule and its before/after so a human can see what moved.
    """
    clause = _clause('R0_rule_set', 'rule set not relaxed', 'hard')
    if problem:
        clause['reason'] = problem
        clause['detail'] = {'relaxations': []}
        return clause
    relaxations = diff_rule_set(previous, current)
    clause['status'] = 'fail' if relaxations else 'pass'
    clause['detail'] = {'relaxations': relaxations}
    return clause


def summarize(manifest):
    """One line for a progress log, in the same shape the rest of the CLI prints."""
    statuses = collections.Counter(c['status'] for c in manifest.get('clauses', []))
    bits = [f'{count} {status}' for status, count in sorted(statuses.items())]
    return (f'gate fab   fabrication_ready={manifest.get("fabrication_ready")} '
            f'({", ".join(bits) or "no clauses"})')


def _run_gate(loaded, outdir, waivers_path, cli, registry):
    """The gate itself, given an already-loaded spec.  Returns ``(manifest, code)``."""
    project = loaded['project']
    try:
        cli = cli or env.kicad_cli()
    except env.ConfigError as error:
        raise GateError(str(error)) from None

    waivers = load_waivers(waivers_path)
    artifacts = _synthesize(loaded, outdir, cli)

    # -- synthesize the board -------------------------------------------------
    # The board is part of the gate: a fabrication-ready claim is about a routed
    # board, not just a schematic.  Built from the same resolution the schematic
    # half used, so the two halves cannot disagree about a pin number.
    if artifacts['resolved']:
        try:
            board_model = board_module.build_board(loaded, artifacts['resolution'])
            kicad_pcb.write_board(board_model, outdir,
                                  fabnotes=loaded.get('fabnotes_text'))
        except (board_module.BoardError, kicad_pcb.SynthesisRuleError) as error:
            raise GateError(f'the board could not be routed: {error}',
                            kind='findings') from None
        except (OSError, RuntimeError, ValueError) as error:
            raise GateError(f'could not write the board: {error}') from None

    clauses = []
    findings = []

    # -- schematic clauses ---------------------------------------------------
    if artifacts['resolved']:
        parity_clause = _clause('F1_netlist_parity', 'netlist parity', 'hard')
        parity_clause['status'] = 'pass' if artifacts['parity_ok'] else 'fail'
        parity_clause['detail'] = {'summary': artifacts['parity_summary'],
                                   'report': artifacts['parity_report']}
        clauses.append(parity_clause)
        if not artifacts['parity_ok']:
            findings.append({'clause': 'F1_netlist_parity', 'type': 'netlist_mismatch',
                             'count': 1, 'detail': artifacts['parity_summary']})

        erc_clause = _clause('F2_erc', 'ERC clean', 'hard')
        if artifacts['erc_unverified']:
            erc_clause['status'] = 'not_verified'
            erc_clause['reason'] = 'ERC ran but left no readable report'
        elif artifacts['erc']['ok']:
            erc_clause['status'] = 'pass'
            erc_clause['detail'] = {'count': 0}
        else:
            erc_clause['status'] = 'fail'
            erc_clause['detail'] = {'count': artifacts['erc']['count'],
                                    'by_severity': artifacts['erc']['by_severity']}
            findings.extend(_group(artifacts['erc']['violations'], 'F2_erc', 'type'))
        clauses.append(erc_clause)
    else:
        clauses.append(_clause('F1_netlist_parity', 'netlist parity', 'hard'))
        clauses.append(_clause('F2_erc', 'ERC clean', 'hard'))
        for clause in clauses[-2:]:
            clause['reason'] = 'the spec did not resolve, so no schematic was drawn'
        findings.extend(_group(artifacts['resolution']['findings'], 'F0_resolve', 'kind',
                               sample_key=('detail',)))

    # -- board clauses -------------------------------------------------------
    board = outdir / f'{project}.kicad_pcb'
    board_artifacts = []
    stackup_report = None
    if board.is_file():
        board_clauses, board_artifacts = _board_clauses(
            board, outdir, project, cli, fabnotes=loaded.get('fabnotes_text'),
            stated_thickness_mm=loaded.get('board_thickness_mm'))
        clauses.extend(board_clauses)
        stackup_report = stackup.read_stackup(board)
        # Where the thickness in that report came from: the spec, or nobody.
        stackup_report['board_thickness_origin'] = board_thickness.declaration(
            loaded.get('board_thickness_mm'))
        for clause in board_clauses:
            own = clause.pop('_findings', None)
            if clause['status'] != 'fail':
                continue
            if own:
                findings.extend(own)
            elif clause['id'] in _FAILURE_TYPE:
                findings.append({'clause': clause['id'],
                                 'type': _FAILURE_TYPE[clause['id']],
                                 'count': 1, 'detail': clause['detail']})
    else:
        for identifier, title in _BOARD_CLAUSES:
            clause = _clause(identifier, title, 'hard')
            clause['reason'] = _NO_BOARD_REASON
            clauses.append(clause)

    # -- rule source ---------------------------------------------------------
    clauses.append(rule_source_clause(loaded.get('rule_profile')))

    # -- estimate clauses ----------------------------------------------------
    estimate = _estimate_clauses()
    apply_waivers(list(clauses) + list(estimate.values()), waivers)
    clauses.extend(estimate.values())

    # -- rule-set doctrine clause ---------------------------------------------
    current_rules = extract_rule_set(outdir, project)
    previous_manifest = outdir / 'fabrication_manifest.json'
    previous_rules, baseline_problem = _read_baseline(outdir)
    rule_clause = _rule_clause(previous_rules, current_rules, baseline_problem)
    clauses.append(rule_clause)
    for relaxation in rule_clause['detail']['relaxations']:
        findings.append({'clause': 'R0_rule_set', 'type': 'rule_relaxed',
                         'count': 1, 'detail': relaxation})

    # -- verdict ---------------------------------------------------------------
    not_verified, exit_code, fabrication_ready = verdict(clauses, findings)

    # -- registry cross-reference ---------------------------------------------
    detected, unmapped = [], []
    if registry:
        by_key = {}
        for entry in registry:
            if isinstance(entry, dict) and entry.get('clause') and entry.get('match'):
                by_key.setdefault((entry['clause'], entry['match']), []).append(entry.get('id'))
        for finding in findings:
            matches = by_key.get((finding['clause'], finding['type']))
            if matches:
                detected.extend(matches)
            else:
                unmapped.append({'clause': finding['clause'], 'type': finding['type']})

    # -- bindings -------------------------------------------------------------
    bound_paths = []
    if artifacts['resolved']:
        bound_paths.extend([artifacts['written']['schematic'], artifacts['netlist_path']])
        if artifacts['erc_path'].is_file():
            bound_paths.append(artifacts['erc_path'])
    bound_paths.extend(board_artifacts)

    manifest = {
        'project': project,
        'tool': {'kicad_version': env.kicad_version(), 'kicad_cli': str(cli)},
        'stage': 'gate.fab',
        'fabrication_ready': fabrication_ready,
        'exit_code': exit_code,
        'clauses': clauses,
        'findings': findings,
        'not_verified': not_verified,
        'waivers': [clause['waiver'] for clause in clauses if clause['status'] == 'waived'],
        'failure_modes_detected': sorted(set(detected)),
        'failure_modes_unmapped': unmapped,
        'stackup': stackup_report,
        'rule_set': current_rules,
        'inputs': {'spec': {'path': loaded['path'],
                            'sha256': evidence.digest(loaded['path'])}},
    }
    try:
        manifest['bindings'] = evidence.bind(outdir, [Path(p) for p in bound_paths])
    except evidence.EvidenceError as error:
        raise GateError(str(error)) from None

    io.write_json(previous_manifest, manifest)
    if rule_clause['status'] == 'pass':
        # only a run that relaxed nothing moves the baseline forward
        io.write_json(outdir / RULE_BASELINE, current_rules)
    return manifest, exit_code


def run_gate(spec_path, outdir=None, waivers_path=None, cli=None, registry=None):
    """Run the fabrication gate on a spec.  Returns ``(manifest, exit_code)``.

    The manifest is written to ``<outdir>/fabrication_manifest.json`` and returned,
    so the caller can print it and a later reader can re-check its bindings.  The
    exit code is the contract: ``2`` tooling, ``5`` findings, ``6`` not_verified,
    ``0`` fabrication-ready.

    ``registry``, when given, is the list of failure-mode entries from
    ``checks/registry.yaml``; each finding is matched against it so the manifest can
    name which failure modes were observed and which findings are unmapped.
    """
    spec_path = Path(spec_path)
    try:
        loaded = spec_module.load_spec(spec_path)
    except (spec_module.SpecError, OSError) as error:
        raise GateError(f'bad spec: {error}') from None

    outdir = Path(outdir) if outdir else spec_path.with_suffix('')
    outdir.mkdir(parents=True, exist_ok=True)
    if waivers_path is None:
        waivers_path = spec_path.parent / 'waivers.yaml'

    # Do this outside the failure-manifest handler: if preservation itself fails,
    # the original evidence must remain intact.
    _preserve_rule_baseline(outdir)
    try:
        try:
            return _run_gate(loaded, outdir, waivers_path, cli, registry)
        except export_module.ExportError as error:
            # an export that failed is a tooling failure (exit 2), never a traceback
            raise GateError(f'export failed: {error}') from None
    except GateError as error:
        code = _KIND_TO_CODE.get(error.kind, EXIT_TOOLING)
        manifest = {
            'project': loaded['project'],
            'tool': {'kicad_version': env.kicad_version()},
            'stage': 'gate.fab',
            'fabrication_ready': False,
            'exit_code': code,
            'error': str(error),
            'clauses': [],
            'findings': [],
            'not_verified': [],
            'waivers': [],
        }
        try:
            io.write_json(outdir / 'fabrication_manifest.json', manifest)
        except (OSError, RuntimeError):
            pass
        return manifest, code

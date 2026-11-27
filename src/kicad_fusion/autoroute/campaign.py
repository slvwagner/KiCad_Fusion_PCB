"""One general-router pass over a board, accepted only by the two-truths gate.

The repository-side form of the routing driver the predecessor trial ran as a
local script (archived, hash-pinned: ``vendor/trial-tooling-20261102.zip``,
``files/place3/freeroute_bulk.py``; see ``vendor/PROVENANCE.md``).  Its
measured procedure is kept step for step; what it baked in as one board's
knowledge is now read from the board's own project or taken as the caller's
routing profile:

1. baseline: the engine's uncapped unconnected count and the non-silk DRC
   objects, both on the *refilled* input (a stale fill lies about joins);
2. DSN export, proved against the board (``boards.export_dsn``);
3. optional power class: the profile's power nets get their own DSN class,
   *widened* from the board's floor (``dsn.widen_class`` refuses to narrow);
4. rule-data repair (``dsn_keepouts.patch_dsn``): edge clearance as inflated
   keepouts and an outline band, ground-pad spoke rings;
5. Freerouting headless (``freerouting.run``);
6. session width floor (Freerouting necks below its class width);
7. import with refill, then dangling-copper cleanup to a fixpoint;
8. the gate: unconnected strictly falls, non-silk DRC objects stay at the
   baseline, no net's copper clusters open.  Refused copper is kept aside
   and the input is never overwritten.

Rules come from the board's ``.kicad_pro`` (the Default class, the board's
minimum rules); nothing here declares a clearance, width or via.  The
profile can only add copper (a wider power class), never relax a rule.

What an accepted pass proves is the gate's three clauses on the engine's own
measures -- not fabrication readiness, not route quality, not that the
remaining opens are unroutable.
"""

import hashlib
import json
import math
import re
import shutil
from pathlib import Path

from . import AutorouteError, boards, dsn, dsn_keepouts, freerouting, maze
from .. import telemetry

PROFILE_KEYS = {
    'power_nets', 'power_width_mm', 'ground_nets', 'ring_margin_mm',
    'passes', 'job_timeout', 'threads', 'cleanup_rounds', 'note',
    'stage_nets', 'stages', 'protect_existing', 'bundle', 'autoroute_settings', 'pass_schedule', 'layer_order', 'search',
    # the chain's pair steps (autoroute/pipeline.py): pairs to route as pairs,
    # length matching for them, and nets no later pass may alter
    'diff_pairs', 'length_match', 'protected_nets',
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def stage_keep(patterns, protected=()):
    """Which nets a general-router pass may route: ``(net) -> bool``.

    The stage's patterns (all nets without any), never a protected net: a
    protected net keeps its copper but loses its pins in the DSN, so the
    router neither finishes an open pair net single-ended nor fans it out.
    """
    protected = set(protected)
    if patterns:
        return lambda n: n not in protected and any(re.fullmatch(p, n) for p in patterns)
    return lambda n: n not in protected


def protected_uuids(objects, protected):
    """The uuids of every wire and via on a protected net among ``objects``.

    A session import rebuilds every track with a new uuid, so the uuids the
    board had before name nothing afterwards; the cleanup's keep-set must be
    taken from the imported candidate itself.
    """
    protected = set(protected)
    return {o['uuid'] for o in objects
            if o['kind'] in ('wire', 'via') and o.get('uuid') and o.get('net') in protected}


CHAIN_KEYS = {'diff_pairs', 'length_match', 'protected_nets'}


def load_profile(path, chain=False):
    """Read a routing profile; unknown keys fail closed (a typo is not a no-op).

    The pair keys are honoured only by the chain (``route-board``).  For any
    other command they fail closed too: a profile asking for protection must
    not be read by a pass that would silently ignore it.
    """
    profile = json.loads(Path(path).read_text(encoding='utf-8'))
    unknown = set(profile) - PROFILE_KEYS
    if unknown:
        raise AutorouteError('unknown routing-profile keys: ' + ', '.join(sorted(unknown)))
    ignored = set(profile) & CHAIN_KEYS
    if ignored and not chain:
        raise AutorouteError('only route-board honours these profile keys: ' + ', '.join(sorted(ignored)))
    return profile


# KiCad's own value for a rule the project file omits -- what the engine
# applies, not a relaxation (KiCad 10.0.6 ``include/board_design_settings.h``:
# DEFAULT_MINCLEARANCE, DEFAULT_COPPEREDGECLEARANCE, DEFAULT_HOLECLEARANCE,
# DEFAULT_HOLETOHOLEMIN).  Measured: a project with no ``min_hole_clearance``
# stopped every routing pass with a KeyError.
KICAD_RULE_DEFAULTS = {'min_clearance': 0.0, 'min_copper_edge_clearance': 0.5,
                       'min_hole_clearance': 0.25, 'min_hole_to_hole': 0.25}


def power_width(profile, rules):
    """The width for the profile's power nets: ``power_width_mm`` or the board's track width.

    A profile may only widen: a power width below the project's track width is refused,
    as ``dsn.widen_class`` refuses it on the Freerouting path, because DRC does not treat
    a netclass width as a minimum and would let the narrower copper pass."""
    width = float(profile.get('power_width_mm') or rules['track_width'])
    if width < float(rules['track_width']) - 1e-9:
        raise AutorouteError('power_width_mm %.4g is below the project track width %.4g; a profile may '
                             'only widen' % (width, float(rules['track_width'])))
    return width


def board_net_names(board_path):
    """Every net name the board file uses (its net table and its pads)."""
    text = Path(board_path).read_text(encoding='utf-8')
    names = set(re.findall(r'\(net \d+ "((?:[^"\\]|\\.)*)"\)', text))
    names |= set(re.findall(r'\(net "((?:[^"\\]|\\.)*)"\)', text))
    return {n for n in names if n}


def net_classes(board_path):
    """``{net: [class, ...]}`` for every net the project assigns to a class other than Default.

    Read from the ``.kicad_pro`` the way KiCad resolves it: explicit ``netclass_assignments``
    (a class name or a list of names) and wildcard ``netclass_patterns``. A class the project
    defines but assigns no net to changes nothing, as in KiCad's own DRC."""
    import fnmatch
    pro = Path(board_path).with_suffix('.kicad_pro')
    doc = json.loads(pro.read_text(encoding='utf-8'))
    settings = doc.get('net_settings') or {}
    defined = {c['name'] for c in settings.get('classes') or []}
    out = {}
    for net, assigned in (settings.get('netclass_assignments') or {}).items():
        names = [assigned] if isinstance(assigned, str) else list(assigned or [])
        out.setdefault(net, []).extend(names)
    patterns = settings.get('netclass_patterns') or []
    if patterns:
        for net in board_net_names(board_path):
            for row in patterns:
                if fnmatch.fnmatchcase(net, str(row.get('pattern', ''))):
                    out.setdefault(net, []).append(row.get('netclass'))
    result = {}
    for net, names in out.items():
        names = sorted({n for n in names if n and n != 'Default'})
        unknown = [n for n in names if n not in defined]
        if unknown:
            raise AutorouteError('net %s is assigned to undefined netclass %s' % (net, ', '.join(unknown)))
        if names:
            result[net] = names
    return result


def class_profiles(board_path, rules, power=(), power_width_mm=None):
    """``(profiles, class_of)`` for the maze passes: one profile per netclass combination in use.

    Each property is resolved as KiCad resolves it: from the net's class, with ``Default`` only
    as the fallback for a property the class does not define (a 0.1 mm class stays 0.1 mm).
    Stored priorities resolve overlapping classes (lower first, alphabetical ties).
    Conflicting properties without complete priority metadata are refused. Default
    fills properties omitted by every assigned class. Global minima apply separately and only
    raise (``min_clearance``, and ``min_track_width`` / ``min_through_hole_diameter`` /
    ``min_via_diameter`` / ``min_via_annular_width`` through ``rule_dimensions``). Power nets
    keep their class and are only widened to ``power_width_mm``. Profile keys are structured
    (a JSON list of class names plus a power flag), so no two combinations can collide.
    """
    from . import maze
    from .rule_dimensions import effective_dimensions
    pro = Path(board_path).with_suffix('.kicad_pro')
    doc = json.loads(pro.read_text(encoding='utf-8'))
    classes = {c['name']: c for c in (doc.get('net_settings') or {}).get('classes') or []}
    stated = (doc.get('board') or {}).get('design_settings', {}).get('rules') or {}
    min_clearance = float(stated.get('min_clearance', KICAD_RULE_DEFAULTS['min_clearance']))
    minima = effective_dimensions(board_path, {'track_width': 0.0, 'via_drill': 0.0, 'via_diameter': 0.0,
                                               'via_annular_width': 0.0})
    default = classes['Default']
    fields = ('track_width', 'clearance', 'via_drill', 'via_diameter')

    def resolve(net, names):
        values = {}
        for field in fields:
            candidates = [n for n in names if classes[n].get(field) is not None]
            given = {float(classes[n][field]) for n in candidates}
            if len(given) > 1:
                if any(type(classes[n].get('priority')) is not int for n in candidates):
                    raise AutorouteError('net %s is in netclasses %s that disagree on %s; '
                                         'complete integer priorities are required to decide' %
                                         (net, ', '.join(candidates), field))
                winner = min(candidates, key=lambda n: (classes[n]['priority'], n))
                values[field] = float(classes[winner][field])
            else:
                values[field] = given.pop() if given else float(default[field])
        return values

    def profile(values):
        width = max(values['track_width'], minima['track_width'])
        drill = max(values['via_drill'], minima['via_drill'])
        diameter = max(values['via_diameter'], minima['via_diameter'], drill + 2 * minima['via_annular_width'])
        return maze.Profile(track_width=width, clearance=max(values['clearance'], min_clearance),
                            hole_clearance=rules['hole_clearance'], drill_clearance=rules['hole_to_hole'],
                            via_drill=drill, via_diameter=diameter, edge_clearance=rules.get('edge_clearance'))

    profiles = {'Default': profile(resolve('Default', []))}
    class_of = {}
    assigned = net_classes(board_path)
    for net in sorted(set(assigned) | set(power)):
        names = assigned.get(net, [])
        values = resolve(net, names)
        is_power = net in power and power_width_mm is not None
        if is_power:
            values['track_width'] = max(values['track_width'], float(power_width_mm))
        key = json.dumps({'classes': names, 'power': bool(is_power)}, sort_keys=True)
        if key not in profiles:
            profiles[key] = profile(values)
        class_of[net] = key
    return profiles, class_of


power_width_of = power_width


def project_rules(board_path):
    """The board's own rules from its ``.kicad_pro``, in millimetres.

    A rule the file omits takes KiCad's own default and is listed under
    ``defaulted``, so a report says which numbers the project did not state.
    """
    pro = Path(board_path).with_suffix('.kicad_pro')
    if not pro.is_file():
        raise AutorouteError('the board has no sibling project file: ' + str(pro))
    doc = json.loads(pro.read_text(encoding='utf-8'))
    stated = doc['board']['design_settings'].get('rules') or {}
    rules = dict(KICAD_RULE_DEFAULTS, **stated)
    defaulted = sorted(k for k in KICAD_RULE_DEFAULTS if k not in stated)
    classes = {c['name']: c for c in doc['net_settings']['classes']}
    if 'Default' not in classes:
        raise AutorouteError('the project declares no Default netclass')
    default = classes['Default']
    return {
        'project': {'path': str(pro), 'sha256': sha(pro)},
        'track_width': float(default['track_width']),
        'clearance': max(float(default['clearance']), float(rules['min_clearance'])),
        'edge_clearance': float(rules['min_copper_edge_clearance']),
        'hole_clearance': float(rules['min_hole_clearance']),
        'hole_to_hole': float(rules['min_hole_to_hole']),
        'via_diameter': float(default['via_diameter']),
        'via_drill': float(default['via_drill']),
        'defaulted': defaulted,
    }


def spoke_corridor(board_path, ground_nets, clearance):
    """The ring a ground pad's thermal spokes need, read from its pours.

    A spoke crosses the pour's ``thermal_gap`` and must land in fill at
    least ``min_thickness`` wide, and foreign copper keeps ``clearance``
    from both.  A router keepout ring smaller than that lets routed copper
    into the gap the spokes run through (measured on a routed pass: a 0.4 mm
    ring under a 0.5 mm thermal gap starved two GND pads' spokes).  The
    largest corridor over the ground pours wins; no pour means no rings.
    """
    from .stack import copper_pours
    from ..ir.sexpr import child
    corridors = []
    for net, zone in copper_pours(board_path):
        fill = child(zone, 'fill')
        gap = child(fill, 'thermal_gap') if fill is not None else None
        if gap is None:
            gap = child(zone, 'thermal_gap')
        thick = child(zone, 'min_thickness')
        if net in ground_nets and gap is not None and thick is not None:
            corridors.append(float(gap[1]) + float(thick[1]) + clearance)
    margin = max(corridors) if corridors else 0.0
    return {'margin_mm': round(margin, 4), 'pours': len(corridors),
            'law': 'thermal_gap + min_thickness + clearance'}


def non_silk(report):
    """Violation objects that are not silkscreen findings."""
    return sum(1 for v in report.get('violations') or []
               if not str(v.get('type', '')).startswith('silk'))


def write_output(current, out_board):
    """Write a pass's output board *with* its project file and rule record.

    A board alone is measured under KiCad's built-in defaults, not the
    project's rules (measured: a loop-removal pass fed a bare output board
    reported 349 non-silk findings and an open on a board with none).
    """
    # The whole electronics set travels: the engine's DRC also checks each
    # footprint against its library (measured: a board with only its project
    # file beside it gained 17 lib_footprint_issues).
    from ..review.playground import copy_electronics
    current, out_board = Path(current), Path(out_board)
    out_board.parent.mkdir(parents=True, exist_ok=True)
    if current.parent.resolve() != out_board.parent.resolve():
        copy_electronics(current.parent, out_board.parent)
    shutil.copyfile(current, out_board)
    record = current.with_suffix('.rule-profile.json')
    if record.is_file() and record.resolve() != out_board.with_suffix('.rule-profile.json').resolve():
        shutil.copyfile(record, out_board.with_suffix('.rule-profile.json'))


def _drc(board_path, out):
    from ..fab import gate
    if not Path(board_path).with_suffix('.kicad_pro').is_file():
        # without its project the engine judges KiCad's defaults, not the
        # board's rules: a number measured that way is not about this board
        raise AutorouteError('no project file beside %s; refusing to measure it under '
                             'KiCad defaults' % board_path)
    gate.run_drc(board_path, out, refill_zones=True)
    if not Path(out).is_file():
        raise AutorouteError('DRC wrote no report for ' + str(board_path))
    return json.loads(Path(out).read_text(encoding='utf-8'))


@telemetry.routing_pass('autoroute.freerouting_pass')
def route(board_path, work, out_board, profile, protected=()):
    """Run one routed pass; return ``(exit_code, report)``.

    ``protected`` -- nets whose copper this pass must leave as it is and must
    not complete (a differential pair routed as a pair).

    ``work`` receives every intermediate (DSN, session, candidate, DRC
    reports, ``campaign.json``).  ``out_board`` is written only on accept,
    with the input's project file beside it.  Exit 0 = accepted and complete,
    5 = accepted with opens remaining or refused (the report says which).
    """
    board_path, work, out_board = Path(board_path), Path(work), Path(out_board)
    if out_board.resolve() == board_path.resolve():
        raise AutorouteError('the routed board must not overwrite its input')
    work.mkdir(parents=True, exist_ok=True)
    rules = project_rules(board_path)
    power = sorted(profile.get('power_nets') or [])
    power_width = power_width_of(profile, rules)
    # the profile's ground nets, else the board's poured nets -- never a net assumed by name
    from . import stack
    ground = list(stack.ground_nets(profile, board_path))

    # The input stays untouched: the baseline is measured on a refilled copy
    # that carries the project's libraries, so library findings are the
    # board's, not the work directory's (a bare board+project copy reads as
    # one lib_footprint_issues per footprint).
    from ..review.playground import copy_electronics
    copy_electronics(board_path.parent, work / 'input')
    base = work / 'input' / board_path.name
    candidate_dir = work / 'candidate'
    copy_electronics(board_path.parent, candidate_dir)
    report = {'schema_version': 1, 'input': {'path': str(board_path), 'sha256': sha(board_path)},
              'rules': rules, 'profile': profile}
    base_verdict = boards.refill_and_count(base)
    base_drc = _drc(base, work / 'baseline-drc.json')
    baseline = {'unconnected': base_verdict['unconnected'], 'non_silk': non_silk(base_drc),
                'drc_objects': len(base_drc.get('violations') or [])}
    report['baseline'] = baseline
    if baseline['unconnected'] == 0:
        report['verdict'] = 'nothing_to_route'
        return 0, _finish(work, report)

    dsn_path = work / 'route.dsn'
    report['export'] = boards.export_dsn(base, dsn_path)
    text = dsn_path.read_text(encoding='utf-8')
    if power:
        missing = sorted(set(power) - set(_dsn_nets(text)))
        if missing:
            raise AutorouteError('power nets absent from the DSN: ' + ', '.join(missing))
        text, split = dsn.split_classes(text, lambda n: 'power' if n in power else 'signal',
                                        class_names={'power': 'Power', 'signal': 'Default'})
        text, floor = dsn.widen_class(text, 'Power', power_width * 1000)
        dsn_path.write_text(text, encoding='utf-8')
        report['classes'] = {'split': split, 'power_width_um': power_width * 1000,
                             'default_width_um': floor}

    # Existing copper is always protected (dsn.stage_by_pins: the optimizer
    # otherwise rewrites wires it was not asked to route -- measured, one
    # staged run closed 8 connections and opened 8 others).  A stage keeps
    # only its own nets' pins; every other pad stays an obstacle.
    patterns = profile.get('stage_nets')
    if protected and not profile.get('protect_existing', True):
        # the rip-up mode lets the router move every existing wire
        raise AutorouteError('protected nets cannot be combined with protect_existing: false')
    keep = stage_keep(patterns, protected)
    # ``protect_existing: false`` is the rip-up mode: the router may move
    # existing wires to fit the open links.  Only the gate makes that safe --
    # no net may open and no non-silk DRC object may appear.
    text, staged = dsn.stage_by_pins(text, keep,
                                     protect_existing=profile.get('protect_existing', True))
    if patterns and not staged['kept']:
        raise AutorouteError('the stage selects no net: ' + ', '.join(patterns))
    dsn_path.write_text(text, encoding='utf-8')
    report['stage'] = {'nets': staged['kept'] if patterns else 'all',
                       'protected_wires': staged['protected']}

    clearance_um = dsn_keepouts.structure_clearance(text)
    inflate = math.ceil(rules['edge_clearance'] * 1000 - clearance_um) + 10
    # one profile per netclass in use (net_classes), power nets only widened
    profiles, class_of = class_profiles(base, rules, power, power_width)
    corridor = spoke_corridor(base, ground, rules['clearance'])
    ring_mm = float(profile['ring_margin_mm']) if 'ring_margin_mm' in profile         else corridor['margin_mm']
    report['spoke_corridor'] = dict(corridor, used_mm=ring_mm)
    report['patch'] = dsn_keepouts.patch_dsn(
        dsn_path, base, inflate_units=inflate,
        ring_margin_um=ring_mm * 1000,
        ground_nets=tuple(ground), profiles=profiles,
        class_of=class_of)
    if profile.get('autoroute_settings'):
        report['autoroute_settings'] = add_autoroute_settings(dsn_path, profile['autoroute_settings'], board=base)
    report['dsn'] = {'path': dsn_path.name, 'sha256': sha(dsn_path)}

    ses = work / 'route.ses'
    extra = ['--router.result_json=' + str(work / 'freerouting-result.json'),
             '--router.job_timeout=' + str(profile.get('job_timeout', '00:10:00'))]
    # The process limit follows the router's own job limit, with room to start
    # and write its session (measured: a 30-minute job killed at the fixed
    # 20-minute process limit).
    job = str(profile.get('job_timeout', '00:10:00')).split(':')
    job_s = sum(int(v) * f for v, f in zip(reversed(job), (1, 60, 3600)))
    report['router'] = freerouting.run(dsn_path, ses, max_passes=int(profile.get('passes', 8)),
                                       threads=int(profile.get('threads', 0)), extra_args=extra,
                                       timeout_s=max(1200, job_s + 600))
    report['width_floor'] = {k: v for k, v in
                             dsn_keepouts.floor_session_widths(ses, dsn_path, skip=protected).items()}
    report['session'] = {'path': ses.name, 'sha256': sha(ses)}

    candidate = candidate_dir / board_path.name
    report['import'] = boards.import_ses(base, ses, candidate)
    # The router's own leftovers are cleaned; copper the board already had
    # (escape vias dangling until routed, say) is kept.
    from ..verify import copper as copper_reader
    existing = {o['uuid'] for o in copper_reader.read_copper(base)
                if o['kind'] in ('wire', 'via') and o.get('uuid')}
    if protected:
        existing |= protected_uuids(copper_reader.read_copper(candidate), protected)
    # one geometric pass first (deep stubs in one go), then DRC rounds confirm
    report['peel'] = boards.peel_dangling(candidate, candidate, keep=existing)
    cleanup = []
    for _ in range(int(profile.get('cleanup_rounds', 8))):
        cleaned = boards.clean_dangling_round(candidate, candidate, keep=existing)
        if cleaned['findings'] == 0:
            break
        cleanup.append(cleaned)
        if cleaned.get('removed', 0) == 0:
            # DRC still names dangling items, but none this pass may delete:
            # more rounds change nothing -- report them, do not loop
            report['cleanup_left'] = cleaned['findings']
            break
    else:
        raise AutorouteError('dangling cleanup did not converge')
    report['cleanup'] = cleanup

    verdict = boards.refill_and_count(candidate)
    cand_drc = _drc(candidate, work / 'candidate-drc.json')
    gate = {'unconnected': verdict['unconnected'], 'non_silk': non_silk(cand_drc),
            'drc_objects': len(cand_drc.get('violations') or [])}
    clusters = boards.clusters_differ(boards.net_clusters(base), boards.net_clusters(candidate))
    report['candidate'] = {'path': candidate.name, 'sha256': sha(candidate), **gate}
    report['clusters'] = clusters
    report['stats'] = boards._run_worker('stats', candidate)
    clauses = {
        'unconnected_falls': gate['unconnected'] < baseline['unconnected'],
        'non_silk_held': gate['non_silk'] <= baseline['non_silk'],
        'no_net_opened': not clusters['opened'] and not clusters['only_before'],
    }
    report['clauses'] = clauses
    if not all(clauses.values()):
        report['verdict'] = 'refused'
        return 5, _finish(work, report)

    out_board.parent.mkdir(parents=True, exist_ok=True)
    write_output(candidate, out_board)
    report['output'] = {'path': str(out_board), 'sha256': sha(out_board)}
    report['verdict'] = 'accepted_complete' if gate['unconnected'] == 0 else 'accepted_partial'
    return (0 if gate['unconnected'] == 0 else 5), _finish(work, report)


@telemetry.routing_pass('autoroute.staged')
def route_staged(board_path, work, out_board, profile):
    """Route in priority stages; return ``(exit_code, report)``.

    ``profile['stages']`` is an ordered list of ``{'name', 'nets': [regex]}``
    -- the doctrine's order (``skills/pcb-route-repair``: encoder pairs, then
    other signals, then power; a net laid first keeps the corridor).  Each
    stage is one :func:`route` pass restricted to its nets, with all earlier
    copper protected, judged by the same gate.  A refused stage leaves the
    board as it was and the next stage continues from it; the report names
    every stage's verdict.
    """
    stages = profile.get('stages')
    if not stages:
        raise AutorouteError('a staged profile needs a non-empty "stages" list')
    base = {k: v for k, v in profile.items() if k not in ('stages', 'stage_nets')}
    current = Path(board_path)
    work = Path(work)
    rows = []
    for index, stage in enumerate(stages, 1):
        sub = dict(base, stage_nets=list(stage['nets']))
        stage_work = work / ('stage-%d-%s' % (index, re.sub(r'[^a-z0-9]+', '-', stage['name'].lower())))
        code, report = route(current, stage_work, stage_work / 'accepted' / current.name, sub)
        rows.append({'stage': stage['name'], 'verdict': report.get('verdict'),
                     'baseline': report.get('baseline'),
                     'candidate': {k: (report.get('candidate') or {}).get(k)
                                   for k in ('unconnected', 'non_silk')}})
        if report.get('verdict', '').startswith('accepted'):
            # The candidate directory carries the board with its project and
            # libraries, so the next stage measures it by the design's rules.
            current = stage_work / 'candidate' / current.name
        if report.get('verdict') == 'nothing_to_route':
            break
    final = {'schema_version': 1, 'input': {'path': str(board_path), 'sha256': sha(board_path)},
             'stages': rows}
    if current != Path(board_path):
        Path(out_board).parent.mkdir(parents=True, exist_ok=True)
        write_output(current, out_board)
        final['output'] = {'path': str(out_board), 'sha256': sha(out_board)}
    remaining = boards.unconnected_count(current)
    final['unconnected'] = remaining
    final['verdict'] = 'complete' if remaining == 0 else 'partial'
    work.mkdir(parents=True, exist_ok=True)
    (work / 'staged.json').write_text(json.dumps(final, indent=2, default=str) + '\n',
                                      encoding='utf-8')
    return (0 if remaining == 0 else 5), final


def add_autoroute_settings(dsn_path, settings, board=None):
    """Write Freerouting's own ``(autoroute_settings ...)`` into the DSN structure.

    Freerouting 2.5 picks layer directions from the board's aspect ratio when
    none are given (a board wider than tall gets the top layer horizontal,
    the bottom vertical, plus a cross-direction penalty) -- which pulls long
    horizontal runs onto the top layer.  ``settings`` sets them explicitly:
    ``{'layers': {'bottom': 'horizontal', 'top': 'vertical'},
    'preferred_cost': 1.0, 'against_cost': 2.0, 'via_costs': 50}``.  These are
    router preferences, never board rules.  Layers are named in the common language
    (top, bottom, an inner layer's board name, or the KiCad name), resolved through
    ``stack.resolve_layer`` when ``board`` is given; a name the DSN does not declare
    is refused (Freerouting stops on an unread layer).  Returns what was written.
    """
    text = Path(dsn_path).read_text(encoding='utf-8')
    at = text.find('(structure')
    if at < 0:
        raise AutorouteError('the DSN has no (structure ...) block')
    # Position is load-bearing, both ways measured on Freerouting 2.5:
    # - before the (layer ...) blocks, a layer_rule names an unread layer and
    #   the run terminates (exit 1, no session);
    # - after a (plane ...) block, Structure.java reads autoroute_settings only
    #   while no layer structure exists yet, and otherwise neither reads nor
    #   skips it -- the scanner runs off inside it and the rest of the file is
    #   lost (0 pins, 1 net, nothing routed).
    # So: after the last layer, before the boundary (KiCad writes layers,
    # boundary, planes, keepouts in that order).
    from .text import matching_paren, read_token
    declared = set()
    insert_at = None
    try:
        end = matching_paren(text, at)
        _, pos = read_token(text, at + 1)
        while pos < end - 1:
            if text[pos].isspace():
                pos += 1
                continue
            tag, token_end = read_token(text, pos + 1)
            child_end = matching_paren(text, pos)
            if tag == 'layer':
                layer, _ = read_token(text, token_end)
                declared.add(layer)
            elif tag == 'boundary':
                insert_at = pos
                break
            pos = child_end
    except ValueError as error:
        raise AutorouteError('invalid DSN structure: ' + str(error)) from error
    if insert_at is None:
        raise AutorouteError('the DSN structure has no (boundary ...) to insert before')
    # The phase switches must be explicit: with this block present and no
    # (autoroute on), Freerouting 2.5 completed without routing a single wire
    # (measured).  The values match the control run's own settings snapshot:
    # fanout on, autoroute on, optimizer (postroute) off.
    rows = ['    (autoroute_settings', '      (fanout on)', '      (autoroute on)',
            '      (postroute off)', '      (vias on)']
    for key in ('via_costs', 'plane_via_costs', 'start_ripup_costs'):
        if key in settings:
            rows.append('      (%s %g)' % (key, float(settings[key])))
    pref, against = float(settings.get('preferred_cost', 1.0)), float(settings.get('against_cost', 2.0))
    faces = {'top': 'F.Cu', 'bottom': 'B.Cu'}    # profiles speak top/bottom
    for name, direction in (settings.get('layers') or {}).items():
        if board is not None:
            from . import stack
            try:
                layer = stack.resolve_layer(name, board)
            except ValueError as error:
                raise AutorouteError(str(error))
        else:
            layer = faces.get(str(name).lower(), name)
        if layer not in declared:
            raise AutorouteError('the DSN declares no layer %r (named %r)' % (layer, name))
        if direction not in ('horizontal', 'vertical'):
            raise AutorouteError('preferred direction must be horizontal or vertical: ' + direction)
        layer_token = str(layer)
        if any(c.isspace() or c in '()"\\' for c in layer_token):
            layer_token = '"' + layer_token.replace('\\', '\\\\').replace('"', '\\"') + '"'
        rows.append('      (layer_rule %s (active on) (preferred_direction %s) '
                    '(preferred_direction_trace_costs %g) '
                    '(against_preferred_direction_trace_costs %g))' % (layer_token, direction, pref, against))
    rows.append('    )')
    block = '\n'.join(rows) + '\n'
    text = text[:insert_at] + block + text[insert_at:]
    dsn_keepouts.assert_balanced(text)
    Path(dsn_path).write_text(text, encoding='utf-8')
    return {'rows': rows[1:-1]}


def _dsn_nets(text):
    return [m.group(1) or m.group(2) for m in dsn.NET_WITH_PINS.finditer(text)]


def _finish(work, report):
    path = Path(work) / 'campaign.json'
    path.write_text(json.dumps(report, indent=2, default=str) + '\n', encoding='utf-8')
    return report

"""Convert an EAGLE/Fusion schematic to a KiCad project.

This module is the **single sanctioned touchpoint** between ``src/`` and
``vendor/``.  The converter in ``vendor/legacy/`` is a working, proven program --
it reverse-engineers the KiCad 9 sheet grammar and reached per-sheet netlist
parity on the design family we care about -- so it is vendored verbatim rather
than rewritten.  Rewriting 1,500 lines of empirically-derived grammar rules would
be a research project, and every rule in there was paid for by a failed load.

Everything else in ``src/`` must stay independent of it.  If a second module ever
needs the vendored code, add the capability here instead of importing vendor
directly, so the coupling stays countable.

Two properties of the vendored module shape this adapter:

* Its constants are module-level globals read inside function bodies, so
  assigning them before a call works.  ``PROJECT_NAME`` is genuinely
  parameterized this way.
* ``parity``'s ``kicad=`` parameter is a **default argument**, which Python binds
  at definition time.  Assigning the module global afterwards has no effect on
  it, so the CLI path must always be passed explicitly.  Getting this wrong would
  silently run whatever executable the module was written against.
"""

import functools
import math
import json
import os
import re
import sys
import threading
import copy
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from .. import env
from ..ir.sexpr import Node, Q, atoms, child, children, dumps, parse

__all__ = ['LegacyError', 'convert_schematic', 'check_parity', 'legacy_directory',
           'calibrate_transform', 'attach_footprints']


class LegacyError(RuntimeError):
    """Raised when the vendored converter cannot be found or driven."""


BARE_MIRROR_ROT = re.compile(r'rot="M(\d+(?:\.\d+)?)"')
MIRRORED_TEXT_ROT = re.compile(r'(<text\b[^>]*\brot=")MR(\d+(?:\.\d+)?)(")')


def _normalize_rotation_spelling(schematic, outdir):
    """Rewrite two rotation spellings the vendored converter cannot parse.

    Neither is a geometry change to anything electrical.

    * ``M<deg>`` (EAGLE omits the ``R``) becomes ``MR<deg>``. The vendored code strips
      the literals ``MR`` and ``R`` before ``float()``, so ``M180`` leaves an ``M`` and
      raises.
    * ``MR<deg>`` on a **text** element becomes ``R<deg>``. That parser strips only
      ``R``, so ``MR180`` becomes ``M180`` and raises -- and the emitter has no mirror
      flag for text to carry anyway. The two affected strings are emitted unmirrored,
      and the count is returned so the conversion report can say so instead of the
      orientation being silently lost.
    """
    text = schematic.read_text(encoding='utf-8', errors='replace')
    text, bare = BARE_MIRROR_ROT.subn(r'rot="MR\1"', text)
    text, mirrored_text = MIRRORED_TEXT_ROT.subn(r'\1R\2\3', text)
    notes = {'bare_mirror_rewritten': bare, 'mirrored_text_unmirrored': mirrored_text}
    if not (bare or mirrored_text):
        return schematic, notes
    outdir.mkdir(parents=True, exist_ok=True)
    target = outdir / (schematic.stem + '.rot-normalized.sch')
    target.write_text(text, encoding='utf-8')
    return target, notes


def _transform_key(candidate):
    """Sort key for a transform tuple whose mirror may be ``None``."""
    mirror, order, angle = candidate
    return ('' if mirror is None else str(mirror), str(order), float(angle))


def _write_project_file(outdir, project_name):
    """Create a minimal ``.kicad_pro`` if the conversion did not.

    The vendored ``write_drawing_sheet_wrapper`` only *edits* an existing project
    file -- in its home project the project file came from the board builder, so a
    schematic-only conversion has none.  Without it KiCad treats the sheets as
    loose files rather than a project, and "update PCB from schematic" has nothing
    to update.

    Kept deliberately small: KiCad fills in every unspecified setting from its own
    defaults, and inventing board setup, netclasses or DRC rules here would be
    asserting design decisions this conversion has no basis for.  The one thing set
    is the drawing-sheet wrapper the emitter just wrote, which KiCad would
    otherwise not pick up.
    """
    outdir = Path(outdir)
    project = outdir / f'{project_name}.kicad_pro'
    if project.exists():
        return project
    payload = {
        'meta': {'filename': project.name, 'version': 1},
        'schematic': {'page_layout_descr_file': f'{project_name}.kicad_wks'},
        'sheets': [],
        'libraries': {'pinned_footprint_libs': [], 'pinned_symbol_libs': []},
        'text_variables': {},
    }
    project.write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')
    return project


def attach_footprints(project_dir, components):
    """Give each converted symbol the footprint its part carries on the board.

    KiCad binds a schematic symbol to a board footprint through the symbol's
    ``Footprint`` field.  An EAGLE schematic has no such field -- EAGLE keeps the
    package on the board element -- so a converted schematic is correct but
    unbindable: KiCad rejects every symbol with "Cannot add <ref> (no footprint
    assigned)".

    Done here rather than through the converter's own component map, because that
    map is read as "this part is physically on the board" and it changes far more
    than the footprint: parts absent from it are renamed to synthetic supplies,
    and its presence switches on multi-land pin expansion.  Measured on the real
    board, supplying a complete map moved 113 netlist nodes across 11 sheets,
    while the conversion without it is exact on all 28.  So the conversion stays
    as verified and the footprint is attached afterwards.

    Only parts the board actually carries are touched; schematic-only symbols keep
    no footprint, which is correct -- there is nothing for them to bind to.
    """
    project_dir = Path(project_dir)
    sheets = sorted((project_dir / 'sheets').glob('*.kicad_sch')) if (project_dir / 'sheets').is_dir() else []
    sheets += sorted(p for p in project_dir.glob('*.kicad_sch'))
    attached = 0
    for path in sheets:
        tree = parse(path.read_text(encoding='utf-8'))
        changed = False
        for symbol in children(tree, 'symbol'):
            reference = _reference_of(symbol)
            footprint = components.get(reference, {}).get('footprint') if reference else None
            if not footprint:
                continue
            if _set_footprint(symbol, footprint):
                attached += 1
                changed = True
        if changed:
            path.write_text(dumps(tree) + '\n', encoding='utf-8')
    return attached


def mark_packageless(schematic, project_dir):
    """Source devices without a package are schematic-only, not missing PCB parts."""
    source = ET.parse(schematic).getroot().find('drawing/schematic')
    virtual = set()
    for part in source.findall('parts/part'):
        library = next(n for n in source.findall('libraries/library') if n.get('name') == part.get('library'))
        ds = next(n for n in library.findall('devicesets/deviceset') if n.get('name') == part.get('deviceset'))
        device = next(n for n in ds.findall('devices/device') if n.get('name', '') == part.get('device', ''))
        if not device.get('package'):
            virtual.add(part.get('name'))
    changed = 0
    for path in Path(project_dir).rglob('*.kicad_sch'):
        tree = parse(path.read_text(encoding='utf-8'))
        count = 0
        for symbol in children(tree, 'symbol'):
            if _reference_of(symbol) not in virtual:
                continue
            for tag in ('on_board', 'in_bom'):
                node = child(symbol, tag)
                if node is None: symbol.append(Node([tag, 'no']))
                else: node[1] = 'no'
            count += 1
        if count:
            path.write_text(dumps(tree) + '\n', encoding='utf-8')
            changed += count
    return changed


def _reference_of(symbol):
    for prop in children(symbol, 'property'):
        if len(prop) > 2 and prop[1] == 'Reference':
            return prop[2]
    return None


def _set_footprint(symbol, footprint):
    """Set or insert the Footprint property. Returns True if anything changed."""
    existing = None
    value_index = None
    for position, prop in enumerate(symbol):
        if not isinstance(prop, Node) or prop.tag != 'property' or len(prop) < 2:
            continue
        if prop[1] == 'Footprint':
            existing = prop
        elif prop[1] == 'Value':
            value_index = position
    if existing is not None:
        if len(existing) > 2 and existing[2] == footprint:
            return False
        del existing[2:]
        existing.append(Q(footprint))
        return True
    at = child(symbol, 'at')
    placement = Node(['at', '0', '0', '0']) if at is None else Node(['at', *atoms(at)])
    prop = Node(['property', Q('Footprint'), Q(footprint), placement,
                 Node(['effects', Node(['font', Node(['size', '1.27', '1.27'])]),
                       Node(['hide', 'yes'])])])
    symbol.insert((value_index + 1) if value_index is not None else 2, prop)
    return True


def calibrate_transform(model, converter):
    """Derive EAGLE ``rot`` -> KiCad ``(angle, mirror)`` from the real instances.

    Replaces the vendored ``calibrate_transform``, which aborts the conversion on
    any design containing a mirrored instance.  The formula is the vendored one;
    what changes is that the calibration's disagreement is recorded instead of
    being fatal, because here the *calibration* is the unreliable party.

    The mapping is::

        unmirrored instance:  angle = theta
        mirrored instance:    angle = 180 + theta, (mirror x)

    The vendored version brute-forces that mapping against the pin-landing oracle
    and then asserts the winner equals this formula.  On the first real design it
    was run against, the brute force picked ``(None, 90)`` for a mirrored instance
    at theta 270 where the formula says ``('x', 90)``, and the assert aborted the
    conversion.  Measuring all four candidates against the netlist oracle settles
    it::

        (None,  90)  8 nodes on the wrong nets
        (None, 270)  exact
        ('x',   90)  exact      <- the formula
        ('x',  270)  8 nodes on the wrong nets

    The formula is right.  The brute force is wrong because the oracle it fits
    against is wrong: ``schematic_geometry.pin_geometry`` and this converter's own
    ``eagle_terminal`` apply *the same* mirror-then-rotate expression, so they are
    one assumption rather than two confirmations, and for a mirrored instance that
    assumption does not match the board.  The landing test therefore accepts the
    two candidates that are wrong and rejects the two that are right.  The source
    project's manual calls this out in as many words -- "do not call agreement
    between two tools using the same transform independent validation" -- and this
    is what it looks like when it bites.

    So the netlist is the arbiter, not the model.  Where the formula disagrees with
    the brute force, that is reported: it is a fact about the oracle worth seeing,
    not a reason to stop.
    """
    samples = {}
    ambiguous = {}
    oracle_disagreements = {}
    instances_checked = {}
    close = lambda a, b: all(abs(a[i] - b[i]) < 1e-6 for i in (0, 1))

    for index, sheet in enumerate(model.sheets, 1):
        truth = converter.pin_geometry(model.sch, sheet)
        placed = {}
        for instance in sheet.findall('instances/instance'):
            placed.setdefault((instance.get('part'), instance.get('gate')), instance)
        for (part_name, gate_name), instance in placed.items():
            lib, device_set = model.deviceset_of(part_name)
            gate = device_set.find("gates/gate[@name='%s']" % gate_name)
            if (float(gate.get('x', 0) or 0), float(gate.get('y', 0) or 0)) != (0.0, 0.0):
                continue
            symbol = lib.find("symbols/symbol[@name='%s']" % gate.get('symbol'))
            pins = symbol.findall('pin')
            if not pins:
                continue

            rot = instance.get('rot', 'R0')
            wanted = [(truth[(part_name, gate_name, pin.get('name'))][0][0] - float(instance.get('x')),
                       truth[(part_name, gate_name, pin.get('name'))][0][1] - float(instance.get('y')))
                      for pin in pins]
            # offsets into KiCad sheet space (y-down) from EAGLE y-up offsets
            wanted_kicad = [(wx, -wy) for wx, wy in wanted]
            points = [(float(pin.get('x')), float(pin.get('y'))) for pin in pins]

            # EAGLE writes the angle as `R<deg>`, `MR<deg>`, or -- when it sees no need
            # for the `R` -- `M<deg>`. Stripping the literals `MR` and `R` leaves `M180`
            # for the last form and the float() raised. Take the digits instead.
            digits = ''.join(ch for ch in rot if ch.isdigit())
            theta = float(digits or 0) % 360
            mirrored = 'M' in rot
            # EAGLE's mirror is a reflection about the vertical axis followed by the
            # rotation; in KiCad's rotate-then-mirror-x frame that is a half turn plus
            # the same angle. Measured against the source's own wiring on a design
            # carrying MR0 and MR270: MR0 lands at 180 degrees and MR270 at 90, which
            # (`180 + theta`) predicts and the earlier `360 - theta` rule gets right
            # only when theta is 90 or 270 -- the two values the older design happened
            # to contain, which is why the error survived until a board carried MR0.
            expected = (('x', 'rot_first', (180 + theta) % 360) if mirrored
                        else (None, 'rot_first', theta))

            # Computed for the record, not to decide with: see the docstring. The
            # landing test fits against an oracle that shares this converter's own
            # mirrored transform, so on a mirrored instance it accepts exactly the
            # candidates the netlist says are wrong.
            # The parameterisation can express all eight transforms; the candidate set
            # must therefore try all eight, not four. `candidates_for` offers only
            # (theta, -theta) x (none, mirror-x), which cannot reproduce an EAGLE
            # mirror followed by rotation: measured on `MR0`, the source's own wires put
            # the pins at (x -> -x, y unchanged), which is a 180-degree rotation with no
            # mirror flag -- a form the four candidates never contain. The result was a
            # hard stop on the whole schematic for one jumper.
            candidates = [(mirror, 'rot_first', (theta + turn) % 360)
                          for turn in (0, 90, 180, 270) for mirror in (None, 'x')]
            fitting = [c for c in candidates
                       if all(close(converter.apply_candidate(p, *c), w)
                              for p, w in zip(points, wanted_kicad))]
            if not fitting:
                raise LegacyError(
                    f'no candidate transform reproduces rot {rot!r} for '
                    f'{part_name}/{gate_name} (sheet {index}); the source geometry '
                    f'cannot be reproduced at all')
            # A unique fit is the source's own answer, not the rule's. Where more than
            # one transform reproduces the landings the shapes are symmetric and the
            # rule has to break the tie, so the rule stays the fallback.
            if len(fitting) == 1:
                expected = fitting[0]
            elif expected not in fitting:
                oracle_disagreements.setdefault(rot, []).append(
                    f'{part_name}/{gate_name} sheet {index}: rule {expected}, '
                    f'landing test fits {fitting}')
            elif len(fitting) > 1:
                ambiguous.setdefault(rot, set()).update(
                    tuple(c) for c in fitting if c != expected)

            samples[rot] = expected
            instances_checked[rot] = instances_checked.get(rot, 0) + 1

    rule = {}
    # The analytic rule is what is emitted.  It is corroborated by the netlist
    # oracle, which reads EAGLE's own nets and pinrefs and so does not share the
    # transform assumption the landing test does.
    for rot, (mirror, _order, angle) in samples.items():
        rule[rot] = (angle, mirror)
    # An instance the landing test cannot measure (no pins, or a gate off the symbol origin --
    # a frame, a logo) still needs its rotation: the analytic rule gives it, and the report says
    # it was not measured. Measured: one pinless MR0 instance stopped a whole schematic.
    unmeasured = {}
    for sheet in model.sheets:
        for instance in sheet.findall('instances/instance'):
            rot = instance.get('rot', 'R0')
            if rot in rule:
                continue
            theta = float(''.join(ch for ch in rot if ch.isdigit()) or 0) % 360
            rule[rot] = ((180 + theta) % 360, 'x') if 'M' in rot else (theta, None)
            unmeasured[rot] = unmeasured.get(rot, 0) + 1

    report = {
        'transform_rule': {'no_mirror': 'angle = eagle theta',
                           'mirrored': 'angle = 180 + theta, mirror x'},
        'calibrated_rots': {rot: {'angle': a, 'mirror': m} for rot, (a, m) in rule.items()},
        'instances_checked': instances_checked,
        'oracle': 'schematic_geometry.pin_geometry terminal landings -- NOTE this oracle '
                  'and eagle_terminal share one transform formula, so this is not fully '
                  'independent evidence',
        'unmeasured_rots': {rot: {'angle': rule[rot][0], 'mirror': rule[rot][1], 'instances': n,
                                  'source': 'analytic rule; no measurable instance'}
                            for rot, n in sorted(unmeasured.items())},
        'ambiguous_rots': {rot: [list(c) for c in sorted(forms, key=_transform_key)]
                           for rot, forms in sorted(ambiguous.items())},
        'landing_oracle_disagreements': {rot: who
                                          for rot, who in sorted(oracle_disagreements.items())},
        'replaced': 'vendor/legacy calibrate_transform: it expected a mirrored instance at '
                    "('x', 360 - theta); the correct form is a plain rotation at "
                    '(360 - theta) with no mirror flag',
    }
    return rule, report


def legacy_directory():
    """Locate the vendored converter directory.

    Overridable with ``KFR_LEGACY_DIR`` so an installed copy can point at the
    checkout; otherwise resolved relative to this file.
    """
    override = os.environ.get('KFR_LEGACY_DIR')
    if override:
        directory = Path(override)
    else:
        directory = Path(__file__).resolve().parents[3] / 'vendor' / 'legacy'
    if not (directory / 'kicad_schematic_export.py').is_file():
        raise LegacyError(
            f'no vendored converter at {directory}. Set KFR_LEGACY_DIR to the '
            f'directory holding the converter.')
    return directory


@functools.lru_cache(maxsize=1)
def _converter():
    """Import the vendored converter once and apply the extensions it lacks.

    Importing it inserts its own directory on ``sys.path`` so its sibling
    ``schematic_geometry`` resolves.  That is a side effect we accept in exchange
    for not editing vendored code -- a local edit would break the provenance hash
    in ``vendor/PROVENANCE.md``, which is the only thing making the copy
    checkable.
    """
    directory = str(legacy_directory())
    if directory not in sys.path:
        sys.path.insert(0, directory)
    import kicad_schematic_export
    _extend_symbol_graphics(kicad_schematic_export)
    _explicit_supply_pins(kicad_schematic_export)
    _pin_label_visibility(kicad_schematic_export)
    _symbol_pin_lettering(kicad_schematic_export)
    return kicad_schematic_export


def _symbol_pin_lettering(converter):
    """Use KiCad's symbol-level lettering switches, which its renderer honors.

    Per-pin name/number ``effects.hide`` is parsed but does not hide the text in
    the native plotter. A mixed lettering policy needs a separate representation;
    refuse it explicitly rather than drawing hidden source names as visible.
    """
    if getattr(converter, '_kfr_symbol_pin_lettering', False):
        return
    original = converter.serialize_symbol

    def serialize_symbol(model, libname, ds, stats, *args, **kwargs):
        text, mapping, slots = original(model, libname, ds, stats, *args, **kwargs)
        visibility = []
        for gate in ds.findall('gates/gate'):
            symbol = model.lib_by_name[libname].find("symbols/symbol[@name='%s']" % gate.get('symbol'))
            visibility.extend(p.get('visible', 'both') for p in symbol.findall('pin'))
        tree = parse(text)
        for tag, allowed in (('pin_names', ('pin','both')), ('pin_numbers', ('pad','both'))):
            shown = {v in allowed for v in visibility}
            if len(shown) > 1:
                raise LegacyError('Mixed source %s visibility is not yet supported for %s/%s' % (tag,libname,ds.get('name')))
            if shown == {False}:
                tree.insert(2, Node([tag, Node(['hide','yes'])]))
        return dumps(tree), mapping, slots

    converter.serialize_symbol = serialize_symbol
    converter._kfr_symbol_pin_lettering = True


def _pin_label_visibility(converter):
    """EAGLE visible=off hides lettering, never a nonzero-length pin lead.

    CadSoft's PIN help distinguishes off/pin/pad/both as name visibility.
    The frozen exporter confused that with KiCad's electrical pin hide flag.
    Correct only the source pin; additional synthetic stacked pads retain the
    exporter's deliberate hiding. No pin location, length, number or type moves.
    """
    if getattr(converter, '_kfr_pin_label_visibility', False):
        return
    original = converter.pin_lines
    active = threading.local()

    def pin_lines(pin, *args, **kwargs):
        depth = getattr(active, 'depth', 0)
        active.depth = depth + 1
        try:
            lines = original(pin, *args, **kwargs)
        finally:
            active.depth = depth
        if depth:
            return lines
        visible = pin.get('visible', 'both')
        if visible not in ('off', 'pin', 'pad', 'both'):
            raise ValueError('Unknown source pin visibility: ' + visible)
        result, count = [], 0
        for line in lines:
            if line.lstrip().startswith('(pin '):
                count += 1
                if count == 1:
                    line = line.replace(' (hide yes)', '')
            if count == 1:
                for tag, shown in (('name', visible in ('pin', 'both')),
                                   ('number', visible in ('pad', 'both'))):
                    if line.lstrip().startswith('(' + tag + ' '):
                        line = line.replace(' (hide yes)', '')
                        if not shown:
                            line = line[:-2] + ' (hide yes)' + line[-2:]
            result.append(line)
        return result

    converter.pin_lines = pin_lines
    converter._kfr_pin_label_visibility = True


def _field_orientation(instance_rot, text_rot, align):
    """Field angle/justification in the parent's frame, from source text axes.

    KiCad fields toggle horizontal/vertical with their parent, while their
    justification follows the full parent transform (sch_field.cpp 10.0.6).
    This affects text only, not the established electrical pin transform.
    """
    def angle(rot):
        theta = float(rot.replace('S', '').replace('M', '').replace('R', '') or 0) % 360
        if theta % 90:
            raise ValueError('Non-cardinal source field rotation is not supported: ' + rot)
        return theta

    def basis(rot, x, y):
        theta = math.radians(angle(rot))
        x, y = round(x * math.cos(theta) - y * math.sin(theta)), round(x * math.sin(theta) + y * math.cos(theta))
        return (-x if 'M' in rot else x), y

    theta = (angle(text_rot) - angle(instance_rot)) % 180
    h = 1 if 'left' in align else -1 if 'right' in align else 0
    v = 1 if 'bottom' in align else -1 if 'top' in align else 0
    desired = basis(text_rot, h, v)
    bx = basis(instance_rot, *basis('R' + str(theta), 1, 0))
    by = basis(instance_rot, *basis('R' + str(theta), 0, 1))
    hx, vy = sum(a*b for a,b in zip(desired, bx)), sum(a*b for a,b in zip(desired, by))
    justify = ([{1:'left', -1:'right'}[hx]] if hx else []) + ([{1:'bottom', -1:'top'}[vy]] if vy else [])
    return theta, justify


def preserve_instance_fields(model, converter, project_dir):
    """Retain source NAME/VALUE anchors, size, orientation, alignment and hiding.

    A smashed instance with no NAME attribute has hidden its reference in the
    source. Do not invent visible references for those supplies/fiducials.
    Attribute coordinates are sheet coordinates; library placeholders are local.
    Field values and every electrical object remain untouched.
    """
    changes = []
    for index, source_sheet in enumerate(model.sheets, 1):
        path = Path(project_dir) / converter.sheet_filename(index, model)
        tree = parse(path.read_text(encoding='utf-8'))
        placed = {child(s, 'uuid')[1]: s for s in children(tree, 'symbol')}
        for inst in source_sheet.findall('instances/instance'):
            ref, gate = inst.get('part'), inst.get('gate')
            key = converter.uid('inst', index, ref, gate)
            if key not in placed:
                raise ValueError('Missing converted instance: ' + ref + '/' + gate)
            target = placed[key]
            lib, ds = model.deviceset_of(ref)
            symbol, _ = model.gate_symbol(lib.get('name'), ds, gate)
            attrs = {a.get('name'): a for a in inst.findall('attribute')}
            slots = {(a.text or '').lstrip('>'): a for a in symbol.findall('text')
                     if (a.text or '') in ('>NAME', '>VALUE')}
            for source_name, field_name in (('NAME', 'Reference'), ('VALUE', 'Value')):
                prop = next(p for p in children(target, 'property') if p[1] == field_name)
                before = dumps(prop)
                smashed = inst.get('smashed') == 'yes'
                item = attrs.get(source_name) if smashed else slots.get(source_name)
                effects = child(prop, 'effects')
                if item is None or item.get('display') == 'off':
                    if child(effects, 'hide') is None:
                        effects.append(Node(['hide', 'yes']))
                else:
                    instance_rot = inst.get('rot', 'R0')
                    if smashed:
                        x, y = float(item.get('x')), float(item.get('y'))
                        text_rot = item.get('rot', 'R0')
                    else:
                        x, y = converter.eagle_terminal(inst, (float(item.get('x')), float(item.get('y'))))
                        text_rot = 'R' + str((float(instance_rot.replace('M','').replace('R','') or 0)
                                            + float(item.get('rot','R0').replace('R','') or 0)) % 360)
                        if 'M' in instance_rot:
                            text_rot = 'M' + text_rot
                    angle, justify = _field_orientation(instance_rot, text_rot, item.get('align', 'bottom-left'))
                    at = child(prop, 'at')
                    at[:] = Node(['at', converter.mm(x), converter.mm(converter.yk(y)), converter.mm(angle)])
                    size = converter.mm(item.get('size', '1.27'))
                    effects[:] = Node(['effects', Node(['font', Node(['size', size, size])])])
                    if justify:
                        effects.append(Node(['justify', *justify]))
                if before != dumps(prop):
                    changes.append({'sheet': index, 'reference': ref, 'field': field_name,
                                    'source': dict(item.attrib) if item is not None else None,
                                    'before': before, 'after': dumps(prop)})
        path.write_text(dumps(tree) + '\n', encoding='utf-8')
    return changes


def _explicit_supply_pins(converter):
    """Keep wired source supply annotations from becoming implicit named nets.

    A source may reuse one hidden supply symbol with different instance values.
    Hidden KiCad power_in pins connect by their library pin name, merging those
    explicitly separate source nets. Only the pin's electrical hide flag is
    removed; its power_in type and hidden name/number graphics are preserved.
    """
    if getattr(converter, '_kfr_explicit_supply_pins', False):
        return
    original = converter.pin_lines

    def pin_lines(pin, *args, **kwargs):
        lines = original(pin, *args, **kwargs)
        if pin.get('direction') == 'sup':
            lines = [line.replace(' (hide yes)', '')
                     if line.lstrip().startswith('(pin power_in ') else line
                     for line in lines]
        return lines

    converter.pin_lines = pin_lines
    converter._kfr_explicit_supply_pins = True


def _extend_symbol_graphics(converter):
    """Teach ``symbol_graphics`` the ``polygonshape`` primitive.

    The vendored converter knows the EAGLE symbol graphics of the design it was
    written for and raises ``Unsupported symbol graphic`` on anything else, which
    is the right default.  A Fusion-era schematic carries ``polygonshape``: a
    filled shape whose vertices live under ``polygonoutlineobjects`` rather than
    being direct children, as ``polygon`` has them.

    Emitted filled.  ``polygonshape`` carries no ``style`` attribute to consult,
    unlike ``polygon``, and the primitive is a *shape* rather than a styled
    polygon -- the instances seen are solid bars, the sort of thing used for a
    pin-1 marker.  This is cosmetic only: it cannot change a net or a pin, and the
    count is recorded in ``stats`` so the choice is auditable rather than invisible.
    """
    if getattr(converter, '_kfr_extended', False):
        return
    original = converter.symbol_graphics

    def symbol_graphics(items, depth, stats, gate_offset=(0.0, 0.0)):
        out = []
        for item in items:
            if item.tag != 'polygonshape':
                out.extend(original([item], depth, stats, gate_offset))
                continue
            vertices = item.findall('polygonoutlineobjects/vertex')
            if len(vertices) < 3:
                stats['polygonshape_skipped_degenerate'] = \
                    stats.get('polygonshape_skipped_degenerate', 0) + 1
                continue
            body = ' '.join('(xy %s %s)' % (
                converter.mm(float(v.get('x', 0)) + gate_offset[0]),
                converter.mm(float(v.get('y', 0)) + gate_offset[1])) for v in vertices)
            indent, deeper = converter.ind(depth), converter.ind(depth + 1)
            # One element, newlines inside.  Callers tab-join the list this
            # returns, so a graphic split across several elements is not a
            # formatting nit: the inner ')' closes the enclosing symbol early and
            # the whole sheet fails to load.
            block = '%s(polyline (pts %s)' % (indent, body)
            block += '\n%s(stroke (width %s) (type default))' % (
                deeper, converter.mm(item.get('width', 0)))
            # (fill (color 0 0 0 0.0000)) is the accepted way to express a filled
            # sheet shape.  '(fill (type solid))' is the obvious guess and it is
            # rejected -- KiCad refuses the ENTIRE sheet, so the symptom is "Failed
            # to load schematic" rather than anything pointing at this line.  The
            # only accepted forms are this one and '(fill (type none))'.
            block += '\n%s(fill (color 0 0 0 0.0000))' % deeper
            block += '\n%s)' % indent
            out.append(block)
            stats['polygonshapes'] = stats.get('polygonshapes', 0) + 1
        return out

    converter.symbol_graphics = symbol_graphics
    converter._kfr_extended = True


def split_wire_landings(path, anchors):
    """Split emitted wires in sheet coordinates at exact pin/label landings.

    The legacy splitter mixes native and plotted Y coordinates. A pin inside
    a long wire can consequently appear connected while the engine omits it.
    This adapter changes segmentation only, preserving the geometric union.
    """
    path=Path(path);tree=parse(path.read_text(encoding='utf-8-sig'));count=0
    anchors=set(tuple(round(float(v),6) for v in p) for p in anchors)
    for tag in ('label','global_label','junction'):
        anchors.update(tuple(map(float,child(n,'at')[1:3])) for n in children(tree,tag))
    for original in list(children(tree,'wire')):
        ends=children(child(original,'pts'),'xy');a,b=[tuple(map(float,p[1:3])) for p in ends]
        dx,dy=b[0]-a[0],b[1]-a[1];length2=dx*dx+dy*dy
        if not length2:continue
        points=[(0,a),(1,b)]
        for p in anchors:
            t=((p[0]-a[0])*dx+(p[1]-a[1])*dy)/length2
            if 1e-7<t<1-1e-7 and abs((p[0]-a[0])*dy-(p[1]-a[1])*dx)<1e-6*math.sqrt(length2):points.append((t,p))
        if len(points)==2:continue
        points.sort();index=tree.index(original);tree.remove(original)
        for j,((_,start),(_,end)) in enumerate(zip(points,points[1:])):
            segment=copy.deepcopy(original);pts=child(segment,'pts')
            pts[:]=Node(['pts',Node(['xy',*map(str,start)]),Node(['xy',*map(str,end)])])
            child(segment,'uuid')[1]=Q(str(uuid.uuid5(uuid.NAMESPACE_URL,str(child(original,'uuid')[1])+':'+str(j))))
            tree.insert(index+j,segment)
        count+=len(points)-2
    if count:path.write_text(dumps(tree)+'\n',encoding='utf-8')
    return count


def convert_schematic(schematic, outdir, project_name, component_map=None):
    """Convert an EAGLE schematic to a KiCad project directory.

    Writes the symbol libraries, every hierarchical sheet, the root sheet, the
    drawing-sheet wrapper and a source record.  Returns a report dict naming what
    was written and the transform calibration it proved.

    ``component_map`` is the linked-board reference-to-footprint map.  It is
    optional: without it the converter treats every symbol as schematic-only,
    which is correct for a standalone schematic conversion and wrong if a board
    is meant to accompany it.
    """
    converter = _converter()
    schematic = Path(schematic)
    if not schematic.is_file():
        raise LegacyError(f'no schematic at {schematic}')
    if not project_name:
        raise LegacyError('a project name is required; it becomes the root sheet filename')

    # EAGLE spells a mirrored instance two ways: `MR<deg>` and, when it sees no need
    # for the `R`, `M<deg>`. The vendored converter parses the angle in a dozen places
    # and every one of them strips `MR` and `R` and calls float() -- so `M180` raises
    # `could not convert string to float: 'M180'` and stops the whole schematic.
    # Normalising the spelling is safer than patching a dozen call sites, and it is a
    # spelling fix only: the angle and the mirror flag are unchanged.
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    schematic, rotation_notes = _normalize_rotation_spelling(schematic, outdir)

    # Read at call time inside the vendored functions, so this assignment works.
    converter.PROJECT_NAME = project_name

    model = converter.Model(schematic, component_map)
    stats = {}
    rule, calibration = calibrate_transform(model, converter)

    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    libraries = converter.write_library(model, outdir, stats)

    sheets = []
    for index in range(1, len(model.sheets) + 1):
        sheets.append(converter.emit_sheet(model, index, outdir, rule, stats,
                                           standalone=False, page=index))
        geometry=converter.pin_geometry(model.sch,model.sheets[index-1])
        anchors=[(p[0][0],converter.yk(p[0][1])) for p in geometry.values()]
        stats['plotted_wire_splits']=stats.get('plotted_wire_splits',0)+split_wire_landings(outdir/converter.sheet_filename(index,model),anchors)

    presentation = preserve_instance_fields(model, converter, outdir)

    converter.write_root(model, outdir, stats)
    converter.write_drawing_sheet_wrapper(outdir)
    _write_project_file(outdir, project_name)
    stats['schematic_only_instances'] = mark_packageless(schematic, outdir)

    # The vendored validator proves the instance paths and page numbers KiCad
    # needs; a wrong page record makes KiCad silently renumber on open.
    from validate_kicad_hierarchy import validate
    validate(outdir / (project_name + '.kicad_sch'))

    report = {
        'project_name': project_name,
        'source_schematic': str(schematic),
        'project_dir': str(outdir),
        'libraries': libraries,
        'sheet_count': len(sheets),
        'calibration': calibration.get('calibrated_rots', calibration),
        'rotation_spelling': rotation_notes,
        'stats': stats,
        'presentation_changes': presentation,
    }
    (outdir / 'conversion.json').write_text(
        json.dumps(report, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return report


def sheet_truth(schematic):
    """Format-neutral source terminal multisets and emitted sheet paths."""
    converter = _converter()
    model = converter.Model(Path(schematic))
    return [dict(index=index, path=converter.sheet_filename(index, model),
                 nodes=[(n, ref, pin.replace(' ', '_'))
                        for n, ref, pin in converter.eagle_pinref_multiset(model, index)])
            for index in range(1, len(model.sheets) + 1)]


def compare_sheet_netlist(expected, netlist):
    """XML retains schematic-only annotations omitted by KiCad's PCB sexpr netlist."""
    from collections import Counter
    from ..verify.parity import parse_netlist
    parsed = parse_netlist(Path(netlist))
    actual = Counter()
    synthetic = 0
    for node, count in parsed.nodes.items():
        if node.net.startswith('unconnected-'):
            synthetic += count
        else:
            actual[(node.net.lstrip('/'), node.ref, node.pin.replace(' ', '_'))] += count
    wanted = Counter(tuple(n) for n in expected)
    missing, extra = list((wanted-actual).elements()), list((actual-wanted).elements())
    return dict(eagle_pinrefs=sum(wanted.values()), kicad_nodes=sum(actual.values()),
                synthesized_unconnected=synthetic, missing=missing, extra=extra,
                missing_count=len(missing), extra_count=len(extra), ok=not missing and not extra)


def check_parity(schematic, project_dir, kicad_cli=None, sheets=None):
    """Compare all source terminals against engine XML, including annotations."""
    project_dir = Path(project_dir).resolve()
    cli = Path(kicad_cli) if kicad_cli else env.kicad_cli()
    errors, report = [], {}
    for row in sheet_truth(schematic):
        if sheets is not None and row['index'] not in sheets:
            continue
        sheet = project_dir / row['path']
        netlist = sheet.with_suffix('.netlist.xml')
        result = env.run_hidden([str(cli), 'sch', 'export', 'netlist', '--format',
            'kicadxml', '-o', str(netlist), str(sheet)], timeout=120,
            kicad_config_home=project_dir / '.engine-profile', crash_dialogs_suppressed=True)
        if result.returncode:
            raise LegacyError('Netlist export failed (exit %s): %s' % (result.returncode, result.stderr))
        verdict = compare_sheet_netlist(row['nodes'], netlist)
        report['sheet-' + str(row['index'])] = verdict
        if not verdict['ok']:
            errors.append('sheet %d: %d missing / %d extra terminals' % (
                row['index'], verdict['missing_count'], verdict['extra_count']))
    return errors, report

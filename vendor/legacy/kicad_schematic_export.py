"""Export the governed EAGLE/Fusion schematic to a KiCad project.

Subcommands (plain python; only parity shells out to kicad-cli):
  library --input <sch> --outdir <dir>       one .kicad_sym per embedded library
  sheet   --input <sch> --sheet <1..N> --project-dir <dir>
          one sheet under sheets/<NN>-<slug>.kicad_sch (standalone; the
          one-sheet proof and the render review use this)
  project --input <sch> --outdir <dir>       library + all sheets + root +
          sym-lib-table + evidence (.kicad_sch/.kicad_sym in KiCad 9.0.7
          formats; subsheet instance paths get the root prefix)
  parity  --input <sch> --sheet-dir <dir> --sheets 1,2
          KiCad netlist export vs the EAGLE pinref model, pin-level
          (net, reference, pad) multiset comparison per sheet.

Conventions (verified facts, not beliefs):
- Sheet space: A3 landscape 420 x 297; KiCad y' = 297.18 - y keeps the
  1.27 mm lattice anchored to 0 in KiCad space.
- EAGLE pin connection point = the pin element ORIGIN (net wires touch it,
  census 1793 origin / 0 lead-end / 555 zero-length). KiCad pin at = lib-space
  origin with angle = EAGLE pin rot; KiCad draws the lead from the connection
  point into the body, EAGLE the other way - rotation angle still matches.
- Instance orientation: EAGLE R(theta) -> KiCad angle theta; MR(theta) ->
  angle theta+180 with (mirror x). calibrate_transform() proves this against
  schematic_geometry.pin_geometry for every zero-offset-gate instance.
- EAGLE gate x/y offsets are per-gate layout metadata, not symbol-space
  content: schematic <instance> elements are placed per gate and already
  carry the gate origin (verified on sheet 4 — the AQY212EHAX gate offset is
  (-21.59, +5.08) yet its net wires touch instance + pin origin, matching
  the pin_geometry oracle). The export ignores gate offsets everywhere and
  asserts every landing against pin_geometry.
- EAGLE net labels may carry a small display offset from their wire (census
  2026-10-05: 17 labels at 1.27 mm, one at 3.81 mm); KiCad connects a label
  only where its anchor lies on a wire, so emitted labels are snapped onto
  the nearest point of their net's wires (snap_label).
- Power devices (PWR_*, SUPPLY_*, Power_Symbols) become ordinary wired
  symbols with no (power) flag: net names come solely from emitted labels, so
  the netlist oracle sees EAGLE net names verbatim. Cross-sheet nets emit
  global labels (KiCad joins global labels by name, like EAGLE joins equal
  nets); single-sheet nets emit local labels. Every net gets at least one
  label (synthetic at a deterministic wire endpoint when EAGLE had none).
- Pinrefs whose landing lies strictly inside a wire: the wire is split there
  so the pin endpoint touches a wire endpoint. EAGLE junctions and T-touches
  (wire endpoint inside another wire of the same net) become explicit
  (junction ...) items.
- Collinear overlapping wire segments of one net (EAGLE allows wire-on-wire
  overlap) are unioned into disjoint intervals per axis line: KiCad
  9.0.7's connectivity splits a wire graph at an overlap (sheet 8 netlist
  dropped connected pins, verified 2026-10-05) while KiCad 10 unions them.
  The union keeps the geometry KiCad-identical for both versions.
- Pin numbers are the EAGLE connect pad names (what EAGLE pinref resolves
  to); unpackaged devices fall back to pin names.
- The A3 frame device (no pins, pure graphics) and the one decorative bus are
  SKIPPED at this stage; both are stage-3 decisions. Sheet plain texts are
  emitted.
"""
from pathlib import Path
import argparse, json, math, re, subprocess, sys, uuid
import xml.etree.ElementTree as E

sys.path.insert(0, str(Path(__file__).resolve().parent))
from schematic_geometry import pin_geometry

REPO = Path(__file__).resolve().parents[2]
ROOT_UUID_NS = uuid.UUID('0bfe1d5e-9f0e-5a11-b1d3-43546d6f706b')
HEIGHT_MM = 297.18                     # 234 x 1.27 mm (EAGLE A3 height is 297)
SCHEME = '20250114'                    # KiCad 9.0 schematic format
LIB_SCHEME = '20241209'                # KiCad 9.0 symbol library format
KICAD10 = 'C:/Users/slvwa/AppData/Local/Programs/KiCad/10.0/bin/kicad-cli.exe'
LENGTHS = {'point': 0, 'short': 2.54, 'middle': 5.08, 'long': 7.62}
# KiCad's pin-type tokens (re-verified by a token matrix in the stage-2
# bisect: bidi/unspec/opendrain/power_input/power_output all refuse the
# library; bidirectional/unspecified load in BOTH KiCad 9 and 10). EAGLE
# hiz -> tri_state, tri -> tri_state, oc -> open_collector.
PIN_TYPE = {'in': 'input', 'out': 'output', 'io': 'bidirectional',
            'hiz': 'tri_state',
            'tri': 'tri_state', 'pas': 'passive', 'sup': 'power_in',
            'pwr': 'power_out', 'nc': 'unconnected', 'oc': 'open_collector',
            'oem': 'open_emitter'}
PROJECT_NAME = 'wagniusMotion_RT1062'
TOL = 1e-5
STAGE2_NOTE = ('stage-2 one-sheet proof: A3 frames, decorative bus and '
               'placeholder >NAME/>VALUE texts are not emitted yet')

# ---------------------------------------------------------------- helpers ----


def uid(*parts):
    return str(uuid.uuid5(ROOT_UUID_NS, 'kicad-export/' + '/'.join(map(str, parts))))


def esc(text):
    """Quote-safe, KiCad-load-safe escaping for string values.

    KiCad refuses schematic/library files whose string values carry raw
    control characters — a multi-line layer-97 note with literal newlines
    failed the whole schematic load in both versions (stage-3 sheet-2
    bisect). Newlines/tabs/CRs must be the \\n, \\t, \\r escapes.
    """
    return (str(text).replace('\\', '\\\\').replace('"', '\\"')
            .replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t'))


def q(text):
    return '"%s"' % esc(text)


def mm(v):
    out = ('%.6f' % float(v)).rstrip('0').rstrip('.')
    return out if out not in ('', '-0') else '0'


def yk(y):
    """EAGLE sheet y (up) -> KiCad sheet y (down)."""
    return HEIGHT_MM - float(y)


def ind(d):
    return '\t' * d


def slug(name):
    return (re.sub(r'[^A-Za-z0-9._>-]+', '-', name.strip()).strip('-') or 'lib')[:48]


def ksym(name):
    """KiCad-acceptable symbol NAME from an EAGLE/Fusion deviceset name.

    Fusion deviceset names may carry a colon (the TE connector is named
    'TE_CONNECTIVITY_AMP_CONNECTORS_PN:7-188275-8'); KiCad reads ':' as the
    library-nickname separator inside symbol names and such a root symbol
    makes KiCad 10 refuse the whole library with "Unable to load library"
    (verified by name-character matrix in the stage-2 bisect). Digits, '-',
    '.', '/' are accepted. The raw name is kept as the Value property text.
    """
    return name.replace(':', '_')


# ------------------------------------------------------------------ model ----


class Model:
    def __init__(self, path, component_map=None):
        self.path = Path(path)
        self.component_map = component_map
        root = E.parse(self.path).getroot()
        self.sch = root.find('drawing/schematic')
        self.libs = {}
        for lib in self.sch.findall('libraries/library'):
            self.libs[(lib.get('name'), lib.get('urn', ''))] = lib
        self.lib_by_name = {name: lib for (name, _), lib in self.libs.items()}
        self.parts = {p.get('name'): p for p in self.sch.findall('parts/part')}
        self.virtual_refs = ({name:'#PWR%04d' % i for i,name in enumerate(sorted(set(self.parts)-set(component_map)),1)}
                             if component_map is not None else {})
        self.sheets = self.sch.findall('sheets/sheet')
        self.net_sheets = {}
        for idx, sheet in enumerate(self.sheets, 1):
            for net in sheet.findall('nets/net'):
                self.net_sheets.setdefault(net.get('name'), set()).add(idx)
        self._pad_maps = {}
        self._gate_index = {}

    def deviceset_of(self, part_name):
        part = self.parts[part_name]
        lib = self.lib_by_name[part.get('library')]
        ds = lib.find("devicesets/deviceset[@name='%s']" % part.get('deviceset'))
        assert ds is not None, f'deviceset missing for part {part_name}'
        return lib, ds

    def pad_map_deviceset(self, libname, ds):
        """(gate, pin name) -> connect pad name across the deviceset's devices.

        EAGLE connect rows are keyed by gate AND pin (the same pin name
        repeats in different gates of a quad with different pad numbers), so
        the map is gate-scoped. Devices all agree (checked on load).
        """
        key = (libname, ds.get('name'))
        if key in self._pad_maps:
            return self._pad_maps[key]
        table, conflicts = {}, {}
        for dev in ds.findall('devices/device'):
            for c in dev.findall('connects/connect'):
                pin = (c.get('gate') or '', c.get('pin'))
                pad = c.get('pad')
                if pin in table and table[pin] != pad:
                    conflicts.setdefault(pin, {table[pin]}).add(pad)
                table[pin] = pad
        assert not conflicts, f'{key} devices disagree on pad names: {conflicts}'
        self._pad_maps[key] = table
        return table

    def pad_map(self, part_name):
        """Full (gate, pin name) -> pad map for a part's deviceset."""
        lib, ds = self.deviceset_of(part_name)
        return self.pad_map_deviceset(lib.get('name'), ds)

    def unit_of(self, libname, dsname, gate_name):
        """1-based unit index of a gate within the deviceset."""
        key = (libname, dsname, gate_name)
        if key not in self._gate_index:
            lib = self.lib_by_name[libname]
            ds = lib.find("devicesets/deviceset[@name='%s']" % dsname)
            assert ds is not None, f'{libname} deviceset {dsname} missing'
            names = [g.get('name') for g in ds.findall('gates/gate')]
            self._gate_index[key] = names.index(gate_name) + 1
        return self._gate_index[key]

    def gate_symbol(self, libname, ds, gate_name):
        g = ds.find("gates/gate[@name='%s']" % gate_name)
        assert g is not None, f'{libname}/{ds.get("name")} gate {gate_name} missing'
        lib = self.lib_by_name[libname]
        symbol = lib.find("symbols/symbol[@name='%s']" % g.get('symbol'))
        assert symbol is not None, f'{libname} symbol {g.get("symbol")} missing'
        return symbol, g


# ---------------------------------------------------- instance transform ----
#
# EAGLE: terminal = translate(inst.xy, R(theta) o Mx(p)) with Mx = (-x, y) -
# exactly schematic_geometry.pin_geometry's `transform` (the oracle).


def eagle_terminal(inst, point, gate_offset=(0.0, 0.0)):
    """EAGLE absolute landing of a symbol-space point on a placed instance.

    Schematic <instance> elements are placed per gate and carry the gate
    symbol origin directly, so gate_offset must stay (0, 0) — the deviceset's
    gate x/y is layout metadata only (verified on sheet 4: net wires touch
    instance + pin origin although the AQY212EHAX gate offset is
    (-21.59, +5.08); the pin_geometry oracle never applies it either).
    The parameter is kept for call-site clarity and asserted clean below.
    """
    assert gate_offset == (0.0, 0.0), \
        'gate offsets are layout metadata and must not shift landings'
    theta = float(inst.get('rot', 'R0').replace('MR', '').replace('R', '') or '0')
    mirror = 'M' in inst.get('rot', 'R0')
    ang = math.radians(theta)
    c, s = math.cos(ang), math.sin(ang)
    m = -1.0 if mirror else 1.0
    x, y = point
    mx, my = m * x, y
    return (float(inst.get('x')) + mx * c - my * s,
            float(inst.get('y')) + mx * s + my * c)


def candidates_for(theta):
    out = []
    for mirror in (None, 'x'):
        for angle in (theta % 360, (-theta) % 360):
            out.append((mirror, 'rot_first', angle))
    return out


def apply_candidate(point, mirror, order, angle):
    """KiCad instance transform of a lib-space point -> sheet-space offset.

    Lib space is y-up like EAGLE. KiCad applies rotation first, then mirror,
    then flips y into the y-down sheet frame (verified empirically: a pin
    (at 5.08 -2.54) with an unrotated instance connects at instance_y + 2.54,
    and (mirror x) at angle 90 maps (5.08, 2.54) to instance + (-2.54, 5.08)).
    """
    assert order == 'rot_first', 'KiCad is rotate-first (verified empirically)'
    x, y = point
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    x, y = x * c - y * s, x * s + y * c          # R_yup: visual CCW in lib space
    if mirror == 'x':
        x, y = x, -y                             # (mirror x) cancels the sheet flip
    return x, -y                                 # sheet frame is y-down


def calibrate_transform(model, verbose=True):
    """Derive the rot -> (angle, mirror) mapping from the real instances.

    Truth: pin_geometry terminal landings (EAGLE space), flipped into KiCad
    space and expressed as an offset from the instance anchor. Zero-offset
    gates only: EAGLE's gate symbol offset has no KiCad equivalent and the
    one non-zero-offset gate in this design is display-only (AQY212EHAX).
    """
    samples, instances_checked = {}, {}
    for sidx, sheet in enumerate(model.sheets, 1):
        truth = pin_geometry(model.sch, sheet)
        placed = {}
        for inst in sheet.findall('instances/instance'):
            placed.setdefault((inst.get('part'), inst.get('gate')), inst)
        for (part_name, gate_name), inst in placed.items():
            lib, ds = model.deviceset_of(part_name)
            gate = ds.find("gates/gate[@name='%s']" % gate_name)
            if (float(gate.get('x', 0) or 0), float(gate.get('y', 0) or 0)) != (0.0, 0.0):
                continue
            symbol = lib.find("symbols/symbol[@name='%s']" % gate.get('symbol'))
            pins = symbol.findall('pin')
            if not pins:
                continue
            rot = inst.get('rot', 'R0')
            want, pts = [], []
            for p in pins:
                landing = truth[(part_name, gate_name, p.get('name'))][0]
                want.append((landing[0] - float(inst.get('x')),
                             landing[1] - float(inst.get('y'))))       # y-up offsets
            assert len(want) == len(pins)
            # wanted KiCad sheet-space offsets (dx, -dy) from y-up EAGLE offsets
            want_k = [(wx, -wy) for wx, wy in want]
            pts = [(float(p.get('x')), float(p.get('y'))) for p in pins]
            best = None
            close = lambda a, b: all(abs(a[i] - b[i]) < 1e-6 for i in (0, 1))
            for cand in candidates_for(float(rot.replace('MR', '').replace('R', '') or 0)):
                if all(close(apply_candidate(pt, *cand), w)
                       for pt, w in zip(pts, want_k)):
                    best = cand
                    break
            assert best is not None, (
                'no candidate transform reproduces rot %r for %s/%s (sheet %d)'
                % (rot, part_name, gate_name, sidx))
            if rot in samples:
                assert samples[rot] == best, (
                    'inconsistent transform for rot %s: %s vs %s' % (rot, samples[rot], best))
            samples[rot] = best
            instances_checked[rot] = instances_checked.get(rot, 0) + 1
    rule = {}
    for rot, (mirror, order, angle) in samples.items():
        # Derivation (lib space = EAGLE y-up, KiCad rotate-first):
        #   no mirror: FLIP(R(theta) q) -> angle = theta
        #   mirror x:  T = R(a); target FLIP(R(theta) M q) = M R M(q) = R(-theta)
        theta = float(rot.replace('MR', '').replace('R', '') or '0') % 360
        if mirror == 'x':
            expected = ('x', 'rot_first', (360 - theta) % 360)
        else:
            expected = (None, 'rot_first', theta)
        assert (mirror, order, angle) == expected, (
            f'calibrated {rot!r} -> {(mirror, order, angle)} but rule is {expected}; '
            'review apply_candidate/order semantics')
        rule[rot] = (angle, mirror)
        if verbose:
            print(f'calibrated {rot:5s} -> angle {angle} mirror {mirror}')
    report = {
        'transform_rule': {'no_mirror': 'angle = eagle theta',
                           'mirrored': 'angle = theta + 180, (mirror x)'},
        'calibrated_rots': {rot: {'angle': a, 'mirror': m}
                            for rot, (a, m) in rule.items()},
        'instances_checked': instances_checked,
        'oracle': 'schematic_geometry.pin_geometry terminal landings',
        'curved_note': '17 curved decorative symbol wires: arc sign unverified (render gate)'}
    return rule, report


# ------------------------------------------------------------- symbol lib ----


def pin_lines(pin, pad_map, stats, gate_offset=(0.0, 0.0), depth=3, expand_pads=False, separate_unconnected=False):
    """Symbol pins in lib space. gate_offset stays (0, 0): <instance>
    placement is per gate, so the deviceset's gate x/y is layout metadata
    that must never shift symbol content (see eagle_terminal)."""
    x, y = float(pin.get('x', '0')) + gate_offset[0], \
        float(pin.get('y', '0')) + gate_offset[1]
    name = pin.get('name', '') or '?'
    rot = pin.get('rot', 'R0')
    assert not rot.startswith('M'), 'mirrored pin unsupported: ' + name
    theta = float(rot.replace('R', '') or '0') % 360
    # KiCad stores pin orientation as one of four enums: a non-axis angle
    # (e.g. 45) refuses the library load in BOTH KiCad 9 and 10 (stage-2
    # bisect). EAGLE libraries here only use R0/R90/R180/R270 (census
    # 2026-10-05); refuse anything else instead of corrupting the output.
    assert theta % 90 == 0, 'non-axis pin rot %s on %s' % (rot, name)
    length = LENGTHS.get(pin.get('length', 'middle'), 5.08)
    number = pad_map.get(name, name)
    if expand_pads and name in pad_map and len(number.split())>1:
        # An EAGLE logical pin can connect several real lands. A single KiCad
        # pin numbered "F6 F7" becomes F6_F7 and cannot match either PCB pad.
        # Stack real pad-numbered pins at the same electrical landing instead.
        import copy
        result=[]
        for i,pad in enumerate(number.split()):
            member=copy.deepcopy(pin)
            if i:
                member.set('visible','off')
                if separate_unconnected:
                    # Unwired NC lands must not gain a connection merely by
                    # sharing the graphic pin's position in the source symbol.
                    member.set('x',str(float(pin.get('x','0'))+i*.254))
                    member.set('y',str(float(pin.get('y','0'))+i*.254))
            result+=pin_lines(member,{name:pad},stats,gate_offset,depth)
        stats['expanded_pad_groups']=stats.get('expanded_pad_groups',0)+1
        return result
    hidden = pin.get('visible', '') == 'off'
    lines = ['%s(pin %s line (at %s %s %s) (length %s)%s' % (
        ind(depth), PIN_TYPE.get(pin.get('direction', 'pas'), 'bidirectional'),
        mm(x), mm(y), mm(theta), mm(length), ' (hide yes)' if hidden else '')]
    lines.append('%s\t(name %s (effects (font (size 1.016 1.016))%s))' % (
        ind(depth), q(name), ' (hide yes)' if hidden else ''))
    lines.append('%s\t(number %s (effects (font (size 1.016 1.016))%s))' % (
        ind(depth), q(number), ' (hide yes)' if hidden else ''))
    lines.append('%s)' % ind(depth))
    stats['pins'] = stats.get('pins', 0) + 1
    return lines


def arc_mid(x1, y1, x2, y2, curve):
    """Arc midpoint in EAGLE space (y-up).

    EAGLE's curve attribute is the SWEPT ANGLE in degrees (-359.9..359.9),
    positive counterclockwise (EAGLE WIRE docs, y-up space) — not a
    sagitta distance. Verified 2026-10-05 by render comparison after the
    exporter's original sagitta misread drew giant circles.
    """
    theta = math.radians(curve)
    dx, dy = x2 - x1, y2 - y1
    dist = math.hypot(dx, dy)
    assert abs(curve) < 359.9 and dist > 1e-9, 'unsupported EAGLE arc'
    R = dist / (2.0 * abs(math.sin(theta / 2.0)))
    d = dist / (2.0 * math.tan(theta / 2.0))   # signed along the left normal
    nx, ny = -dy / dist, dx / dist
    cx, cy = (x1 + x2) / 2.0 + nx * d, (y1 + y2) / 2.0 + ny * d
    # mid point: rotate P1 about the center by theta/2 (CCW positive)
    a1 = math.atan2(y1 - cy, x1 - cx)
    am = a1 + theta / 2.0
    return (cx + R * math.cos(am), cy + R * math.sin(am))


def eagle_text_justify(align):
    """EAGLE text align -> KiCad justify keywords.

    EAGLE's implicit default is bottom-left anchored; KiCad's is centered,
    so an empty align must become explicit '(justify left bottom)' or all
    plain texts (frame, title block) shift by half their width (verified by
    the 2026-10-05 render gate).
    """
    tokens = [a for a in (align or '').split('-') if a in ('bottom', 'top', 'left', 'right')]
    if not tokens:
        tokens = ['left', 'bottom']
    return ' '.join(tokens)


def symbol_graphics(items, depth, stats, gate_offset=(0.0, 0.0)):
    """EAGLE symbol graphics -> KiCad body graphics in lib space (y-up, like EAGLE)."""
    out = []
    for c in items:
        tag = c.tag
        if tag == 'description':
            continue                     # EAGLE HTML description; not drawn
        if tag == 'text':
            text = (c.text or '')
            if text.startswith('>'):
                stats['placeholders_dropped'] = stats.get('placeholders_dropped', 0) + 1
                continue
            x, y = float(c.get('x', '0')) + gate_offset[0], \
                float(c.get('y', '0')) + gate_offset[1]
            theta = float(c.get('rot', 'R0').replace('R', '') or '0') % 360
            just = eagle_text_justify(c.get('align'))
            size = mm(c.get('size', '1.27'))
            out.append('%s(text %s' % (ind(depth), q(text)))
            out.append('%s\t(at %s %s %s)' % (ind(depth), mm(x), mm(y), mm(theta)))
            effect = '(effects (font (size %s %s))' % (size, size)
            if just:
                effect += ' (justify %s)' % just
            out.append('%s\t%s)' % (ind(depth), effect + ')'))
            continue
        if tag == 'wire' and c.get('curve'):
            x1, y1 = float(c.get('x1')) + gate_offset[0], float(c.get('y1')) + gate_offset[1]
            x2, y2 = float(c.get('x2')) + gate_offset[0], float(c.get('y2')) + gate_offset[1]
            mx, my = arc_mid(x1, y1, x2, y2, float(c.get('curve')))
            out.append('%s(arc (start %s %s) (mid %s %s) (end %s %s)' % (
                ind(depth), mm(x1), mm(y1), mm(mx), mm(my), mm(x2), mm(y2)))
            out.append('%s\t(stroke (width %s) (type default))\n%s\t(fill (type none))\n%s)'
                       % (ind(depth), mm(c.get('width', '0')), ind(depth), ind(depth)))
            stats['arcs'] = stats.get('arcs', 0) + 1
            continue
        if tag == 'rectangle':
            out.append('%s(rectangle (start %s %s) (end %s %s)' % (
                ind(depth), mm(float(c.get('x1', '0')) + gate_offset[0]),
                mm(float(c.get('y1', '0')) + gate_offset[1]),
                mm(float(c.get('x2', '0')) + gate_offset[0]),
                mm(float(c.get('y2', '0')) + gate_offset[1])))
        elif tag == 'circle':
            out.append('%s(circle (center %s %s) (radius %s)' % (
                ind(depth), mm(float(c.get('x', '0')) + gate_offset[0]),
                mm(float(c.get('y', '0')) + gate_offset[1]), mm(c.get('r', '0'))))
        elif tag == 'wire':
            out.append('%s(polyline (pts (xy %s %s) (xy %s %s))' % (
                ind(depth),
                mm(float(c.get('x1')) + gate_offset[0]),
                mm(float(c.get('y1')) + gate_offset[1]),
                mm(float(c.get('x2')) + gate_offset[0]),
                mm(float(c.get('y2')) + gate_offset[1])))
        elif tag == 'polygon':
            pts = [(float(v.get('x')) + gate_offset[0],
                    float(v.get('y')) + gate_offset[1])
                   for v in c.findall('vertex')]
            body = ' '.join('(xy %s %s)' % (mm(px), mm(py)) for px, py in pts)
            out.append('%s(polyline (pts %s)' % (ind(depth), body))
        else:
            raise AssertionError('Unsupported symbol graphic: ' + tag)
        out[-1] += '\n%s(stroke (width %s) (type default))\n%s(fill (type %s))\n%s)' % (
            ind(depth + 1), mm(c.get('width', '0')),
            ind(depth + 1), 'solid' if c.get('style', '') == 'filled' else 'none',
            ind(depth))
    return out


# ---------------------------------------------------------------- labels ----

# EAGLE labels attach to their net but the stored anchor may sit a display
# offset away from the wire (census 2026-10-05: 17 labels at 1.27 mm, one at
# 3.81 mm, one dangling 10.16 mm: sheet-2 MOTOR1_OUT1). KiCad connects a
# label only where its anchor lies on a wire.
LABEL_SNAP_MAX = 25.4                  # sanity bound, not the connection test


def project_point(px, py, x1, y1, x2, y2):
    """(px, py) clamped onto the segment, the exact on-wire landing."""
    dx, dy = x2 - x1, y2 - y1
    seg_len2 = dx * dx + dy * dy
    t = 0.0 if not seg_len2 else max(0.0, min(
        1.0, ((px - x1) * dx + (py - y1) * dy) / seg_len2))
    return (x1 + t * dx, y1 + t * dy)


def touches(point, x1, y1, x2, y2):
    return math.dist(point, project_point(point[0], point[1], x1, y1, x2, y2)) <= TOL


def union_collinear_wires(wires):
    """Merge collinear overlapping (and touching) wires of one net.

    Returns (union_wires, removed_count); wires are (netname, x1, y1, x2, y2).

    EAGLE sheets contain collinear overlapping wire segments (a short wire
    fully inside a longer one of the same net). KiCad 10's connection engine
    treats the union correctly, but KiCad 9.0.7's schematic connectivity
    splits the wire graph at an overlap: on sheet 8 the four pins
    C37/1, C38/1, C39/1 and R38/1 of VIN24_PROTECTED lost their connection
    (verified by netlist export in 9.0.7 vs 10.0.6 and by the pin_geometry
    oracle, 2026-10-05). Unioning per net + axis line keeps the geometric
    union identical for both versions. Diagonals pass through untouched.
    """
    buckets, passthrough = {}, []
    for w in wires:
        netname, x1, y1, x2, y2 = w
        if abs(x1 - x2) <= TOL:
            axis, key = 'v', (netname, 'v', round(x1, 6))
            lo, hi = min(y1, y2), max(y1, y2)
        elif abs(y1 - y2) <= TOL:
            axis, key = 'h', (netname, 'h', round(y1, 6))
            lo, hi = min(x1, x2), max(x1, x2)
        else:
            passthrough.append(w)
            continue
        buckets.setdefault(key, []).append((lo, hi))
    out = list(passthrough)
    removed = 0
    for (netname, axis, const), intervals in buckets.items():
        intervals.sort()
        pieces, cur = [], None
        for lo, hi in intervals:
            if cur is None:
                cur = [lo, hi]
            elif lo <= cur[1] + TOL:          # overlap or shared endpoint
                cur[1] = max(cur[1], hi)
            else:
                pieces.append(cur)
                cur = [lo, hi]
        if cur is not None:
            pieces.append(cur)
        removed += len(intervals) - len(pieces)
        for lo, hi in pieces:
            out.append((netname, const, lo, const, hi) if axis == 'v'
                       else (netname, lo, const, hi, const))
    return out, removed


def snap_label(point, netname, wires):
    """Snap a label anchor onto the nearest usable point of its own net's wires.

    Candidates are the label's projection (clamped to the segment) on every
    wire of the net. A candidate is skipped when a foreign net's wire passes
    through it — KiCad would make the label join both nets. Returns
    ((x, y), True) for a snapped label, (point, False) when the label has
    no usable landing (detached display label; or no wires on the sheet).
    """

    def project(px, py, x1, y1, x2, y2):
        return project_point(px, py, x1, y1, x2, y2)

    x, y = point
    own, others = [], []
    for (n, x1, y1, x2, y2) in wires:
        (own if n == netname else others).append((x1, y1, x2, y2))
    cands = sorted((project(x, y, *seg) for seg in own),
                   key=lambda c: (round(math.dist((x, y), c), 6), c))
    for cand in cands:
        if any(math.dist(cand, project(*cand, *seg)) <= TOL for seg in others):
            continue
        d = math.dist((x, y), cand)
        if d <= LABEL_SNAP_MAX:
            return cand, True
        return point, False            # detached: farther than any display offset
    return point, False


def serialize_symbol(model, libname, ds, stats, namespace=None, base=2):
    """Serialize one deviceset as a KiCad symbol block.

    namespace = 'Lib:DS' for sheet lib_symbols; None for the library file
    (ksym('DS') — KiCad rejects ':' in symbol names). Units:
    <ksym(dsname)>_<gate_index>_1. Gate offsets are NOT baked in: instance
    placement is per gate, so symbol content stays at its raw coordinates.
    base=2 matches the sheet's lib_symbols depth; standalone library files
    use base=1.
    """
    dsname = ds.get('name')
    dsname_k = ksym(dsname)
    name = namespace or dsname_k
    prefix = ds.findtext('prefix') or '?'
    lib = model.lib_by_name[libname]
    pad_map = model.pad_map_deviceset(libname, ds)
    gates = ds.findall('gates/gate')
    parts = ['%s(symbol %s' % (ind(base), q(name)),
             '%s\t(exclude_from_sim no) (in_bom yes) (on_board yes)' % ind(base),
             '%s\t(property "Reference" %s (at 0 2.54 0)' % (ind(base), q(prefix)),
             '%s\t\t(effects (font (size 1.27 1.27)) (justify left bottom)))' % ind(base),
             '%s\t(property "Value" %s (at 0 -2.54 0)' % (ind(base), q(dsname)),
             '%s\t\t(effects (font (size 1.27 1.27)) (justify left bottom)))' % ind(base)]
    for gi, gate in enumerate(gates, 1):
        symbol = lib.find("symbols/symbol[@name='%s']" % gate.get('symbol'))
        assert symbol is not None, f'{libname} missing symbol {gate.get("symbol")}'
        gx, gy = float(gate.get('x', 0) or 0), float(gate.get('y', 0) or 0)
        parts.append('%s\t(symbol %s' % (ind(base), q(f'{dsname_k}_{gi}_1')))
        gate_pads = {pin: pad for (g, pin), pad in pad_map.items()
                     if g == gate.get('name')}
        for pin in symbol.findall('pin'):
            exported_pin=pin
            if model.component_map is not None and pin.get('direction')=='sup':
                # These are wired EAGLE supply annotations, not implicit KiCad
                # power nets. Hidden power_in pins would silently rename N$2
                # to GND in the current boot-strap sheet.
                import copy
                exported_pin=copy.deepcopy(pin);exported_pin.set('direction','pas')
            separate=False
            if model.component_map is not None:
                members=gate_pads.get(pin.get('name'),'').split()
                users=[n.get('name') for n in model.parts.values() if n.get('library')==libname and n.get('deviceset')==dsname and n.get('name') in model.component_map]
                separate=len(members)>1 and bool(users) and all(not(set(members)&set(model.component_map[ref]['connected_pads'])) for ref in users)
            parts += pin_lines(exported_pin, gate_pads, stats, (0.0, 0.0), depth=base + 1,
                               expand_pads=model.component_map is not None,separate_unconnected=separate)
        parts += symbol_graphics([c for c in symbol if c.tag != 'pin'],
                                 base + 1, stats, (0.0, 0.0))
        parts.append('%s\t)' % ind(base))
    parts.append('%s)' % ind(base))
    placeholders = {}
    for gate in gates:
        symbol = lib.find("symbols/symbol[@name='%s']" % gate.get('symbol'))
        slots = [(c.text or '', float(c.get('x')), float(c.get('y')))
                 for c in symbol.findall('text') if (c.text or '') in ('>NAME', '>VALUE')]
        if slots:
            placeholders[gate.get('name')] = slots
    return ''.join(parts), pad_map, placeholders


def write_library(model, outdir, stats):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    files = {}
    for (libname, urn), lib in sorted(model.libs.items()):
        fname = slug(libname) + '.kicad_sym'
        body = ['(kicad_symbol_lib', '\t(version %s)' % LIB_SCHEME,
                '\t(generator "wagniusMotion eagle schematic export")',
                '\t(generator_version "9.0")']
        for ds in lib.findall('devicesets/deviceset'):
            text = serialize_symbol(model, libname, ds, stats, base=1)[0]
            body.append(text)
        body.append(')')
        outpath = outdir / fname
        outpath.write_text('\n'.join(body) + '\n', encoding='utf-8')
        files[libname] = fname
    table = ['(sym_lib_table', '\t(version 7)']
    for libname in sorted(files):
        table.append('\t(lib (name %s) (type "KiCad") (uri "${KIPRJMOD}/%s")'
                     ' (options "") (descr %s))' % (q(slug(libname)), files[libname],
                                                    q(libname)))
    table.append(')')
    (outdir / 'sym-lib-table').write_text('\n'.join(table) + '\n', encoding='utf-8')
    return files


# --------------------------------------------------------------- sheet ----


def sheet_frame_graphics(model, stats, index, offset=(0.0, 0.0)):
    """EAGLE A3 frame symbol -> sheet-level drawing graphics lines.

    Approved Stage-3 decision (user, 2026-10-05): the A3 frame is free
    graphics, not a component instance. This preserves the frame lines, the
    wagnius logo (267 thin filled layer-97 rectangles) and the zone/caption
    texts. KiCad sheet graphics carry no (layer ...) token and no bare
    '(fill none)' — verified by probes in 9.0.7 and 10.0.6 on 2026-10-05 —
    so the EAGLE 97/98 distinction collapses to the schematic drawing
    layer, and EAGLE rectangles (always filled in EAGLE) emit
    '(fill (type solid))'. Documented compensation; see
    kicad-project-export.md.
    """
    lib = model.lib_by_name.get('to fusion wagniusMotion_RT1062')
    if lib is None:
        return []
    symbol = lib.find("symbols/symbol[@name='A3-1']")
    if symbol is None:
        return []
    fx, fy = offset
    out = []
    for w in symbol.findall('wire'):
        x1, y1 = float(w.get('x1')) + fx, float(w.get('y1')) + fy
        x2, y2 = float(w.get('x2')) + fx, float(w.get('y2')) + fy
        out.append('\t(polyline (pts (xy %s %s) (xy %s %s))\n'
                   '\t\t(stroke (width %s) (type solid))\n'
                   '\t\t(uuid %s)\n\t)' % (
                       mm(x1), mm(yk(y1)), mm(x2), mm(yk(y2)),
                       mm(w.get('width') or '0.254'),
                       q(uid('frame-line', index, w.get('x1'), w.get('y1'),
                             w.get('x2'), w.get('y2')))))
        stats['frame_lines'] = stats.get('frame_lines', 0) + 1
    for r in symbol.findall('rectangle'):
        x1, y1 = float(r.get('x1')) + fx, float(r.get('y1')) + fy
        x2, y2 = float(r.get('x2')) + fx, float(r.get('y2')) + fy
        w_bar, h_bar = abs(x2 - x1), abs(y2 - y1)
        # EAGLE rectangles are filled; sheet rectangles reject the needed
        # '(fill (type solid))' (both versions, verified by probe). Thin
        # scanline bars (the wagnius logo) render as an equal-height center
        # polyline — visually identical. Larger rects emit as outlines and
        # are recorded as a compensation.
        if h_bar <= 0.25 and w_bar > h_bar:
            ym = (y1 + y2) / 2.0
            out.append('\t(polyline (pts (xy %s %s) (xy %s %s))\n'
                       '\t\t(stroke (width %s) (type solid))\n'
                       '\t\t(uuid %s)\n\t)' % (
                           mm(min(x1, x2) + h_bar / 2.0), mm(yk(ym)),
                           mm(max(x1, x2) - h_bar / 2.0), mm(yk(ym)),
                           mm(h_bar),
                           q(uid('frame-rect', index, r.get('x1'), r.get('y1'),
                                 r.get('x2'), r.get('y2')))))
        elif w_bar <= 0.25 and h_bar > w_bar:
            xm = (x1 + x2) / 2.0
            out.append('\t(polyline (pts (xy %s %s) (xy %s %s))\n'
                       '\t\t(stroke (width %s) (type solid))\n'
                       '\t\t(uuid %s)\n\t)' % (
                           mm(xm), mm(yk(min(y1, y2) + w_bar / 2.0)),
                           mm(xm), mm(yk(max(y1, y2) - w_bar / 2.0)),
                           mm(w_bar),
                           q(uid('frame-rect', index, r.get('x1'), r.get('y1'),
                                 r.get('x2'), r.get('y2')))))
        else:
            out.append('\t(rectangle (start %s %s) (end %s %s)\n'
                       '\t\t(stroke (width %s) (type solid))\n'
                       '\t\t(fill (type none))\n'
                       '\t\t(uuid %s)\n\t)' % (
                           mm(x1), mm(yk(y1)), mm(x2), mm(yk(y2)),
                           mm(r.get('width') or '0'),
                           q(uid('frame-rect', index, r.get('x1'), r.get('y1'),
                                 r.get('x2'), r.get('y2')))))
            stats['frame_rects_outlined'] = stats.get('frame_rects_outlined', 0) + 1
        stats['frame_rects'] = stats.get('frame_rects', 0) + 1
    for t in symbol.findall('text'):
        content = t.text or ''
        if content.startswith('>'):
            stats['placeholders_dropped'] = stats.get('placeholders_dropped', 0) + 1
            continue
        x, y = float(t.get('x', '0')) + fx, float(t.get('y', '0')) + fy
        theta = float(t.get('rot', 'R0').replace('R', '') or '0') % 360
        size = mm(t.get('size', '1.27'))
        just = eagle_text_justify(t.get('align'))
        effect = '(effects (font (size %s %s)) (justify %s))' % (size, size, just)
        out.append('\t(text %s\n\t\t(at %s %s %s)\n'
                   '\t\t%s\n\t\t(uuid %s)\n\t)' % (
                       q(content), mm(x), mm(yk(y)), mm(theta), effect,
                       q(uid('frame-text', index, t.get('x', '0'),
                             t.get('y', '0'), content))))
        stats['frame_texts'] = stats.get('frame_texts', 0) + 1
    return out


WKS_TEMPLATE = (
    '(page_layout\n'
    '\t(setup (textsize 1.5 1.5) (linewidth 0.15) (textlinewidth 0.15)\n'
    '\t\t(left_margin 5) (right_margin 5) (top_margin 5) (bottom_margin 5))\n'
    '\t(line (name "off") (start 0 -30 ltcorner) (end 20 -30 ltcorner)\n'
    '\t\t(linewidth 0.1))\n'
    ')\n')


def write_drawing_sheet_wrapper(project_dir):
    """Write the borderless project drawing sheet and wire it into .kicad_pro.

    KiCad's default A3 drawing sheet draws its own title block, which
    overlaps the governed EAGLE A3 frame now emitted as sheet graphics
    (verified in the 2026-10-05 render gate). A page layout with zero
    drawing elements was NOT honored (KiCad rendered the default template
    anyway), so the wrapper keeps one off-page marker line. The sheet's
    title_block metadata stays in every .kicad_sch; the EAGLE layer-97
    title texts carry the visible project data.
    """
    outdir = Path(project_dir)
    (outdir / (PROJECT_NAME + '.kicad_wks')).write_text(WKS_TEMPLATE, encoding='utf-8')
    pro = outdir / (PROJECT_NAME + '.kicad_pro')
    if pro.is_file():
        data = json.loads(pro.read_text(encoding='utf-8'))
        wanted = PROJECT_NAME + '.kicad_wks'
        if data.get('schematic', {}).get('page_layout_descr_file') != wanted:
            data.setdefault('schematic', {})['page_layout_descr_file'] = wanted
            pro.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def sheet_filename(index, model, outdir='sheets'):
    sheet = model.sheets[index - 1]
    return '%s/%02d-%s.kicad_sch' % (outdir, index, slug(sheet.get('name') or 'unnamed'))


def hierarchy_name(name):
    # KiCad 9 and 10 escape a slash inside a sheet name differently in net
    # paths. Preserve the original page title; use a stable hierarchy alias.
    return name.replace('/','-')


def emit_sheet(model, index, project_dir, rule, stats, standalone=True, page=1):
    """Write sheets/<NN>-<slug>.kicad_sch; returns an evidence dict."""
    sheet = model.sheets[index - 1]
    name = sheet.get('name') or 'Sheet %d' % index
    sheet_uuid = uid('sheet', index)
    root_uuid = uid('root')
    path_key = ('/%s/%s' % (root_uuid, sheet_uuid)) if not standalone \
        else '/%s' % sheet_uuid
    outpath = Path(project_dir) / sheet_filename(index, model)
    outpath.parent.mkdir(parents=True, exist_ok=True)
    truth = pin_geometry(model.sch, sheet)

    parts = ['(kicad_sch', '\t(version %s)' % SCHEME,
             '\t(generator "wagniusMotion eagle schematic export")',
             '\t(generator_version "9.0")', '\t(uuid %s)' % q(sheet_uuid),
             '\t(paper "A3")', '\t(title_block', '\t\t(title %s)' % q(name),
             '\t\t(rev %s)' % q('RT1062-export'),
             '\t\t(comment 1 %s)' % q('Exported from the governed EAGLE/Fusion schematic'),
             '\t)']
    # lib_symbols: every device used on this sheet; the A3 frame is emitted
    # as free sheet graphics below (approved decision), not as an instance
    used, placed = {}, []
    frame_offset = (0.0, 0.0)
    for inst in sheet.findall('instances/instance'):
        part = model.parts[inst.get('part')]
        if part.get('deviceset') == 'A3':
            frame_offset = (float(inst.get('x', '0') or 0),
                            float(inst.get('y', '0') or 0))
            stats['frames_as_graphics'] = stats.get('frames_as_graphics', 0) + 1
            continue
        placed.append(inst)
        key = (part.get('library'), part.get('deviceset'))
        if key not in used:
            lib = model.lib_by_name[key[0]]
            ds = lib.find("devicesets/deviceset[@name='%s']" % key[1])
            used[key] = serialize_symbol(
                model, key[0], ds, stats,
                namespace=f'{slug(key[0])}:{ksym(key[1])}')[0]
    parts.append('\t(lib_symbols')
    for text in used.values():
        parts.append(text)
    parts.append('\t)')

    # ---- nets: wires, junctions, labels, pinrefs -------------------------
    wires, junctions, labels, pinrefs = [], [], [], []
    for net in sheet.findall('nets/net'):
        netname = net.get('name')
        for seg in net.findall('segment'):
            for w in seg.findall('wire'):
                assert not w.get('curve'), 'curved net wire on sheet %d' % index
                wires.append((netname, float(w.get('x1')), float(w.get('y1')),
                              float(w.get('x2')), float(w.get('y2'))))
            for j in seg.findall('junction'):
                junctions.append((netname, float(j.get('x')), float(j.get('y'))))
            for lb in seg.findall('label'):
                labels.append((netname, float(lb.get('x')), float(lb.get('y')),
                               lb.get('rot', 'R0'), lb.get('xref', 'no')))
            for pr in seg.findall('pinref'):
                pinrefs.append((netname, pr.get('part'), pr.get('gate'), pr.get('pin')))

    # merge collinear overlapping wires (KiCad 9.0.7 splits nets at an
    # overlap; see union_collinear_wires) — done before the pin split so no
    # landing re-emerges inside a re-merged segment
    wires, merged_count = union_collinear_wires(wires)
    stats['wires_union_merged'] = stats.get('wires_union_merged', 0) + merged_count

    inst_by = {}
    for inst in placed:
        inst_by.setdefault((inst.get('part'), inst.get('gate')), inst)

    landings = {}
    for netname, part, gate, pinname in pinrefs:
        lib, ds = model.deviceset_of(part)
        symbol, _g = model.gate_symbol(lib.get('name'), ds, gate)
        pelem = symbol.find("pin[@name='%s']" % pinname)
        assert pelem is not None, f'pinref pin {part}.{gate}.{pinname} missing'
        inst = inst_by[(part, gate)]
        t = eagle_terminal(inst, (float(pelem.get('x')), float(pelem.get('y'))))
        landing = (t[0], yk(t[1]))
        gt = truth[(part, gate, pinname)][0]
        assert abs(t[0] - gt[0]) < TOL and abs(t[1] - gt[1]) < TOL, (
            'transform disagrees with pin_geometry for %s.%s.%s: %r vs %r'
            % (part, gate, pinname, t, gt))
        landings[(netname, part, gate, pinname)] = landing
        stats['pinrefs'] = stats.get('pinrefs', 0) + 1

    # split wires at pin landings and junction points strictly inside them.
    # Splitting at pin landings makes the pin touch a wire endpoint; splitting
    # at junction points makes every junction sit only at wire endpoints.
    # Both matter for KiCad 9.0.7: its netlist engine disconnects a wire at
    # an explicit (junction ...) landing in its interior (verified with
    # minimal cases 2026-10-05: a junction on one clean wire separated both
    # endpoints in 9.0.7 while 10.0.6 joined them), so after this pass no
    # junction point is ever interior. T-touches (a wire endpoint strictly
    # inside another wire of the same net) are split too and get junctions.
    junction_keys = {(n, round(x, 6), round(y, 6)) for n, x, y in junctions}

    def interior_touch_points():
        """[(netname, (x, y))] where a wire END of a net lies strictly
        inside another wire of the same net ("T" without a junction yet)."""
        ends_by_net = {}
        for netname, x1, y1, x2, y2 in wires:
            ends_by_net.setdefault(netname, set()).update(
                [(round(x1, 6), round(y1, 6)), (round(x2, 6), round(y2, 6))])
        found = set()
        for netname, x1, y1, x2, y2 in wires:
            for px, py in ends_by_net.get(netname, ()):
                if (math.dist((px, py), (x1, y1)) <= TOL
                        or math.dist((px, py), (x2, y2)) <= TOL):
                    continue
                if (abs((px - x1) * (y2 - y1) - (py - y1) * (x2 - x1))
                        <= TOL * max(1.0, math.dist((x1, y1), (x2, y2)))) and (
                        min(x1, x2) - TOL <= px <= max(x1, x2) + TOL
                        and min(y1, y2) - TOL <= py <= max(y1, y2) + TOL):
                    found.add((netname, (px, py)))
        return found

    # iterate to the fixed point: cut points are pin landings, EAGLE
    # junction coordinates and T-touches, always against the current wires
    t_all = set()
    split_count = 0
    for _round in range(4):
        cut_points = {}
        for (n, _p, _g, _pin), (px, py) in landings.items():
            cut_points.setdefault(n, set()).add(
                (round(px, 6), round(py, 6)))
        for n, x, y in junctions:
            cut_points.setdefault(n, set()).add((round(x, 6), round(y, 6)))
        touches_t = interior_touch_points()
        t_all |= touches_t
        for (n, (px, py)) in touches_t:
            cut_points.setdefault(n, set()).add((px, py))
        split, did_split = [], False
        for netname, x1, y1, x2, y2 in wires:
            pts = []
            for px, py in cut_points.get(netname, ()):
                if (math.dist((px, py), (x1, y1)) <= TOL
                        or math.dist((px, py), (x2, y2)) <= TOL):
                    continue
                if (abs((px - x1) * (y2 - y1) - (py - y1) * (x2 - x1))
                        <= TOL * max(1.0, math.dist((x1, y1), (x2, y2)))) and (
                        min(x1, x2) - TOL <= px <= max(x1, x2) + TOL
                        and min(y1, y2) - TOL <= py <= max(y1, y2) + TOL):
                    pts.append((px, py))
            if not pts:
                split.append((netname, x1, y1, x2, y2))
                continue
            did_split = True
            split_count += 1
            pts = sorted(set([(x1, y1), (x2, y2)] + pts),
                         key=lambda p: (p[1], p[0]) if abs(y2 - y1) >= abs(x2 - x1)
                         else (p[0], p[1]))
            for a, b in zip(pts, pts[1:]):
                if math.dist(a, b) > TOL:
                    split.append((netname, a[0], a[1], b[0], b[1]))
        wires = split
        if not did_split:
            break
    else:
        raise AssertionError('wire split did not reach a fixed point')
    junctions = sorted(junction_keys | {(n, p[0], p[1]) for n, p in t_all})
    stats['wires_split'] = stats.get('wires_split', 0) + split_count
    stats['junctions'] = stats.get('junctions', 0) + len(junctions)

    # labels: xref + plain EAGLE labels; every net of this sheet gets at
    # least one label (synthetic at a deterministic wire/pin endpoint);
    # cross-sheet nets become global labels. EAGLE labels whose stored
    # anchor has no usable on-wire landing (detached display labels, e.g.
    # the 63 mm MCU_WATCHDOG_KICK xref on sheet 5) become plain texts;
    # the synthetic label still names their net.
    labels_by_net, detached_labels = {}, []
    for netname, x, y, rot, xref in labels:
        snapped, ok = snap_label((x, y), netname, wires)
        if ok:
            labels_by_net.setdefault(netname, []).append((snapped[0], snapped[1], rot, xref))
        else:
            detached_labels.append((netname, x, y, rot))
            stats['labels_detached'] = stats.get('labels_detached', 0) + 1
    global_nets = {n for n, s_ in model.net_sheets.items() if len(s_) > 1}
    # disconnected wire groups per net: EAGLE joins equal net names, KiCad
    # joins labels only, so every group without a label anchor gets one
    # (union on any wire touching another wire of the same net)
    group_parents = {}
    for netname in {w[0] for w in wires}:
        idxs = [i for i, w in enumerate(wires) if w[0] == netname]
        parent = {i: i for i in idxs}

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for j, i in enumerate(idxs):
            wi = wires[i]
            for k, jj in enumerate(idxs[:j]):
                wj = wires[jj]
                if (touches((wi[1], wi[2]), *wj[1:]) or touches((wi[3], wi[4]), *wj[1:])
                        or touches((wj[1], wj[2]), *wi[1:])
                        or touches((wj[3], wj[4]), *wi[1:])):
                    parent[find(i)] = find(jj)
        for i in idxs:
            group_parents[(netname, i)] = find(i)
    group_roots = {}
    for (netname, i), root in group_parents.items():
        group_roots.setdefault((netname, root), set()).add(i)

    def group_of_anchor(netname, point):
        for (nn, root), idxs in group_roots.items():
            if nn != netname:
                continue
            if any(touches(point, *wires[i][1:]) for i in idxs):
                return (netname, root)
        return None

    emitted_labels = []
    for netname in sorted({w[0] for w in wires} | {p[0] for p in pinrefs}):
        entries = labels_by_net.get(netname, [])
        if not entries:
            cands = sorted((w for w in wires if w[0] == netname),
                           key=lambda w: (w[1], w[2]))
            if cands:
                x, y = cands[0][1], cands[0][2]
            else:
                x, y = sorted((v for (n, p, g, pin), v in landings.items()
                               if n == netname), key=lambda p: (p[0], p[1]))[0]
            entries = [(x, y, 'R0', 'no')]
            stats['synthetic_labels'] = stats.get('synthetic_labels', 0) + 1
        cross = netname in global_nets
        seen_keys = set()
        for (x, y, rot, xref) in entries:
            # snapping already happened in the labels_by_net build; the
            # duplicate check only guards uuid collisions from two entries
            # collapsing onto one anchor
            key = (netname, round(x, 6), round(y, 6), rot, xref)
            if key in seen_keys:
                stats['labels_deduped'] = stats.get('labels_deduped', 0) + 1
                continue
            seen_keys.add(key)
            # kfr-patch: EAGLE label rots may carry the mirror prefix ('MR0').
            # Stripping only 'R' leaves 'M0' and float() raises.  Every other
            # site in this file strips 'MR' first; this one did not.
            theta = float(rot.replace('MR', '').replace('R', '') or '0') % 360
            kind = 'global_label' if cross else 'label'
            justify = 'left bottom' if theta in (0, 90) else 'right bottom'
            text = '%s(%s %s (at %s %s %s)%s' % (
                ind(1), kind, q(netname), mm(x), mm(yk(y)), mm(theta),
                ' (shape input)' if cross else '')
            text += ('\n%s\t(effects (font (size 1.27 1.27)) (justify %s))' % (
                ind(1), justify))
            text += '\n%s\t(uuid %s)\n%s)' % (
                ind(1), q(uid('label', index, netname, x, y, rot, xref)), ind(1))
            emitted_labels.append(text)
        anc_groups = {group_of_anchor(netname, (ex_, ey)) for (ex_, ey, _r, _x) in entries
                      if group_of_anchor(netname, (ex_, ey))}
        covered = set(anc_groups)
        for (nn, root), idxs in sorted(group_roots.items()):
            if nn != netname or (nn, root) in covered:
                continue
            ends = sorted({e for i in idxs
                           for e in ((wires[i][1], wires[i][2]),
                                     (wires[i][3], wires[i][4]))})
            pick = next((e for e in ends
                         if not any(n != netname and touches(e, *seg)
                                    for (n, *seg) in wires)), ends[0])
            emitted_labels.append(
                '%s(%s %s (at %s %s 0)%s\n'
                '%s\t(effects (font (size 1.27 1.27)) (justify left bottom))\n'
                '%s\t(uuid %s)\n%s)' % (
                    ind(1), 'global_label' if cross else 'label', q(netname),
                    mm(pick[0]), mm(yk(pick[1])),
                    ' (shape input)' if cross else '', ind(1), ind(1),
                    q(uid('grouplabel', index, netname, pick[0], pick[1])), ind(1)))
            covered.add((nn, root))
            stats['group_labels'] = stats.get('group_labels', 0) + 1
        stats['labels'] = stats.get('labels', 0) + len(covered)

    # symbol instances
    instance_count = 0
    for inst in placed:
        part = model.parts[inst.get('part')]
        libname, dsname = part.get('library'), part.get('deviceset')
        lib, ds = model.deviceset_of(part.get('name'))
        unit = model.unit_of(libname, dsname, inst.get('gate'))
        angle, mirror = rule[inst.get('rot', 'R0')]
        ax, ay = mm(float(inst.get('x'))), mm(yk(float(inst.get('y'))))
        symbol, gate = model.gate_symbol(libname, ds, inst.get('gate'))

        smashed = inst.get('smashed') == 'yes'
        attrs = {a.get('name'): a for a in inst.findall('attribute')
                 if a.get('name') in ('NAME', 'VALUE')}
        name_slot = {}
        for c in symbol.findall('text'):
            if (c.text or '') in ('>NAME', '>VALUE'):
                t = eagle_terminal(inst, (float(c.get('x')), float(c.get('y'))))
                name_slot[c.text] = (t[0], yk(t[1]))
        if smashed:
            if 'NAME' in attrs:
                a = attrs['NAME']
                ref_pos = (float(a.get('x')), yk(float(a.get('y'))))
            else:
                ref_pos = None
            if 'VALUE' in attrs:
                a = attrs['VALUE']
                val_pos = (float(a.get('x')), yk(float(a.get('y'))))
            else:
                val_pos = None
        else:
            ref_pos = val_pos = None

        fallback = (float(inst.get('x')) + 2.54, yk(float(inst.get('y'))))
        if ref_pos is None:
            ref_pos = name_slot.get('>NAME', (fallback[0], fallback[1] - 2.54))
            stats['prop_slot_used'] = stats.get('prop_slot_used', 0) + ('>NAME' in name_slot)
        if val_pos is None:
            val_pos = name_slot.get('>VALUE', (fallback[0], fallback[1] + 2.54))
            stats['prop_slot_used'] = stats.get('prop_slot_used', 0) + ('>VALUE' in name_slot)
        ref_val = part.get('name')
        if 'NAME' in attrs and attrs['NAME'].find('value') is not None:
            ref_val = attrs['NAME'].find('value').text or ref_val
        val_val = part.get('value') or dsname
        if 'VALUE' in attrs and attrs['VALUE'].find('value') is not None:
            val_val = attrs['VALUE'].find('value').text or val_val

        physical=model.component_map is None or part.get('name') in model.component_map
        if not physical:ref_val=model.virtual_refs[part.get('name')]
        def prop_text(pname, pos, value_text):
            return ('%s\t(property %s %s (at %s %s 0)\n'
                    '%s\t\t(effects (font (size 1.27 1.27)) (justify left bottom)%s))'
                    % (ind(1), q(pname), q(value_text), mm(pos[0]), mm(pos[1]), ind(1),
                       ' (hide yes)' if not physical and pname=='Reference' else ''))

        footprint=model.component_map.get(part.get('name'),{}).get('footprint') if model.component_map is not None else None
        footprint_property=[]
        if footprint:
            footprint_property=['%s\t(property "Footprint" %s (at %s %s 0) (effects (font (size 1.27 1.27)) (hide yes)))' % (ind(1),q(footprint),ax,ay)]
        instance_lines = ['%s(symbol (lib_id %s) (at %s %s %s)%s (unit %d)' % (
            ind(1), q(f'{slug(libname)}:{ksym(dsname)}'), ax, ay, mm(angle),
            ' (mirror x)' if mirror else '', unit),
            '%s\t(exclude_from_sim no) (in_bom %s) (on_board %s) (dnp no)' % (ind(1),'yes' if physical else 'no','yes' if physical else 'no'),
            '%s\t(uuid %s)' % (ind(1), q(uid('inst', index, part.get('name'),
                                          inst.get('gate')))),
            prop_text('Reference', ref_pos, ref_val),
            prop_text('Value', val_pos, val_val),
            *footprint_property,
            '%s\t(instances' % ind(1),
            '%s\t\t(project %s' % (ind(1), q(PROJECT_NAME)),
            '%s\t\t\t(path %s (reference %s) (unit %d))))' % (
                ind(1), q(path_key), q(ref_val), unit),
            '%s)' % ind(1)]
        parts += instance_lines
        instance_count += 1
    stats['instances'] = stats.get('instances', 0) + instance_count

    wire_texts = ['\t(wire (pts (xy %s %s) (xy %s %s))\n'
                  '\t\t(stroke (width 0) (type default))\n'
                  '\t\t(uuid %s)\n\t)' % (
                      mm(x1), mm(yk(y1)), mm(x2), mm(yk(y2)),
                      q(uid('wire', index, netname, x1, y1, x2, y2)))
                  for (netname, x1, y1, x2, y2) in wires]
    junction_texts = ['\t(junction (at %s %s) (diameter 0) (color 0 0 0 0)\n'
                      '\t\t(uuid %s)\n\t)' % (mm(x), mm(yk(y)),
                                              q(uid('junction', index, netname, x, y)))
                      for (netname, x, y) in junctions]
    text_lines = []
    for t in sheet.findall('plain/text'):
        x, y = float(t.get('x', '0')), float(t.get('y', '0'))
        theta = float(t.get('rot', 'R0').replace('R', '') or '0') % 360
        size = mm(t.get('size', '1.27'))
        just = eagle_text_justify(t.get('align'))
        content = (t.text or '')
        effect = '(effects (font (size %s %s))' % (size, size)
        if just:
            effect += ' (justify %s)' % just
        effect += ')'
        text_lines.append('\t(text %s\n\t\t(at %s %s %s)\n'
                          '\t\t%s\n\t\t(uuid %s)\n\t)' % (
                              q(content), mm(x), mm(yk(y)), mm(theta),
                              effect,
                              q(uid('text', index, x, y, content))))
        stats['sheet_texts'] = stats.get('sheet_texts', 0) + 1
    if sheet.findall('busses/bus'):
        stats['buses_skipped'] = stats.get('buses_skipped', 0) + len(
            sheet.findall('busses/bus'))

    # detached EAGLE net labels become plain annotation texts (they are
    # drawn far from their net's wires; netlist naming stays with the
    # synthetic label for that net)
    for netname, x, y, rot in detached_labels:
        theta = float(rot.replace('R', '') or '0') % 360
        text_lines.append('\t(text %s\n\t\t(at %s %s %s)\n'
                          '\t\t(effects (font (size 1.27 1.27)))\n\t\t(uuid %s)\n\t)' % (
                              q(netname), mm(x), mm(yk(y)), mm(theta),
                              q(uid('label-text', index, netname, x, y, rot))))
    parts += sheet_frame_graphics(model, stats, index, frame_offset) + \
        wire_texts + junction_texts + emitted_labels + text_lines
    # Only a standalone root owns the empty-path page record. Linked pages
    # receive their page numbers from the sheet object in their parent file.
    if standalone:
        parts += ['\t(sheet_instances', '\t\t(path "/" (page %s))' % q(str(page)), '\t)']
    parts.append(')')
    outpath.write_text('\n'.join(parts) + '\n', encoding='utf-8')
    return {'sheet': index, 'name': name, 'file': str(outpath).replace('\\', '/'),
            'wires': len(wires), 'junctions': len(junctions),
            'labels': len(emitted_labels), 'pinrefs': len(pinrefs),
            'instances': instance_count}


def write_root(model, project_dir, stats):
    root_uuid = uid('root')
    lines = ['(kicad_sch', '\t(version %s)' % SCHEME,
             '\t(generator "wagniusMotion eagle schematic export")',
             '\t(generator_version "9.0")', '\t(uuid %s)' % q(root_uuid),
             '\t(paper "A4")', '\t(title_block', '\t\t(title %s)' % q(PROJECT_NAME),
             '\t\t(comment 1 %s)' % q('Root: %d subsheets exported from EAGLE' % len(model.sheets)), '\t)',
             '\t(lib_symbols)']
    x, y = 2.0, 2.0
    for idx in range(1, len(model.sheets) + 1):
        sheet = model.sheets[idx - 1]
        name = sheet.get('name') or 'Sheet %d' % idx
        lines.append('\t(sheet (at %s %s) (size 30 20)' % (mm(x), mm(y)))
        lines.append('\t\t(stroke (width 0.1524) (type solid))')
        lines.append('\t\t(fill (color 0 0 0 0.0000))')
        lines.append('\t\t(uuid %s)' % q(uid('sheet', idx)))
        lines.append('\t\t(property "Sheetname" %s' % q(hierarchy_name(name)))
        lines.append('\t\t\t(at %s %s 0))' % (mm(x + 12.7), mm(y + 2.0)))
        lines.append('\t\t(property "Sheetfile" %s' % q(sheet_filename(idx, model)))
        lines.append('\t\t\t(at %s %s 0))' % (mm(x + 12.7), mm(y + 14.0)))
        lines.append('\t\t(instances')
        lines.append('\t\t\t(project %s' % q(PROJECT_NAME))
        # Sheet page instances store the PARENT path, unlike symbols, which
        # store their containing sheet's full path. Including this sheet's own
        # UUID leaves its real page number missing and triggers GUI repair.
        lines.append('\t\t\t\t(path "/%s" (page %s)))' % (
            root_uuid, q(str(idx + 1))))
        lines.append('\t\t)')
        lines.append('\t)')
        x += 36.0
        if idx % 8 == 0:
            x = 2.0
            y += 24.0
    lines.append('\t(sheet_instances')
    lines.append('\t\t(path "/" (page "1"))')
    lines.append('\t)')
    lines.append(')')
    outpath = Path(project_dir) / (PROJECT_NAME + '.kicad_sch')
    outpath.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return outpath


# --------------------------------------------------------------- parity ----


def eagle_pinref_multiset(model, index):
    sheet = model.sheets[index - 1]
    out = []
    for net in sheet.findall('nets/net'):
        netname = net.get('name')
        for seg in net.findall('segment'):
            for pr in seg.findall('pinref'):
                pm = model.pad_map(pr.get('part'))
                pad = pm.get((pr.get('gate'), pr.get('pin')), pr.get('pin'))
                out.append((netname, pr.get('part'), pad))
    return out


def parse_sexpr(text):
    """Minimal KiCad sexpr reader: nested token lists; quoted strings stay."""
    assert text.count('"') % 2 == 0, 'unbalanced quotes: %d' % (text.count('"') // 2)
    tokens = re.findall(r'"(?:[^"\\]|\\.)*"|[()\[\]]|[^()\[\]\s]+', text)
    stack = [[]]
    for tok in tokens:
        if tok == '(':
            stack.append([])
        elif tok == ')':
            top = stack.pop()
            assert stack, 'unbalanced parens in sexpr'
            stack[-1].append(top)
        else:
            stack[-1].append(tok)
    assert len(stack) == 1, 'unclosed paren (remaining %d)' % (len(stack) - 1)
    assert len(stack[0]) == 1, 'expected one top-level sexpr, got %d' % len(stack[0])
    return stack[0][0]


def kicad_netlist_nodes(netlist_path):
    """[(net, ref, pin)] from a kicad-cli netlist sexpr.

    Net blocks look like:
        (net (code "1") (name "X") (class "Default")
            (node (ref "U1") (pin "D9") (pinfunction ..) (pintype ..)))
    """
    def walk(sexpr, out):
        for item in sexpr:
            if not isinstance(item, list) or not item:
                continue
            if item[0] == 'net':
                name = None
                for child in item[1:]:
                    if not isinstance(child, list):
                        continue
                    if child[0] == 'name':
                        name = child[1].strip('"')
                assert name is not None, 'net block without name: %r' % (item[:3],)
                for child in item[1:]:
                    if not isinstance(child, list) or child[0] != 'node':
                        continue
                    ref = pin = None
                    for sub in child[1:]:
                        if isinstance(sub, list) and len(sub) == 2:
                            if sub[0] == 'ref':
                                ref = sub[1].strip('"')
                            elif sub[0] == 'pin':
                                pin = sub[1].strip('"')
                    out.append((name, ref, pin))
            else:
                walk(item, out)
    tree = parse_sexpr(Path(netlist_path).read_text(encoding='utf-8'))
    out = []
    walk(tree, out)
    return out


def kicad_node_norm(kicad_nodes, eagle_names):
    """Normalize KiCad netlist nodes for the EAGLE comparison.

    Three KiCad-side conventions (established against real netlists of the
    exported sheets, stage 3):
    - pin numbers keep multi-token names but with '_' for ' ' ('6 EP' ->
      '6_EP'); apply the same transform to the EAGLE side.
    - local-label nets carry the hierarchical-sheet-path prefix
      ('/VIO_SELECTED2'); EAGLE net names are global, so strip a leading '/'.
    - pins with no EAGLE net (device NC pins) get a synthesized
      'unconnected-(...)' net; they are extra by construction and reported
      separately instead of failing parity.
    """
    out, synth = [], []
    for name, ref, pin in kicad_nodes:
        node = (name.lstrip('/'), ref, pin.replace(' ', '_'))
        if name.startswith('unconnected-'):
            synth.append(node)
        else:
            out.append(node)
    return out, synth


def parity(model, sheet_dir, indices, kicad=KICAD10, verbose=True):
    errors, report = [], {}
    for index in indices:
        schfile = Path(sheet_dir) / Path(sheet_filename(index, model)).name
        # sheet files live in sheets/ under the project dir
        candidate = Path(sheet_dir) / sheet_filename(index, model)
        schfile = candidate if candidate.is_file() else schfile
        assert schfile.is_file(), 'missing converted sheet: %s' % candidate
        npath = schfile.with_suffix('.netlist.net')
        out = subprocess.run(
            [kicad, 'sch', 'export', 'netlist', '--format', 'kicadsexpr',
             '-o', str(npath.resolve()), str(schfile.resolve())],
            capture_output=True, text=True, cwd=str(sheet_dir))
        assert out.returncode == 0, 'netlist export failed on sheet %d (%s): %s' % (
            index, schfile, out.stderr)
        kicad_raw = kicad_netlist_nodes(npath)
        eagle = eagle_pinref_multiset(model, index)
        kicad_nodes, synth = kicad_node_norm(kicad_raw, eagle)
        eagle_nodes = [(n, r, p.replace(' ', '_')) for (n, r, p) in eagle]
        kicad_ms = sorted(kicad_nodes)
        eagle_ms = sorted(eagle_nodes)
        missing = [n for n in eagle_ms if kicad_ms.count(n) < eagle_ms.count(n)]
        extra = [n for n in kicad_ms if eagle_ms.count(n) < kicad_ms.count(n)]
        report['sheet-%d' % index] = {
            'eagle_pinrefs': len(eagle_ms), 'kicad_nodes': len(kicad_ms),
            'synthesized_unconnected': len(synth),
            'missing': sorted(set(missing))[:20], 'extra': sorted(set(extra))[:20],
            'missing_count': len(missing), 'extra_count': len(extra),
            'ok': not missing and not extra}
        if missing or extra:
            for netname, part, pad in missing[:12]:
                errors.append('sheet %d missing from KiCad netlist: %s / %s.%s'
                              % (index, netname, part, pad))
            for netname, part, pad in extra[:12]:
                errors.append('sheet %d extra in KiCad netlist: %s / %s.%s'
                              % (index, netname, part, pad))
    if verbose:
        for k, v in report.items():
            print('%s: eagle=%d kicad=%d missing=%d extra=%d ok=%s (synth %d)' % (
                k, v['eagle_pinrefs'], v['kicad_nodes'], v['missing_count'],
                v['extra_count'], v['ok'], v['synthesized_unconnected']))
    return errors, report


# ---------------------------------------------------------------- main ----


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', type=Path,
                    default=REPO / 'hardware/Fusion/to fusion wagniusMotion_RT1062.sch')
    ap.add_argument('--component-map',type=Path,help='Linked PCB reference-to-footprint map; expands grouped physical pins and excludes schematic-only symbols from the board')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('calibrate')
    p_lib = sub.add_parser('library')
    p_lib.add_argument('--outdir', type=Path, required=True)
    p_sheet = sub.add_parser('sheet')
    p_sheet.add_argument('--sheet', type=int, required=True)
    p_sheet.add_argument('--project-dir', type=Path, required=True)
    p_sheet.add_argument('--outdir', type=Path,
                         help='optional; defaults to the project dir')
    p_proj = sub.add_parser('project')
    p_proj.add_argument('--outdir', type=Path, required=True)
    p_par = sub.add_parser('parity')
    p_par.add_argument('--sheet-dir', type=Path, required=True)
    p_par.add_argument('--sheets', type=str, default='')
    args = ap.parse_args()

    model = Model(args.input,json.loads(args.component_map.read_text()) if args.component_map else None)
    stats = {}
    if args.cmd == 'calibrate':
        rule, report = calibrate_transform(model)
        print(json.dumps(report, indent=2))
    elif args.cmd == 'library':
        files = write_library(model, args.outdir, stats)
        print('wrote %d libraries: %s' % (len(files), files))
    elif args.cmd == 'sheet':
        rule, report = calibrate_transform(model, verbose=False)
        outdir = args.outdir or args.project_dir
        evidence = emit_sheet(model, args.sheet, outdir, rule, stats, standalone=True)
        (outdir / ('sheet-%d.evidence.json' % args.sheet)).write_text(
            json.dumps({'stats': stats, 'calibration': report, **evidence},
                       indent=2) + '\n')
        print(json.dumps(evidence, indent=2))
        print('stats:', json.dumps(stats))
    elif args.cmd == 'project':
        rule, report = calibrate_transform(model, verbose=False)
        project_dir = Path(args.outdir)
        project_dir.mkdir(parents=True, exist_ok=True)
        files = write_library(model, project_dir, stats)
        evidence = {'calibration': report['calibrated_rots'], 'libraries': files,
                    'sheets': []}
        for idx in range(1, len(model.sheets) + 1):
            evidence['sheets'].append(emit_sheet(model, idx, project_dir, rule,
                                                 stats, standalone=False, page=idx))
        write_root(model, project_dir, stats)
        from validate_kicad_hierarchy import validate
        validate(project_dir / (PROJECT_NAME + '.kicad_sch'))
        write_drawing_sheet_wrapper(project_dir)
        (project_dir / 'kicad-project.source.json').write_text(
            json.dumps({'stats': stats, **evidence}, indent=2) + '\n')
        print('project written to', project_dir)
    elif args.cmd == 'parity':
        sheets = ([int(s) for s in args.sheets.split(',')] if args.sheets
                  else list(range(1, len(model.sheets) + 1)))
        errors, report = parity(model, args.sheet_dir, sheets)
        (args.sheet_dir / 'parity-report.json').write_text(
            json.dumps(report, indent=2) + '\n', encoding='utf-8')
        if errors:
            print('\n'.join(errors))
            sys.exit(1)
        print('parity OK')


if __name__ == '__main__':
    main()

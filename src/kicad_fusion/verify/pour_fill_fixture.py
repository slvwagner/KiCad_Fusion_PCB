"""Build the pour-fill test: a generated board, its KiCad fill, its Fusion file, the package.

``verify.pour_fill`` compares two fills.  This module makes the things it
compares when the question is asked of a board built for it: *do KiCad and
Fusion fill a pour the same way, given the same parameters?*

**The board is generated, not drawn.**  A declarative description (``boards/``)
names the parameters, three pours and a list of features by kind -- pads with
thermal relief, pads connected solid, another net's pads, track and via, a neck
above and one below the minimum width, an enclosed island, a keep-out, a second
pour of lower priority, a cut-out, a drawn pour edge.  Each feature is labelled
in silkscreen with its id, and each writes its own probes into a features file:
where to look and what the design intends there.  The same description always
gives the same bytes.

**The KiCad fill is the engine's.**  ``kicad-cli pcb drc --refill-zones
--save-board`` fills a copy; the summary states per feature what is there and
whether that is what the description intends, and the area and island count per
layer and net.

**The Fusion file goes through the repository's exporter**, with every pour
setting mapped as ``emit/fusion_board.py`` maps it today.  Three settings are
not written at all -- thermal gap, edge clearance and net class clearance stay
the design rules of the template document -- so the mapping table states them
with both values and whether they are equal.  A new board has no native
document of its own: ``fusion_board.new_board_template`` derives one from a
template archive that exists as data.  The archive is repacked
(``emit/fusion.repack``) with only the board replaced, so it still carries the
template's schematic and 3D document; the board XML is also written alone as a
``.brd``.  Whether Fusion opens either is **not verified** here.

**The dry run proves the comparison, not Fusion.**  ``simulated_return`` writes
KiCad's own fill into a copy of the exported board in the form Fusion stores a
fill.  Compared with the KiCad board it must agree to the last point; with one
pad's relief closed and one layer shrunk it must disagree in exactly those
places; and the untouched export, which stores no fill, must be ``not_verified``.
These files are synthetic and are named so.

    python -m kicad_fusion.verify.pour_fill_fixture package <description.json> <template.f3z> <new folder>
    python -m kicad_fusion.verify.pour_fill_fixture import-compare <fusion file> <new folder>

``package`` exits 6 when everything it can check has passed: whether Fusion
opens the file, and how it fills, stays not verified until a filled file comes
back.  It exits 5 when KiCad's fill is not what the description intends or the
dry run did not reach its three verdicts, and 2 on a tooling failure.

``import-compare`` asks the same question of a real design with no export at
all: the Fusion board is imported (the importer rebuilds its pours), the source
design rules are applied, KiCad fills, and that fill is compared with the fill
the Fusion file stores.
"""

import argparse
import copy
import hashlib
import json
import shutil
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from shapely.geometry import Polygon, box

from . import pour_fill

NAMESPACE = uuid.UUID('6f1d4c0e-5b7a-4d52-9c33-0a4e2f8b7d10')
ISLAND_MODES = {'always': 0, 'never': 1}
LABEL_MM = 1.5


class FixtureError(ValueError):
    """Bad description, or a step whose result is not what it must be."""


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _n(value):
    text = ('%.6f' % float(value)).rstrip('0').rstrip('.')
    return '0' if text in ('', '-0') else text


# --- the board ---------------------------------------------------------------------

class _Board:
    """Collects board items and feature probes while the description is walked."""

    def __init__(self, description):
        self.d = description
        self.p = description['parameters']
        self.ox, self.oy = description['origin_mm']
        self.items, self.features, self.count = [], [], 0
        self.nets = description['nets']

    def uid(self):
        self.count += 1
        return str(uuid.uuid5(NAMESPACE, '%s:%d' % (self.d['name'], self.count)))

    def at(self, point):
        return (round(self.ox + point[0], 6), round(self.oy + point[1], 6))

    def xy(self, point):
        x, y = self.at(point)
        return '%s %s' % (_n(x), _n(y))

    # items ---------------------------------------------------------------------
    def line(self, a, b, layer='Edge.Cuts', width=0.1):
        self.items.append('(gr_line (start %s) (end %s) (stroke (width %s) (type solid)) (layer "%s") (uuid "%s"))'
                          % (self.xy(a), self.xy(b), _n(width), layer, self.uid()))

    def label(self, text, at):
        self.items.append('(gr_text "%s" (at %s 0) (layer "F.SilkS") (uuid "%s") (effects (font (size %s %s) '
                          '(thickness 0.2))))' % (text, self.xy(at), self.uid(), _n(LABEL_MM), _n(LABEL_MM)))

    def track(self, a, b, layer, net):
        self.items.append('(segment (start %s) (end %s) (width %s) (layer "%s") (net "%s") (uuid "%s"))'
                          % (self.xy(a), self.xy(b), _n(self.p['track_width_mm']), layer, net, self.uid()))

    def via(self, at, net):
        via = self.p['via_mm']
        self.items.append('(via (at %s) (size %s) (drill %s) (layers "F.Cu" "B.Cu") (net "%s") (uuid "%s"))'
                          % (self.xy(at), _n(via['diameter']), _n(via['drill']), net, self.uid()))

    def footprint(self, reference, at, pads):
        """``pads``: (number, kind, (dx, dy), net, solid)."""
        rows = []
        for number, kind, (dx, dy), net, solid in pads:
            connect = ' (zone_connect 2)' if solid else ''
            if kind == 'smd':
                w, h = self.p['smd_pad_mm']
                rows.append('(pad "%s" smd rect (at %s %s) (size %s %s) (layers "F.Cu" "F.Mask" "F.Paste") '
                            '(net "%s")%s (uuid "%s"))' % (number, _n(dx), _n(dy), _n(w), _n(h), net, connect, self.uid()))
            else:
                pad = self.p['through_pad_mm']
                # 90 is a plus-shaped relief; a round pad would otherwise get KiCad's
                # default of 45, an X, and no native setting states an angle.
                rows.append('(pad "%s" thru_hole circle (at %s %s) (size %s %s) (drill %s) (layers "*.Cu" "*.Mask") '
                            '(net "%s")%s (thermal_bridge_angle 90) (uuid "%s"))'
                            % (number, _n(dx), _n(dy), _n(pad['diameter']), _n(pad['diameter']), _n(pad['drill']),
                               net, connect, self.uid()))
        # Datasheet and Description are written although empty: the engine adds
        # them on save with random identifiers, and the filled board would then
        # differ from run to run.
        hidden = ('(property "%s" "" (at 0 0 0) (layer "F.Fab") (hide yes) (uuid "%s") '
                  '(effects (font (size 1 1) (thickness 0.15))))')
        self.items.append(
            '(footprint "pour_fill:%s" (layer "F.Cu") (uuid "%s") (at %s) '
            '(property "Reference" "%s" (at 0 0 0) (layer "F.SilkS") (hide yes) (uuid "%s") '
            '(effects (font (size 1 1) (thickness 0.15)))) %s %s %s (attr smd) %s)'
            % (reference, self.uid(), self.xy(at), reference, self.uid(), hidden % ('Value', self.uid()),
               hidden % ('Datasheet', self.uid()), hidden % ('Description', self.uid()), ' '.join(rows)))

    def zone(self, pour):
        p = self.p
        points = ' '.join('(xy %s)' % self.xy(point) for point in pour['outline'])
        self.items.append(
            '(zone (net "%s") (layer "%s") (uuid "%s") (name "%s") (hatch edge 0.5) (priority %d) '
            '(connect_pads (clearance %s)) (min_thickness %s) (filled_areas_thickness no) '
            '(fill (thermal_gap %s) (thermal_bridge_width %s) (island_removal_mode %d)) '
            '(polygon (pts %s)))'
            % (pour['net'], pour['layer'], self.uid(), pour['id'], pour['priority'], _n(p['clearance_mm']),
               _n(p['min_width_mm']), _n(p['thermal_gap_mm']), _n(p['thermal_spoke_width_mm']),
               ISLAND_MODES[p['island_removal']], points))

    def keepout(self, corners, layer):
        points = ' '.join('(xy %s)' % self.xy(point) for point in corners)
        self.items.append(
            '(zone (layer "%s") (uuid "%s") (hatch edge 0.5) (connect_pads (clearance 0)) (min_thickness 0.25) '
            '(keepout (tracks not_allowed) (vias not_allowed) (pads not_allowed) (copperpour not_allowed) '
            '(footprints allowed)) (polygon (pts %s)))' % (layer, self.uid(), points))

    # probes --------------------------------------------------------------------
    def rect(self, centre, size):
        x, y = self.at(centre)
        return {'rect': [x, y, size[0], size[1]]}

    def region(self, x0, y0, x1, y1):
        (a, b), (c, d) = self.at((x0, y0)), self.at((x1, y1))
        return {'box': [a, b, c, d]}

    def feature(self, spec, measures):
        self.features.append({'id': spec['id'], 'kind': spec['kind'], 'title': spec['title'], 'measures': measures})
        self.label(spec['id'], spec['label_at'])


def _pads(board, spec):
    p, net = board.p, board.nets['pour']
    solid = spec['connect'] == 'solid'
    x, y = spec['at']
    places = [('1', 'smd', (-1.5, 0)), ('2', 'smd', (1.5, 0)), ('3', 'thru_hole', (0, 3.5))]
    board.footprint(spec['id'] + '1', (x, y), [(n, k, at, net, solid) for n, k, at in places])
    if solid:
        intended = {'connected': True, 'spokes': 0, 'covered': 1.0, 'gap_mm': 0.0}
    else:
        intended = {'connected': True, 'spokes': 4, 'spoke_width_mm': p['thermal_spoke_width_mm'],
                    'gap_mm': p['thermal_gap_mm']}
    smd = board.rect((x - 1.5, y), p['smd_pad_mm'])
    hole = board.at((x, y + 3.5))
    circle = {'circle': [hole[0], hole[1], p['through_pad_mm']['diameter']]}
    relief = lambda name, layer, pad: {'name': name, 'kind': 'relief', 'layer': layer, 'net': net, 'pad': pad,
                                       'gap_mm': p['thermal_gap_mm'], 'intended': intended}
    board.feature(spec, [relief('surface pad 1, top', 'F.Cu', smd),
                         relief('through pad 3, top', 'F.Cu', circle),
                         relief('through pad 3, bottom', 'B.Cu', circle)])


def _foreign_pads(board, spec):
    p, net, other = board.p, board.nets['pour'], board.nets['other']
    x, y = spec['at']
    second = (x + spec['pitch'], y)
    board.footprint(spec['id'] + '1', (x, y), [('1', 'smd', (0, 0), other, False),
                                               ('2', 'smd', (spec['pitch'], 0), other, False)])
    route = [second] + [tuple(point) for point in spec['track']]
    for a, b in zip(route, route[1:]):
        board.track(a, b, 'F.Cu', other)
    (ax, ay), (bx, by) = board.at(route[0]), board.at(route[1])
    want = {'distance_mm': p['clearance_mm']}
    board.feature(spec, [
        {'name': 'pour to pad 1', 'kind': 'clearance', 'layer': 'F.Cu', 'net': net,
         'shape': board.rect((x, y), p['smd_pad_mm']), 'intended': want},
        {'name': 'pour to the track', 'kind': 'clearance', 'layer': 'F.Cu', 'net': net,
         'shape': {'segment': [ax, ay, bx, by, p['track_width_mm']]}, 'intended': want}])


def _via(board, spec):
    p, net, other = board.p, board.nets['pour'], board.nets['other']
    board.via(spec['at'], other)
    board.track(spec['at'], spec['bottom_track_to'], 'B.Cu', other)
    x, y = board.at(spec['at'])
    tx, ty = board.at(spec['bottom_track_to'])
    circle = {'circle': [x, y, p['via_mm']['diameter']]}
    want = {'distance_mm': p['clearance_mm']}
    board.feature(spec, [
        {'name': 'pour to the via, top', 'kind': 'clearance', 'layer': 'F.Cu', 'net': net, 'shape': circle,
         'intended': want},
        {'name': 'pour to the via, bottom', 'kind': 'clearance', 'layer': 'B.Cu', 'net': net, 'shape': circle,
         'intended': want},
        {'name': 'pour to the bottom track', 'kind': 'clearance', 'layer': 'B.Cu', 'net': net,
         'shape': {'segment': [x, y, tx, ty, p['track_width_mm']]}, 'intended': want}])


def _neck(board, spec):
    """Two parallel tracks of another net; the pour between them is the neck."""
    p, net, other = board.p, board.nets['pour'], board.nets['other']
    x, y = spec['at']
    gap = 2 * p['clearance_mm'] + spec['neck_mm']                 # track edge to track edge
    second = y + p['track_width_mm'] + gap
    board.track((x, y), (x + spec['length'], y), 'F.Cu', other)
    board.track((x, second), (x + spec['length'], second), 'F.Cu', other)
    middle = x + spec['length'] / 2
    survives = spec['neck_mm'] >= p['min_width_mm']
    board.feature(spec, [
        {'name': 'copper across the neck', 'kind': 'section', 'layer': 'F.Cu', 'net': net,
         'from': list(board.at((middle, y))), 'to': list(board.at((middle, second))),
         'intended': {'copper_mm': spec['neck_mm'] if survives else 0.0, 'pieces': 1 if survives else 0}},
        {'name': 'neck joined to the open pour', 'kind': 'connected', 'layer': 'F.Cu', 'net': net,
         'points': [list(board.at((middle, (y + second) / 2))), list(board.at(spec['open_copper_at']))],
         'intended': {'connected': survives}}])


def _island(board, spec):
    """A closed ring of another net's track; the pour inside touches nothing of its net."""
    p, net, other = board.p, board.nets['pour'], board.nets['other']
    x0, y0, x1, y1 = spec['box']
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    for a, b in zip(corners, corners[1:] + corners[:1]):
        board.track(a, b, 'F.Cu', other)
    inset = p['track_width_mm'] / 2 + p['clearance_mm'] + 0.5
    kept = p['island_removal'] == 'never'
    board.feature(spec, [
        {'name': 'pour inside the ring', 'kind': 'present', 'layer': 'F.Cu', 'net': net,
         'region': board.region(x0 + inset, y0 + inset, x1 - inset, y1 - inset),
         'intended': {'copper': kept}}])


def _keepout(board, spec):
    net = board.nets['pour']
    x0, y0, x1, y1 = spec['box']
    board.keepout([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], spec['layer'])
    area = board.region(x0, y0, x1, y1)
    board.feature(spec, [
        {'name': 'pour inside the keep-out', 'kind': 'present', 'layer': spec['layer'], 'net': net,
         'region': area, 'intended': {'copper': False}},
        {'name': 'pour to the keep-out edge', 'kind': 'clearance', 'layer': spec['layer'], 'net': net,
         'shape': area, 'inset_mm': 1.0}])


def _second_pour(board, spec):
    p = board.p
    pours = {pour['id']: pour for pour in board.d['pours']}
    first, second = (pours[name] for name in spec['pours'])
    board.footprint(spec['id'] + '1', spec['pad_at'], [('1', 'smd', (0, 0), second['net'], False)])
    width, height = board.d['size_mm']
    inner = box(0, 0, width, height).buffer(-(p['edge_clearance_mm'] + 0.5))
    one, two = Polygon(first['outline']), Polygon(second['outline'])
    overlap = one.intersection(two).intersection(inner).buffer(-0.5)
    own = two.difference(one).intersection(inner).buffer(-(p['clearance_mm'] + 0.5))
    if overlap.is_empty or own.is_empty:
        raise FixtureError('feature %s: the two pours do not overlap inside the board' % spec['id'])
    area = lambda shape: board.region(*shape.bounds)
    layer = second['layer']
    board.feature(spec, [
        {'name': 'higher-priority pour in the overlap', 'kind': 'present', 'layer': layer, 'net': first['net'],
         'region': area(overlap), 'intended': {'copper': True, 'covered': 1.0}},
        {'name': 'lower-priority pour in the overlap', 'kind': 'present', 'layer': layer, 'net': second['net'],
         'region': area(overlap), 'intended': {'copper': False}},
        {'name': 'lower-priority pour beside the overlap', 'kind': 'present', 'layer': layer, 'net': second['net'],
         'region': area(own), 'intended': {'copper': True}},
        {'name': 'gap between the two pours', 'kind': 'net_gap', 'layer': layer,
         'nets': [first['net'], second['net']], 'intended': {'distance_mm': p['clearance_mm']}}])


def _cutout(board, spec):
    p, net = board.p, board.nets['pour']
    cx, cy = board.at(spec['center'])
    radius = spec['diameter'] / 2
    board.items.append('(gr_circle (center %s %s) (end %s %s) (stroke (width %s) (type solid)) (fill no) '
                       '(layer "Edge.Cuts") (uuid "%s"))'
                       % (_n(cx), _n(cy), _n(cx + radius), _n(cy), _n(spec.get('line_width_mm', 0)), board.uid()))
    (ax, ay), (bx, by) = board.at(spec['edge'][0]), board.at(spec['edge'][1])
    want = {'distance_mm': p['edge_clearance_mm']}
    board.feature(spec, [
        {'name': 'pour to the cut-out', 'kind': 'clearance', 'layer': 'F.Cu', 'net': net,
         'shape': {'circle': [cx, cy, spec['diameter']]}, 'intended': want},
        {'name': 'pour to the board edge', 'kind': 'clearance', 'layer': 'F.Cu', 'net': net,
         'shape': {'segment': [ax, ay, bx, by, 0]}, 'intended': want}])


def _pour_edge(board, spec):
    pour = next(pour for pour in board.d['pours'] if pour['id'] == spec['pour'])
    board.feature(spec, [
        {'name': 'copper along a probe across the drawn edge', 'kind': 'section', 'layer': pour['layer'],
         'net': pour['net'], 'from': list(board.at(spec['probe'][0])), 'to': list(board.at(spec['probe'][1])),
         'intended': {'copper_mm': spec['inside_mm'], 'pieces': 1}}])


KINDS = {'pads': _pads, 'foreign_pads': _foreign_pads, 'via': _via, 'neck': _neck, 'island': _island,
         'keepout': _keepout, 'second_pour': _second_pour, 'cutout': _cutout, 'pour_edge': _pour_edge}

LAYER_TABLE = ('(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (9 "F.Adhes" user "F.Adhesive") '
               '(11 "B.Adhes" user "B.Adhesive") (13 "F.Paste" user) (15 "B.Paste" user) '
               '(5 "F.SilkS" user "F.Silkscreen") (7 "B.SilkS" user "B.Silkscreen") (1 "F.Mask" user) '
               '(3 "B.Mask" user) (17 "Dwgs.User" user "User.Drawings") (19 "Cmts.User" user "User.Comments") '
               '(21 "Eco1.User" user "User.Eco1") (23 "Eco2.User" user "User.Eco2") (25 "Edge.Cuts" user) '
               '(27 "Margin" user) (31 "F.CrtYd" user "F.Courtyard") (29 "B.CrtYd" user "B.Courtyard") '
               '(35 "F.Fab" user) (33 "B.Fab" user))')


def load_description(path):
    try:
        description = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise FixtureError('%s is not a readable description: %s' % (path, error)) from None
    for key in ('name', 'origin_mm', 'size_mm', 'parameters', 'nets', 'pours', 'features'):
        if key not in description:
            raise FixtureError('%s: the description has no "%s"' % (path, key))
    ids = [feature.get('id') for feature in description['features']]
    if len(set(ids)) != len(ids):
        raise FixtureError('%s: feature ids repeat' % path)
    for feature in description['features']:
        if feature.get('kind') not in KINDS:
            raise FixtureError('%s: feature %s has an unknown kind %r' % (path, feature.get('id'), feature.get('kind')))
    if description['parameters'].get('island_removal') not in ISLAND_MODES:
        raise FixtureError('%s: island_removal must be one of %s' % (path, ', '.join(ISLAND_MODES)))
    return description


def render(description):
    """The description as ``(board text, project dict, features dict)``.  Pure."""
    board = _Board(description)
    width, height = description['size_mm']
    corners = [(0, 0), (width, 0), (width, height), (0, height)]
    for a, b in zip(corners, corners[1:] + corners[:1]):
        board.line(a, b, width=description['parameters'].get('outline_line_width_mm', 0))
    for pour in description['pours']:
        board.zone(pour)
    for feature in description['features']:
        KINDS[feature['kind']](board, feature)
    text = ('(kicad_pcb (version 20260206) (generator "kfr") (generator_version "10.0") '
            '(general (thickness 1.6)) (paper "A4") %s (setup (pad_to_mask_clearance 0)) %s)\n'
            % (LAYER_TABLE, '\n'.join(board.items)))
    p = description['parameters']
    project = {
        'board': {'design_settings': {'rules': {
            'min_clearance': p['net_class_clearance_mm'],
            'min_copper_edge_clearance': p['edge_clearance_mm'],
            'min_track_width': 0.15, 'min_through_hole_diameter': 0.3,
            'min_via_diameter': 0.5, 'min_via_annular_width': 0.1, 'min_hole_clearance': 0.15,
            'min_hole_to_hole': 0.25}}},
        'net_settings': {'classes': [{
            'name': 'Default', 'clearance': p['net_class_clearance_mm'], 'track_width': p['track_width_mm'],
            'via_diameter': p['via_mm']['diameter'], 'via_drill': p['via_mm']['drill'],
            'diff_pair_width': 0.2, 'diff_pair_gap': 0.25}]},
        'meta': {'filename': description['name'] + '.kicad_pro', 'version': 3},
    }
    features = {'schema_version': 1, 'name': description['name'],
                'frame': 'KiCad board millimetres, y down',
                'parameters': {k: v for k, v in p.items() if k != 'why_these_values'},
                'features': board.features}
    return text, project, features


def write_board(description_path, out_dir):
    """Write ``<name>.kicad_pcb``, ``.kicad_pro`` and ``<name>.features.json`` (unfilled)."""
    description = load_description(description_path)
    text, project, features = render(description)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    board = out_dir / (description['name'] + '.kicad_pcb')
    board.write_text(text, encoding='utf-8', newline='\n')
    board.with_suffix('.kicad_pro').write_text(json.dumps(project, indent=2) + '\n', encoding='utf-8', newline='\n')
    features['description'] = {'path': str(description_path), 'sha256': _sha(description_path)}
    features['unfilled_board_sha256'] = _sha(board)
    path = out_dir / (description['name'] + '.features.json')
    path.write_text(json.dumps(features, indent=2) + '\n', encoding='utf-8', newline='\n')
    return board, path


# --- the KiCad reference -------------------------------------------------------------

def fill(board, out_dir):
    """Fill a copy of ``board`` with the engine: ``(filled board, record)``.

    ``kicad-cli pcb drc --refill-zones --save-board`` on empty KiCad settings,
    the path the repository's native fill is measured against.  The copy is
    stripped of saved fills first, and a result without one filled polygon is an
    error: a fill that computed nothing must not pass as a fill.
    """
    from ..autoroute.native_ops import strip_fills
    from ..fab import gate
    from .. import env
    board, out_dir = Path(board), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    filled = out_dir / board.name
    if filled.resolve() == board.resolve():
        raise FixtureError('the fill writes a copy; give another folder than the board\'s own')
    shutil.copyfile(board, filled)
    project = board.with_suffix('.kicad_pro')
    if project.is_file():
        shutil.copyfile(project, filled.with_suffix('.kicad_pro'))
    stripped = strip_fills(filled)
    before = _sha(filled)
    report = out_dir / (board.stem + '.drc.json')
    with tempfile.TemporaryDirectory() as settings:
        code, _out, err = gate.run_drc(filled, report, refill_zones=True, save_board=True,
                                       kicad_config_home=settings)
    filled.with_suffix('.kicad_prl').unlink(missing_ok=True)      # the engine's local view state, not data
    if code not in (0, 5) or _sha(filled) == before:
        raise FixtureError('kicad-cli did not refill and save the board (exit %s): %s' % (code, (err or '')[-300:]))
    data = pour_fill.kicad_board(filled)
    if not data['fills']:
        raise FixtureError('the refilled board holds no filled polygon')
    drc = json.loads(report.read_text(encoding='utf-8')) if report.is_file() else {}
    kinds = {}
    for violation in drc.get('violations', []):
        kinds[violation.get('type')] = kinds.get(violation.get('type'), 0) + 1
    return filled, {'engine': env.kicad_version(), 'command': 'kicad-cli pcb drc --refill-zones --save-board',
                    'source_board_sha256': _sha(board), 'fills_removed_first': stripped,
                    'filled_board_sha256': _sha(filled), 'drc_exit': code,
                    'drc_violations': kinds, 'drc_unconnected': len(drc.get('unconnected_items', []))}


def reference(filled, features_path, out_dir, fill_record=None):
    """The KiCad fill described: per feature, per layer and net, and the island decision."""
    data = pour_fill.kicad_board(filled)
    features = pour_fill.load_features(features_path)
    summary = {
        'schema_version': 1, 'board': {'path': str(filled), 'sha256': data['sha256']},
        'features_file': features['source'], 'fill': fill_record,
        'parameters': features.get('parameters'),
        'zones': [{k: v for k, v in zone.items() if k != 'outlines'} for zone in data['zones']],
        'rules': data['rules'],
        'layers': pour_fill.layer_summary(data['fills'], data['islands']),
        'features': pour_fill.summarise(data['fills'], features['features']),
    }
    summary['not_as_intended'] = [
        '%s: %s %s is %s, intended %s' % (f['id'], v['measure'], v['value_name'], v['value'], v['intended'])
        for f in summary['features'] for v in f['values'] if v.get('as_intended') is False]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'kicad-reference.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    lines = ['# KiCad reference fill', '',
             'Board `%s`, sha256 `%s`.' % (Path(filled).name, data['sha256'])]
    if fill_record:
        lines.append('Filled by %s (`%s`).' % (fill_record['engine'], fill_record['command']))
    lines += ['', '## Per layer and net', '',
              pour_fill._table(['layer', 'net', 'filled area mm2', 'islands'],
                               [[r['layer'], r['net'], r['area_mm2'], r['islands']] for r in summary['layers']]),
              '', '## Per feature', '']
    rows = []
    for feature in summary['features']:
        for index, value in enumerate(feature['values']):
            rows.append([feature['id'] if not index else '', feature['title'] if not index else '',
                         value['measure'], value['value_name'], value['value'], value.get('intended'),
                         {True: 'yes', False: 'NO', None: ''}[value.get('as_intended')]])
    lines.append(pour_fill._table(['id', 'feature', 'probe', 'value', 'KiCad', 'intended', 'as intended'], rows))
    lines += ['', '## Island decision', '']
    for feature in summary['features']:
        for value in feature['values']:
            if value['measure'] == 'pour inside the ring' and value['value_name'] == 'copper':
                lines.append('Feature %s: copper inside the closed ring is %s (island removal "%s").'
                             % (feature['id'], 'kept' if value['value'] else 'removed',
                                (features.get('parameters') or {}).get('island_removal')))
    if summary['not_as_intended']:
        lines += ['', '## Not as the description intends', ''] + ['- ' + line for line in summary['not_as_intended']]
    (out_dir / 'kicad-reference.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return summary


def pictures(filled, out_dir):
    """KiCad's own plot of the filled copper, top and bottom, with the labels."""
    from ..review.snapshot import copper_svg
    out_dir, before = Path(out_dir), _sha(filled)
    shots = [str(copper_svg(filled, out_dir / name, layers, fills=True))
             for name, layers in (('kicad-fill-top.svg', 'F.Cu,F.SilkS'), ('kicad-fill-bottom.svg', 'B.Cu,F.SilkS'))]
    Path(filled).with_suffix('.kicad_prl').unlink(missing_ok=True)      # the plot's local view state, not data
    if _sha(filled) != before:
        raise FixtureError('plotting changed the board')
    return shots


# --- the Fusion file -----------------------------------------------------------------

def _xml(document):
    return ET.tostring(document, encoding='utf-8', xml_declaration=True)


def export(board, template, out_dir, name):
    """Compile ``board`` into Fusion's format through the exporter: ``(report, paths)``.

    Writes ``<name>.brd`` (the board document alone) and ``<name>.f3z`` (the
    template archive with only its board replaced).  The report states the
    frame, what the derived template dropped and kept, the exporter's own
    limitations and the hashes of what went in and came out.
    """
    from ..emit import fusion_board
    from ..emit.fusion import repack
    from ..ir import sexpr
    from ..ir.fusion import FusionArchive
    board, template, out_dir = Path(board), Path(template), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tree = sexpr.parse(board.read_text(encoding='utf-8'))
    with FusionArchive(template) as archive:
        source = ET.fromstring(archive.board_bytes())
    derived, derivation = fusion_board.new_board_template(source, tree)
    nets = set()
    for node in sexpr.children(tree, 'footprint'):
        for pad in sexpr.children(node, 'pad'):
            net = sexpr.child(pad, 'net')
            if net is not None:
                nets.add(str(net[-1]))
    for tag in ('segment', 'arc', 'via', 'zone'):
        for node in sexpr.children(tree, tag):
            net = sexpr.child(node, 'net')
            if net is not None:
                nets.add(str(net[-1]))
    project = board.with_suffix('.kicad_pro')
    settings = json.loads(project.read_text(encoding='utf-8')) if project.is_file() else {}
    document, _packages, built = fusion_board.build(derived, board, {net: net for net in nets}, settings)
    brd = out_dir / (name + '.brd')
    brd.write_bytes(_xml(document))
    archive_path = out_dir / (name + '.f3z')
    packed = repack(template, archive_path, board=brd.read_bytes())
    root, _ = pour_fill.fusion_document(archive_path)
    if ET.tostring(root) != ET.tostring(ET.fromstring(brd.read_bytes())):
        raise FixtureError('the board in the archive differs from the board written')
    report = {
        'schema_version': 1, 'frame_mm': built['frame_mm'],
        'board': {'path': str(board), 'sha256': _sha(board)},
        'template': {'name': template.name, 'sha256': _sha(template),
                     'copper_layers': pour_fill.fusion_copper(source)},
        'new_board_template': derivation,
        'outputs': {brd.name: _sha(brd), archive_path.name: _sha(archive_path)},
        'archive_members': packed['members'],
        'limitations': built['limitations'],
        'not_verified': [
            'Fusion opening either file: no file of this export has been opened in the application.',
            'The archive keeps the schematic and the 3D document of the template; they describe another board.',
            'The cached board shape was written by the exporter, not by Fusion.',
            'Whether Fusion fills with the per-pour and per-pad values as KiCad reads them: that is the test.'],
    }
    return report, {'brd': brd, 'f3z': archive_path, 'document': document}


def mapping(filled_or_board, exported, frame, features=None):
    """The parameter mapping as rows: KiCad setting, Fusion setting, both values, how carried.

    Values are read back from the two files -- the KiCad board and the exported
    Fusion document -- not repeated from the description.
    """
    from ..emit import fusion_board
    from ..ir import sexpr
    kicad = pour_fill.kicad_board(filled_or_board)
    root, _ = pour_fill.fusion_document(exported)
    pours = pour_fill.fusion_pours(root)
    names = pour_fill.layer_names(root, kicad['copper'])
    rules = pour_fill.fusion_rules(root)
    pairs, missing, extra = pour_fill.match_pours(kicad, pours, names, frame)
    if missing or extra:
        raise FixtureError('the exported file does not hold the board\'s pours: only KiCad %s, only Fusion %s'
                           % (missing, extra))
    rows = []
    for zone, layer, pour, moved in pairs:
        attrs = pour['attributes']
        label = '%s / %s' % (layer, zone['net'])
        rows += [
            [label, 'zone net', zone['net'], 'signal name', pour['net'], 'written'],
            [label, 'zone layer', layer, 'polygonpour layer', attrs.get('layer'), 'written'],
            [label, 'outline vertices', len(zone['outlines'][0]), 'polygonoutlineobjects vertex',
             len(pour['outline']), 'written (outline distance %s mm)' % pour_fill._cell(round(moved, 6))],
            [label, 'connect_pads clearance', zone['clearance'], 'polygonpour isolate', attrs.get('isolate'), 'written'],
            [label, 'min_thickness', zone['min_thickness'], 'polygonpour width', attrs.get('width'), 'written'],
            [label, 'fill thermal_bridge_width', zone['thermal_bridge_width'], 'polygonpour thermalwidth',
             attrs.get('thermalwidth'), 'written'],
            [label, 'priority', zone['priority'], 'polygonpour rank', attrs.get('rank'),
             'written as 6 - priority (rank 1 fills first)'],
            [label, 'fill island_removal_mode', zone['island_removal_mode'], 'polygonpour orphans',
             attrs.get('orphans'), 'written (0 always remove = no, 1 never remove = yes)'],
            [label, 'fill thermal_gap', zone['thermal_gap'], 'design rule slThermalIsolate',
             rules.get('slThermalIsolate'), _retained(zone['thermal_gap'], rules.get('slThermalIsolate'))],
            [label, 'zone pad connection', zone['pad_connection'], 'polygonpour thermals',
             attrs.get('thermals', '(absent)'), 'NOT WRITTEN'],
            [label, 'fill mode', 'solid', 'polygonpour pour', attrs.get('pour', '(absent)'), 'NOT WRITTEN'],
            [label, 'hatch gap', '(solid fill: none)', 'polygonpour hatchspacing',
             attrs.get('hatchspacing', '(absent)'), 'NOT WRITTEN'],
        ]
    board_rows = [
        ['board', 'copper to edge clearance', kicad['rules'].get('edge_clearance'), 'design rule mdCopperDimension',
         rules.get('mdCopperDimension'), _retained(kicad['rules'].get('edge_clearance'), rules.get('mdCopperDimension'))],
        ['board', 'net class Default clearance', kicad['rules'].get('net_class_clearance'),
         'design rules mdWireWire / mdWirePad / mdWireVia / mdPadPad / mdPadVia / mdViaVia',
         ' / '.join(str(rules.get(k)) for k in ('mdWireWire', 'mdWirePad', 'mdWireVia', 'mdPadPad', 'mdPadVia', 'mdViaVia')),
         _retained(kicad['rules'].get('net_class_clearance'),
                   *[rules.get(k) for k in ('mdWireWire', 'mdWirePad', 'mdWireVia', 'mdPadPad', 'mdPadVia', 'mdViaVia')])],
        ['board', '(no KiCad setting)', '-', 'design rule slThermalsForVias', rules.get('slThermalsForVias'),
         'retained from the template'],
    ]
    tree = sexpr.parse(Path(filled_or_board).read_text(encoding='utf-8'))
    drawn = sorted({float(sexpr.value(sexpr.child(node, 'stroke'), 'width', 0))
                    for node in tree[1:] if isinstance(node, list) and str(node[0]).startswith('gr_')
                    and str(sexpr.value(node, 'layer')) == 'Edge.Cuts' and sexpr.child(node, 'stroke') is not None})
    native_widths = sorted({float(node.get('width')) for node in root.find('drawing/board/plain')
                            if node.get('layer') == '20' and node.get('width') is not None})
    board_rows.append(['board', 'outline line widths (Edge.Cuts)', ', '.join(pour_fill._cell(v) for v in drawn),
                       'layer 20 wire and circle width', ', '.join(pour_fill._cell(v) for v in native_widths),
                       'written; KiCad takes the edge clearance from the centre of the line whatever its width'])
    native = {(e.get('name'), p.get('name')): p for e in root.findall('drawing/board/elements/element')
              for lib in root.findall('drawing/board/libraries/library')
              for pkg in lib.findall('packages/package') if pkg.get('name') == e.get('package')
              for p in list(pkg.findall('pad')) + list(pkg.findall('smd'))}
    pad_rows = []
    for footprint in sexpr.children(tree, 'footprint'):
        reference = next(str(p[2]) for p in sexpr.children(footprint, 'property') if str(p[1]) == 'Reference')
        for pad in sexpr.children(footprint, 'pad'):
            written = native.get((reference, str(pad[1])))
            net = sexpr.child(pad, 'net')
            angle = sexpr.value(pad, 'thermal_bridge_angle')
            pad_rows.append(['%s.%s' % (reference, pad[1]), str(net[-1]) if net is not None else '',
                             str(sexpr.value(pad, 'zone_connect', '(absent: zone decides)')),
                             written.get('thermals') if written is not None else '(pad missing)',
                             '(absent)' if angle is None else str(angle), 'no native setting'])
    restricts = [[node.get('layer'), len(node.findall('vertex'))]
                 for node in root.findall('drawing/board/plain/polygon') if node.get('layer') in ('41', '42', '43')]
    return {'pours': rows, 'board': board_rows, 'pads': pad_rows, 'restricts': restricts,
            'static': [list(row) for row in fusion_board.POUR_SETTINGS]}


def _retained(kicad, *native):
    values = [pour_fill._length(value) for value in native]
    if kicad is None or any(value is None for value in values):
        return 'NOT WRITTEN: rule retained from the template; values could not be compared'
    same = all(abs(float(kicad) - value) <= 1e-6 for value in values)
    return 'NOT WRITTEN: rule retained from the template; %s' % (
        'equal to the KiCad value' if same else 'DIFFERS from the KiCad value')


def mapping_markdown(table, export_report):
    header = ['pour', 'KiCad setting', 'KiCad value', 'Fusion setting', 'value in the Fusion file', 'carried']
    lines = [
        '# Pour parameter mapping: KiCad to Fusion', '',
        'Read from the two files of this package: the KiCad board and the exported Fusion board.',
        'How Fusion uses a value is read from the exporter and importer code, not verified in the application.',
        '', '## Per pour', '', pour_fill._table(header, table['pours']),
        '', '## Board rules', '', pour_fill._table(header, table['board']),
        '', '## Pads', '',
        'A pad is written with `thermals="no"` when KiCad connects it solid (`zone_connect 2`), else `thermals="yes"`.',
        '', pour_fill._table(['pad', 'net', 'KiCad zone_connect', 'Fusion thermals written',
                              'KiCad thermal_bridge_angle', 'Fusion spoke angle'], table['pads']),
        '', '## Keep-out', '',
        'A copper keep-out is written as a polygon on the restrict layer of its face (41 top, 42 bottom).',
        '', pour_fill._table(['restrict layer', 'vertices'], table['restricts']),
        '', '## Every pour setting the exporter knows, and what it does with it', '',
        pour_fill._table(['KiCad setting', 'Fusion setting', 'exporter'], table['static']),
        '', '## Frame', '',
        'A Fusion point (x, y) is the KiCad point (x + %s, %s - y).' % tuple(
            pour_fill._cell(float(v)) for v in export_report['frame_mm']),
    ]
    return '\n'.join(lines) + '\n'


# --- the dry run -------------------------------------------------------------------------

def simulated_return(exported, kicad_fills, names, frame, out, alter=None):
    """Write KiCad's fill into a copy of the exported board, as Fusion stores a fill.

    SYNTHETIC: this is not a file Fusion wrote.  It exists to prove the
    comparison reads a stored fill correctly (unaltered: it must agree exactly)
    and that it can fail (``alter`` maps ``(layer, net)`` to a function that
    changes that fill first).
    """
    root, _ = pour_fill.fusion_document(exported)
    dx, dy = frame
    native = {kicad: number for number, kicad in names.items()}
    pending = dict(kicad_fills)
    for signal in root.iter('signal'):
        for pour in signal.findall('polygonpour'):
            layer = names[pour.get('layer')]
            key = (layer, signal.get('name'))
            for old in pour.findall('polygonfilldetails'):
                pour.remove(old)
            details = ET.SubElement(pour, 'polygonfilldetails')
            geometry = pending.pop(key, None)
            if geometry is None:
                continue                       # a second pour of the same layer and net: already written
            if alter and key in alter:
                geometry = alter[key](geometry)
            for polygon in pour_fill._parts(geometry):
                shape = ET.SubElement(details, 'polygonshape', layer=native[layer])
                ring = [(x - dx, dy - y) for x, y in polygon.exterior.coords]
                objects = ET.SubElement(shape, 'polygonoutlineobjects')
                for x, y in ring[:-1]:
                    ET.SubElement(objects, 'vertex', x=_n(x), y=_n(y))
                segments = ET.SubElement(shape, 'polygonoutlinesegments')
                for x, y in ring:
                    ET.SubElement(segments, 'vertex', x=_n(x), y=_n(y))
                holes = ET.SubElement(shape, 'polygonholelist')
                for interior in polygon.interiors:
                    hole = ET.SubElement(holes, 'polygonholesegments')
                    for x, y in interior.coords:
                        ET.SubElement(hole, 'vertex', x=_n(x - dx), y=_n(dy - y))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(_xml(root))
    return out


def dry_run(filled, exported_brd, features_path, export_report, out_dir):
    """Run the comparison on files made here: must agree, must differ, must be unverified."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    kicad = pour_fill.kicad_board(filled)
    root, _ = pour_fill.fusion_document(exported_brd)
    names = pour_fill.layer_names(root, kicad['copper'])
    frame = tuple(export_report['frame_mm'])
    features = pour_fill.load_features(features_path)
    relief = next((m for f in features['features'] for m in f['measures']
                   if m['kind'] == 'relief' and m['intended'].get('spokes')), None)
    if relief is None:
        raise FixtureError('the features hold no thermal relief to close for the altered dry run')
    pad = pour_fill.shape_geometry(relief['pad'])
    closed = (relief['layer'], relief['net'])
    other = next(key for key in sorted(kicad['fills']) if key != closed)
    alter = {closed: lambda g: g.union(pad.buffer(relief['gap_mm'] + 0.05)),
             other: lambda g: g.buffer(-0.1)}
    cases = [
        ('agrees', 'SYNTHETIC-return-kicad-fill-unaltered.brd',
         simulated_return(exported_brd, kicad['fills'], names, frame,
                          out_dir / 'SYNTHETIC-return-kicad-fill-unaltered.brd'), 0),
        ('differs', 'SYNTHETIC-return-altered.brd',
         simulated_return(exported_brd, kicad['fills'], names, frame,
                          out_dir / 'SYNTHETIC-return-altered.brd', alter), 5),
        ('not_verified', Path(exported_brd).name, Path(exported_brd), 6),
    ]
    results = []
    for label, shown, path, expected in cases:
        report = pour_fill.compare(filled, path, frame=frame, features=features, exported=exported_brd)
        stem = 'dry-run-' + label.replace('_', '-')
        (out_dir / (stem + '.json')).write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        (out_dir / (stem + '.md')).write_text(pour_fill.markdown(report), encoding='utf-8')
        results.append({'case': label, 'file': shown, 'sha256': _sha(path), 'expected_exit': expected,
                        'exit': report['exit_code'], 'status': report['status'],
                        'findings': report['findings'], 'not_verified': report['not_verified'],
                        'report': stem + '.md'})
    altered = {'closed_relief': {'layer': closed[0], 'net': closed[1], 'probe': relief['name']},
               'shrunk_by_0.1_mm': {'layer': other[0], 'net': other[1]}}
    record = {'schema_version': 1, 'synthetic': True,
              'what': 'KiCad\'s own fill written into the exported board in the stored-fill form; no file here '
                      'was written by Fusion',
              'altered': altered, 'cases': results,
              'passed': all(r['exit'] == r['expected_exit'] for r in results)}
    (out_dir / 'dry-run.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    return record


# --- the package ---------------------------------------------------------------------------

INSTRUCTIONS = '''# Pour fill test: what to do

It takes a few minutes. Nothing in your own designs is touched.

## 1. Upload

Upload `{f3z}` to Fusion and open its board (PCB).

It must show a 50 x 30 mm board with the letters A to K, as in `kicad-fill-top.svg`.
If Fusion does not open it, or shows another board, upload `{brd}` instead and open that.

## 2. Fill

In the board editor, fill the pours: **Ratsnest** (type `RATSNEST`, Enter) or **Repour All**.
Copper must appear on the top and on the bottom layer.

## 3. Save and download

Save. Then export the design as a Fusion archive and put it in your Downloads folder as

    {returned}

If you uploaded the `.brd`, export the board instead and name it `{returned_brd}`.
No Gerber export is needed: Fusion saves the filled copper in the file.

## Do not change

- the pours: outline, isolate, width, thermals, rank, orphans
- the design rules (DRC), the layer stack, the board outline
- any pad, track, via or text: do not move, route or delete

If Fusion asks or warns about anything when opening, note what it said.
The archive carries the schematic of the design it was made from, not one of
this board; a message that board and schematic do not match is expected.

## Then

Tell us the file is there. We run, with the files of this folder:

    python -m kicad_fusion.verify.pour_fill {board} <Downloads>/{returned} --export-report export-report.json --features {features} --exported {f3z}

It prints, per layer and net, the copper area in KiCad and in Fusion, the area
that differs and the largest distance between the two copper edges, and the
features A to K side by side.

## In this folder

| file | what it is |
| --- | --- |
| `{f3z}` | the file to upload |
| `{brd}` | the same board alone, if the archive does not open |
| `{board}` | the KiCad board, filled by KiCad |
| `kicad-fill-top.svg`, `kicad-fill-bottom.svg` | KiCad's fill, top and bottom |
| `kicad-reference.md` | what KiCad filled at each feature |
| `PARAMETER-MAPPING.md` | every pour setting: KiCad value, Fusion value, written or not |
| `{features}` | where each feature is probed |
| `export-report.json` | hashes and the coordinate frame of the export |
| `dry-run/` | the comparison run on files we made ourselves (not from Fusion) |
| `real-design/` | if present: the same comparison already run on a design Fusion saved; nothing to do |
'''


def package(description_path, template, out_dir):
    """Everything the owner and the comparison need, in a new folder: the record."""
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FixtureError('%s is not empty; the package is written into a new folder' % out_dir)
    description = load_description(description_path)
    name = description['name']
    with tempfile.TemporaryDirectory() as work:
        unfilled, features_work = write_board(description_path, Path(work) / 'unfilled')
        filled, fill_record = fill(unfilled, out_dir)
        data = pour_fill.load_features(features_work)
    features_path = out_dir / features_work.name
    data.pop('source', None)
    data['filled_board_sha256'] = _sha(filled)
    features_path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8', newline='\n')
    summary = reference(filled, features_path, out_dir, fill_record)
    shots = pictures(filled, out_dir)
    report, paths = export(filled, template, out_dir, name)
    table = mapping(filled, paths['brd'], tuple(report['frame_mm']))
    report['mapping'] = table
    (out_dir / 'export-report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    (out_dir / 'PARAMETER-MAPPING.md').write_text(mapping_markdown(table, report), encoding='utf-8')
    dry = dry_run(filled, paths['brd'], features_path, report, out_dir / 'dry-run')
    names = dict(f3z=paths['f3z'].name, brd=paths['brd'].name, board=filled.name, features=features_path.name,
                 returned=name + '-return.f3z', returned_brd=name + '-return.brd')
    (out_dir / 'INSTRUCTIONS.md').write_text(INSTRUCTIONS.format(**names), encoding='utf-8')
    (out_dir / (filled.stem + '.drc.json')).unlink(missing_ok=True)
    record = {'schema_version': 1, 'folder': str(out_dir),
              'files': {p.relative_to(out_dir).as_posix(): _sha(p) for p in sorted(out_dir.rglob('*')) if p.is_file()},
              'fill': fill_record, 'not_as_intended': summary['not_as_intended'],
              'pictures': [Path(p).name for p in shots], 'dry_run_passed': dry['passed'],
              'dry_run': [{k: c[k] for k in ('case', 'expected_exit', 'exit', 'status')} for c in dry['cases']],
              'export_not_verified': report['not_verified']}
    (out_dir / 'package.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    return record


# --- a real design, through the importer -----------------------------------------------------

def import_compare(fusion_file, out_dir):
    """KiCad's fill of a Fusion design's own pours against the fill the file stores.

    The board document is imported (``emit/kicad_pcb.import_board`` rebuilds
    the pours from the source), the source design rules are written into the
    project (``apply_design_rules``), the engine fills, and the result is
    compared with the stored fill in the importer's frame: (x, -y), no offset.
    """
    from ..emit import kicad_pcb
    fusion_file, out_dir = Path(fusion_file), Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FixtureError('%s is not empty; the run is written into a new folder' % out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    root, kind = pour_fill.fusion_document(fusion_file)
    source = out_dir / 'source.brd'
    source.write_bytes(_xml(root))
    imported = out_dir / 'imported' / 'board.kicad_pcb'
    record = kicad_pcb.import_board(source, imported)
    project = imported.with_suffix('.kicad_pro')
    if not project.is_file():
        project.write_text(json.dumps({'board': {'design_settings': {'rules': {}}}, 'net_settings': {'classes': []},
                                       'meta': {'filename': project.name, 'version': 3}}, indent=2) + '\n',
                           encoding='utf-8')
    rules = kicad_pcb.apply_design_rules(project, source)
    filled, fill_record = fill(imported, out_dir / 'filled')
    report = pour_fill.compare(filled, fusion_file, frame=(0.0, 0.0))
    report['import'] = {'source': {'path': str(fusion_file), 'sha256': _sha(fusion_file), 'container': kind},
                        'pours_rebuilt': record['pours'], 'stack_remapped': record.get('stack_remapped'),
                        'design_rules_applied': rules, 'fill': fill_record}
    (out_dir / 'comparison.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    (out_dir / 'comparison.md').write_text(pour_fill.markdown(report), encoding='utf-8')
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='command', required=True)
    one = commands.add_parser('board', help='write the unfilled board and its features file')
    one.add_argument('description', type=Path)
    one.add_argument('out', type=Path)
    two = commands.add_parser('package', help='board, KiCad fill, Fusion file, mapping, dry run')
    two.add_argument('description', type=Path)
    two.add_argument('template', type=Path, help='a Fusion archive whose stack and rules are kept')
    two.add_argument('out', type=Path)
    three = commands.add_parser('import-compare', help='import a Fusion design, fill in KiCad, compare')
    three.add_argument('fusion', type=Path)
    three.add_argument('out', type=Path)
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 2
    try:
        if args.command == 'board':
            board, features = write_board(args.description, args.out)
            print(json.dumps({'board': str(board), 'sha256': _sha(board), 'features': str(features)}, indent=2))
            return 0
        if args.command == 'package':
            record = package(args.description, args.template, args.out)
            print(json.dumps({k: v for k, v in record.items() if k != 'files'}, indent=2))
            if not record['dry_run_passed']:
                return 5
            return 5 if record['not_as_intended'] else 6
        report = import_compare(args.fusion, args.out)
        sys.stdout.write(pour_fill.markdown(report))
        return report['exit_code']
    except Exception as error:                       # any tooling failure: exit 2, named
        print(json.dumps({'error': '%s: %s' % (type(error).__name__, error)}), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())

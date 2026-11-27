"""Enumerate legal escape via slots for unrouted SMD pins, assign them jointly.

Adopted from the predecessor repository's ``escape_slot_planner.py`` (see
``vendor/PROVENANCE.md``), re-based onto the KiCad board grammar: the copper
model is :mod:`kicad_fusion.verify.copper` (name-valued nets, composed pad
rotation), the keepouts are the board's own keepout zones, and the retained
geometry is proved by re-reading the written board, not by trusting the edit.

Plan-only by default.  It reports every legal candidate slot per unfinished
pin plus a mutually compatible assignment, without writing CAD.  ``--apply``
additionally writes a seeded board COPY — never the board it read from —
and only when the retained-geometry checks pass on the copy: re-read copper,
original multiset preserved, every inserted track and via re-proved legal
against the board as seeded (own net exempt, every other object clearance).

Supply bounds, exclusions, reserved layers and target nets explicitly through
the config file; unknown keys fail closed.  ``clearance_mm``/``trace_mm`` are
required: the successor's designrules fallback was its EAGLE file's param
table, and a KiCad board's netclass defaults are a different vocabulary this
port does not guess.

The candidate model checks the actual copper on all active layers,
solderable lands on both faces, drill separation, keepouts and mechanical
holes.  It does not run a router, prove engine connectivity, or qualify
impedance, current capacity or signal integrity — the two-truths gate (the
engine's DRC afterwards) stays the judge of the seeded result.

Exit codes: 0 planned fully; 5 = pins left unescaped (findings present);
2 = tooling failure.
"""
import argparse
import hashlib
import json
import math
import time
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union
from shapely.strtree import STRtree

from ..ir import sexpr
from ..ir.sexpr import child, children
from ..verify.copper import WIRE, VIA, PAD, FILL, copper, read_copper
from ..verify.pad_anchors import pad_polygon

TOL = 1e-5

_ALLOWED = {'bounds', 'excluded_regions', 'reserved_layers', 'nets',
            'excluded_nets', 'components', 'force_nets', 'via', 'escape',
            'clearance_mm', 'trace_mm', 'drill_clearance_mm',
            'board_edge_clearance_mm', 'land_clearance_mm', 'deadline_s',
            'max_visits', 'required'}

_REQUIRED = ('nets', 'via', 'escape', 'clearance_mm', 'trace_mm',
             'drill_clearance_mm', 'board_edge_clearance_mm')


def load_config(path):
    """Read the per-board planning configuration; unknown keys fail closed."""
    config = json.loads(Path(path).read_text(encoding='utf-8'))
    unknown = set(config) - _ALLOWED
    if unknown:
        raise ValueError('Unknown config keys: %s' % sorted(unknown))
    visits = config.get('max_visits')
    if visits is not None and (not isinstance(visits, int) or isinstance(visits, bool)
                               or visits <= 0):
        raise ValueError('max_visits must be a positive integer')
    for key in _REQUIRED:
        if key not in config or (key == 'nets' and not config['nets']):
            raise ValueError('Missing required config key: %s' % key)
    if set(config['via']) != {'drill_mm', 'diameter_mm', 'layers'}:
        raise ValueError('Config via needs exactly drill_mm, diameter_mm, layers')
    if len(config['via']['layers']) != 2:
        raise ValueError('Config via layers names the two span layers')
    if set(config['escape']) != {'offset_mm', 'extensions_mm'}:
        raise ValueError('Config escape needs exactly offset_mm, extensions_mm')
    return config


def keepouts(tree):
    """The board's keepout zones: (label, kind, region, layers) with kind
    'via' or 'copper' from the zone's own not_allowed flags.  The region is
    the zone's declared polygon (the design shape, not a refill)."""
    rows = []
    for zone in sexpr.children(tree, 'zone'):
        keep = sexpr.child(zone, 'keepout')
        if keep is None:
            continue
        flags = {}
        for flag in keep[1:]:
            if isinstance(flag, sexpr.Node) and len(flag) > 1:
                flags[str(flag[0])] = str(flag[-1])
        layers_node = sexpr.child(zone, 'layers')
        layers = [str(t) for t in (sexpr.atoms(layers_node)
                                   if layers_node is not None else [])]
        regions = []
        for poly in sexpr.children(zone, 'polygon'):
            pts = sexpr.child(poly, 'pts')
            if pts is None:
                continue
            ring = []
            for xy in sexpr.children(pts, 'xy'):
                atoms = sexpr.atoms(xy)
                ring.append((float(atoms[0]), float(atoms[1])))
            if len(ring) >= 3:
                regions.append(Polygon(ring))
        if not regions:
            continue
        if flags.get('vias') == 'not_allowed':
            rows.append((str(zone), 'via', unary_union(regions), layers))
        if flags.get('tracks') == 'not_allowed':
            rows.append((str(zone), 'copper', unary_union(regions), layers))
    return rows


class Planner:
    def __init__(self, board_path, config, rules_board=None):
        from ..ir.sexpr import child, children, parse
        self.board_path = Path(board_path)
        # the board whose project rules bound the config (a seeded copy is checked
        # against the rules of the board it was seeded from)
        self.rules_board = Path(rules_board) if rules_board else self.board_path
        self.config = config
        self.clearance = float(config['clearance_mm'])
        self.trace = float(config['trace_mm'])
        self.drill_clearance = float(config['drill_clearance_mm'])
        self.edge = float(config['board_edge_clearance_mm'])
        if 'land_clearance_mm' not in config:
            raise ValueError('Config land_clearance_mm is required (via drill to solderable land)')
        self.land_clearance = float(config['land_clearance_mm'])
        self._check_against_project_rules(config)
        self.bounds = box(*config['bounds']) if config.get('bounds') else None
        self.excluded = (unary_union([box(*pts) for pts in config['excluded_regions']])
                         if config.get('excluded_regions') else None)
        self.reserved = set(config.get('reserved_layers', ()))
        tree = parse(self.board_path.read_text(encoding='utf-8'))
        self.keepouts = keepouts(tree)
        self.objects = copper(tree)
        for o in self.objects:
            # the reader returns measured geometry; the planner builds each
            # row's own shape exactly once, here, for the layer indices
            o['shape'] = self.shape_of(o)
        self.layers = sorted({o['layer'] for o in self.objects})
        self.trees = {}
        for layer in self.layers:
            # Pour fills are not obstacles: the engine refills them around new
            # copper (the maze's law too).  Counting them made a board with its
            # planes kept escape 0 of 27 BGA pins where the stripped board
            # escaped 27; keepouts and fixed copper still count.
            obs = [o for o in self.objects if o['layer'] == layer and o['kind'] != FILL]
            self.trees[layer] = (obs, STRtree([o['shape'] for o in obs]))
        self.lands = unary_union([pad_polygon(o) for o in self.objects
                                  if o['kind'] == PAD])
        self.holes = [dict(center=Point(o['x'], o['y']), drill=o['drill'],
                           net=o['net'],
                           label='via' if o['kind'] == VIA
                           else 'pad %s.%s' % (o['reference'], o['name']))
                      for o in self.objects
                      if o['kind'] in (VIA, PAD) and (o['drill'] or 0) > 0]
        self.mechanical = [dict(center=Point(o['x'], o['y']), drill=o['drill'])
                           for o in self.objects
                           if o['kind'] == PAD and (o['drill'] or 0) > 0
                           and not any('.Cu' in t or t == '*.Cu'
                                       for t in o['layers'])]
        self.via_drill = float(config['via']['drill_mm'])
        self.via_half = float(config['via']['diameter_mm']) / 2
        self.trace_half = self.trace / 2
        self.spoke_rings = self._spoke_rings(tree)
        self.outline = self._outline(tree)

    def _check_against_project_rules(self, config):
        """Refuse a configured value looser than the board's own rules: this planner seeds
        the board without a DRC run, so its numbers may only be stricter."""
        from . import campaign
        from .rule_dimensions import effective_dimensions, check_annulus
        rules = effective_dimensions(self.rules_board, campaign.project_rules(self.rules_board))
        floors = (('clearance_mm', self.clearance, rules['clearance']),
                  ('trace_mm', self.trace, rules['track_width']),
                  ('drill_clearance_mm', self.drill_clearance, rules['hole_to_hole']),
                  ('board_edge_clearance_mm', self.edge, rules['edge_clearance']),
                  ('via.drill_mm', float(config['via']['drill_mm']), rules['via_drill']),
                  ('via.diameter_mm', float(config['via']['diameter_mm']), rules['via_diameter']))
        looser = ['%s %.4g < project %.4g' % (k, v, f) for k, v, f in floors if v < f - TOL]
        if looser:
            raise ValueError('Config is looser than the project rules: ' + '; '.join(looser))
        check_annulus(float(config['via']['drill_mm']), float(config['via']['diameter_mm']), rules)

    def _outline(self, tree):
        """The board's Edge.Cuts outline as segments (lines, arcs, circles, rectangles, polygons)."""
        from .maze import _edge_segments, ARC_TOLERANCE_MM
        from shapely.geometry import MultiLineString
        segments = []
        self.outline_error = 0.0
        for line in children(tree, 'gr_line'):
            layer = child(line, 'layer')
            if layer is not None and 'Edge.Cuts' in str(layer[1]):
                s, e = child(line, 'start'), child(line, 'end')
                segments.append(((float(s[1]), float(s[2])), (float(e[1]), float(e[2]))))
        for tag in ('gr_arc', 'gr_circle', 'gr_rect', 'gr_poly'):
            for shape in children(tree, tag):
                layer = child(shape, 'layer')
                if layer is not None and 'Edge.Cuts' in str(layer[1]):
                    edges = _edge_segments(tag, shape)
                    if tag in ('gr_arc', 'gr_circle'):
                        self.outline_error = ARC_TOLERANCE_MM
                    if tag == 'gr_circle' and edges:
                        edges[-1] = (edges[-1][0], edges[0][0])
                    segments.extend(edges)
        self.board_material = None
        if not segments:
            # without an outline only the configured bounds can say where the board is;
            # with neither, no candidate could be checked against board material
            if self.bounds is None:
                raise ValueError('The board has no Edge.Cuts outline and the config states no bounds; '
                                 'escape copper cannot be checked against board material')
            return None
        from shapely.ops import polygonize_full
        from .maze import _inside_poly_outlines
        outline = MultiLineString(segments)
        faces, cuts, dangles, invalid = polygonize_full(unary_union(outline))
        if any(not geometry.is_empty for geometry in (cuts, dangles, invalid)) or faces.is_empty:
            raise ValueError('Edge.Cuts does not form closed board material')
        # Polygonization also returns the cutout faces. Odd/even containment
        # retains board material, including separate boards and nested islands.
        material = [face for face in faces.geoms
                    if _inside_poly_outlines(tuple(face.representative_point().coords)[0], segments)]
        self.board_material = unary_union(material)
        return outline

    def shape_of(self, obj):
        if obj['kind'] == WIRE:
            return LineString([obj['start'], obj['end']]).buffer(
                obj['width'] / 2, quad_segs=12)
        if obj['kind'] == VIA:
            return Point(obj['x'], obj['y']).buffer(obj['size'] / 2, quad_segs=24)
        if obj['kind'] == PAD:
            return pad_polygon(obj)
        return Polygon(obj['points'], holes=[ring for ring in obj['holes'] if ring])

    def free(self, shape, layer, net):
        obs, tree = self.trees[layer]
        return all(net == obs[i]['net'] or shape.distance(obs[i]['shape']) >=
                   self.clearance - TOL for i in tree.query(shape.buffer(self.clearance)))

    def target_pins(self):
        """SMD pads of unrouted target nets; partly-routed nets are out of scope.

        A net counts as unfinished when it carries no wire, via or pour.
        Partially routed nets are reported separately unless force-listed.
        """
        nets = {n for n in self.config['nets']
                if n not in set(self.config.get('excluded_nets', []))}
        components = set(self.config.get('components', []))
        force = set(self.config.get('force_nets', []))
        unfinished, partial = set(), set()
        carrying = {o['net'] for o in self.objects
                    if o['kind'] in (WIRE, VIA, FILL)}
        for name in sorted(nets):
            if name in carrying and name not in force:
                partial.add(name)
            else:
                unfinished.add(name)
        pads = {}
        for obj in self.objects:
            if obj['kind'] != PAD:
                continue
            same_face = obj['layer'] in ('F.Cu', 'B.Cu')
            smd = same_face and not (obj['drill'] or 0) > 0
            if smd and obj['net'] in unfinished:
                if not components or obj['reference'] in components:
                    pads.setdefault(obj['net'], []).append(obj)
        return pads, partial

    def candidate_legal(self, pad, shape_top, end, net):
        """Restrictions, bounds, exclusions, mechanical holes, lands, drills."""
        labels = []
        if self.bounds is not None and not self.bounds.buffer(TOL).covers(shape_top):
            labels.append('board-edge clearance')
        if self.outline is not None and shape_top.distance(self.outline) < self.edge + self.outline_error - TOL:
            labels.append('board-edge clearance (outline)')
        if self.board_material is not None and not self.board_material.covers(shape_top):
            labels.append('outside board material')
        if self.excluded is not None and shape_top.intersects(self.excluded):
            labels.append('excluded region')
        for zone, kind, region, layers in self.keepouts:
            label = zone[:40]
            if kind == 'via' and shape_top.intersects(region):
                labels.append('%s via restriction' % label)
            elif kind == 'copper' and (pad['layer'] in layers or not layers) and \
                    shape_top.buffer(self.trace_half).intersects(region):
                labels.append('%s copper restriction' % label)
        for hole in self.mechanical:
            if shape_top.distance(hole['center']) < hole['drill'] / 2 + self.edge - TOL:
                labels.append('mechanical-hole copper clearance')
        if end.distance(self.lands) < self.land_clearance - TOL:
            labels.append('via drill too close to solderable land')
        for other in self.holes:
            if other['net'] == net:
                # the re-seed referee calls this rule against the board AS
                # SEEDED, where the candidate's own escape via would be its
                # own drill witness; a same-net drill pair is not a spacing
                # licence the planner grants, only its own rows are exempt
                continue
            gap = end.distance(other['center']) - (self.via_drill + other['drill']) / 2
            if gap < self.drill_clearance - TOL:
                labels.append('drill clearance to %s' % other['label'])
        if self.spoke_rings is not None and end.buffer(self.via_half).intersects(self.spoke_rings):
            labels.append('pour spoke corridor')
        return labels

    def _spoke_rings(self, tree):
        """Thermal-spoke corridors around the pads of poured nets.

        A via dropped next to a pour pad cuts its spokes off the plane (the
        engine's starved_thermal; measured: three decoupling-capacitor GND
        pads under a BGA starved by escape vias once the planes were kept).
        The corridor is the general router's and the maze closer's law,
        ``thermal_gap + min_thickness + clearance`` of the board's own pours,
        around each pad of a poured net that is not itself being escaped.
        """
        from ..autoroute import campaign, stack
        poured = set(stack.poured_nets(self.board_path))
        if not poured:
            return None
        margin = campaign.spoke_corridor(self.board_path, poured, self.clearance)['margin_mm']
        if margin <= 0:
            return None
        targets = set(self.config['nets'])
        # Only thermal-relief pads have spokes to starve: a pad declaring
        # zone_connect 2 (solid) or 0 (none) is left out (measured: a BGA's
        # solid-connected GND balls would otherwise ring the whole ball field
        # and escape 8 of 27 pins; the engine flagged none of them).
        no_spokes = set()
        for fp in children(tree, 'footprint'):
            ref = next((str(p[2]).strip('"') for p in children(fp, 'property')
                        if len(p) > 2 and str(p[1]).strip('"') == 'Reference'), '')
            for pad in children(fp, 'pad'):
                zc = child(pad, 'zone_connect')
                if zc is not None and str(zc[1]) in ('0', '2'):
                    no_spokes.add((ref, str(pad[1]).strip('"')))
        rings = [Point(o['x'], o['y']).buffer(max(o['w'] or 0, o['h'] or 0) / 2 + margin, 16)
                 for o in self.objects
                 if o['kind'] == PAD and o['net'] in poured and o['net'] not in targets
                 and (o['reference'], o['name']) not in no_spokes]
        return unary_union(rings) if rings else None

    def build(self, pads):
        """All legal candidate slots per pin label, sorted by escape length.

        Candidates sharing a quantized end location are deduplicated to the
        shortest path; separate rejected-by-reason counters are kept so the
        report shows why a pin lost slots instead of silently erasing them."""
        cfg = self.config
        offset = float(cfg['escape']['offset_mm'])
        extensions = [float(v) for v in cfg['escape']['extensions_mm']]
        result = {}
        rejected = {}
        for net, group in sorted(pads.items()):
            for pad in group:
                x, y = pad['x'], pad['y']
                by_end = {}
                reasons = {}
                for sx in (-1, 1):
                    for sy in (-1, 1):
                        corner = (x + offset * sx, y + offset * sy)
                        paths = [[(x, y), corner]]
                        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                            for ext in extensions:
                                paths.append([(x, y), corner,
                                              (corner[0] + ext * dx, corner[1] + ext * dy)])
                        for path in paths:
                            end = Point(path[-1])
                            via = end.buffer(self.via_half, quad_segs=24)
                            track = LineString(path).buffer(self.trace_half, quad_segs=12)
                            top = unary_union([track, via])
                            reasons_now = self.candidate_legal(pad, top, end, net)
                            if reasons_now:
                                for label in reasons_now:
                                    reasons[label] = reasons.get(label, 0) + 1
                                continue
                            if any(not self.free(via, layer, net)
                                   for layer in self.layers):
                                reason = 'copper clearance'
                                reasons[reason] = reasons.get(reason, 0) + 1
                                continue
                            if not self.free(track, pad['layer'], net):
                                reason = 'copper clearance'
                                reasons[reason] = reasons.get(reason, 0) + 1
                                continue
                            candidate = {'pad': pad['name'], 'part': pad['reference'],
                                         'net': net, 'layer': pad['layer'],
                                         'path': path,
                                         'length': LineString(path).length,
                                         '_via': via, '_top': top}
                            key = (round(end.x, 6), round(end.y, 6))
                            kept = by_end.get(key)
                            if kept is None or candidate['length'] < kept['length']:
                                by_end[key] = candidate
                label = '%s.%s' % (pad['reference'], pad['name'])
                result[label] = sorted((by_end[k] for k in by_end),
                                       key=lambda c: c['length'])
                if reasons:
                    rejected[label] = reasons
        self.rejected_by_pin = rejected
        return result

    def assign(self, candidates):
        """Jointly compatible escape assignment; no two chosen escapes conflict.

        The search is bounded by a deterministic visit budget (``max_visits``,
        default 5,000,000 states) so reports reproduce identically; an
        explicit ``deadline_s`` remains as an optional wall-clock backstop.
        When the budget stops the search early, ``search_exhausted`` is
        False and the reported assignment is best-found, not proven optimal.
        """
        visits_cap = int(self.config.get('max_visits', 5_000_000))
        deadline_s = self.config.get('deadline_s')
        deadline = time.monotonic() + float(deadline_s) if deadline_s else None
        required = set(self.config.get('required', []))
        all_c = []
        groups = {}
        for label in sorted(candidates):
            ids = []
            for c in candidates[label]:
                c = dict(c)
                c['pad_label'] = label
                ids.append(len(all_c))
                all_c.append(c)
            groups[label] = ids
        for label in required:
            # an empty candidate list IS "no legal escape candidates" --
            # the label can exist in groups and still be unsatisfiable
            if label not in groups or not groups[label]:
                raise ValueError('Required pin has no legal escape candidates: %s' % label)
        if not all_c:
            self.search_exhausted = True
            return []
        conflicts = {}
        tree = STRtree([c['_top'] for c in all_c])
        for i, c in enumerate(all_c):
            mine = set()
            for j in tree.query(c['_top'].buffer(self.clearance)):
                other = all_c[j]
                if i == j or c['net'] == other['net']:
                    continue
                if c['_top'].distance(other['_top']) < self.clearance - TOL or \
                        c['_via'].distance(other['_via']) < self.clearance - TOL:
                    mine.add(j)
            conflicts[i] = mine

        best = []
        visits = [0]
        stopped = [False]

        def compatible(i, chosen):
            return all(all_c[i]['net'] == all_c[j]['net'] or
                       (all_c[i]['_top'].distance(all_c[j]['_top']) >= self.clearance - TOL and
                        all_c[i]['_via'].distance(all_c[j]['_via']) >= self.clearance - TOL)
                       for j in chosen)

        def solve(pending, chosen):
            nonlocal best
            visits[0] += 1
            if visits[0] >= visits_cap or (deadline is not None and
                                           time.monotonic() > deadline):
                stopped[0] = True
                return
            selected = {all_c[i]['pad_label'] for i in chosen}
            if required.issubset(selected) and len(chosen) > len(best):
                best = chosen[:]
            if len(best) == len(groups):
                return
            pending = {k: v for k, v in pending.items() if v}
            if not required.issubset(selected | pending.keys()):
                return
            if len(chosen) + len(pending) <= len(best):
                return
            key = min(pending, key=lambda k: (k not in required, len(pending[k]), k))
            rest = {k: v for k, v in pending.items() if k != key}

            def impact(i):
                return sum(len(conflicts[i].intersection(v)) for v in rest.values())

            for i in sorted(pending[key], key=lambda i: (impact(i), all_c[i]['length'])):
                if not compatible(i, chosen):
                    continue
                solve({k: [j for j in v if j not in conflicts[i]] for k, v in rest.items()},
                      chosen + [i])
                if stopped[0] or len(best) == len(groups):
                    return
            if key not in required:
                solve(rest, chosen)

        solve(dict(groups), [])
        self.search_exhausted = not stopped[0] or len(best) == len(groups)
        return [all_c[i] for i in best]


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def plan(board_path, config):
    planner = Planner(board_path, config)
    pads, partial = planner.target_pins()
    candidates = planner.build(pads)
    assignment = planner.assign(candidates)
    data = {
        'schema_version': 1,
        'source': str(board_path),
        'source_sha256': _digest(board_path),
        'pads_planned': sum(len(g) for g in pads.values()),
        'partially_routed_nets': sorted(partial),
        'planned_nets': sorted(pads),
        'candidates_per_pin': {label: [{'net': c['net'], 'pad': c['pad'], 'part': c['part'],
                                        'layer': c['layer'], 'path': c['path'],
                                        'length_mm': round(c['length'], 4)}
                                       for c in value]
                               for label, value in sorted(candidates.items())},
        'assigned': [{'pad_label': c['pad_label'], 'net': c['net'], 'part': c['part'],
                      'layer': c['layer'], 'path': c['path']} for c in assignment],
        'unescaped': sorted(label for label in sorted(candidates)
                            if label not in {c['pad_label'] for c in assignment}),
        'rejected_by_pin': {label: dict(reasons)
                            for label, reasons in sorted(planner.rejected_by_pin.items())},
        'search_exhausted': planner.search_exhausted,
    }
    return planner, assignment, data


def seed_wires(assignment, trace):
    """Canonical inserted segment rows: (net, layer, start, end, width)."""
    rows = []
    for c in assignment:
        for a, z in zip(c['path'], c['path'][1:]):
            rows.append(dict(net=c['net'], layer=c['layer'],
                             start=(round(a[0], 4), round(a[1], 4)),
                             end=(round(z[0], 4), round(z[1], 4)), width=trace))
    return rows


def seed_board(board_path, config, assignment, output):
    """Write the seeded board COPY: the assigned tracks and vias appended.

    The referee re-reads the copy: the original copper multiset must come
    back untouched, every inserted row must survive the parse exactly, and
    each inserted escape must re-prove legal against the board as seeded.
    Returns (seeded rows, None), or (None, the reason the referee refused).
    """
    from ..verify.copper import read_copper as _read
    text = Path(board_path).read_text(encoding='utf-8')
    rows = seed_wires(assignment, float(config['trace_mm']))
    inserts = []
    for row in rows:
        inserts.append('(segment (start %s %s) (end %s %s) (width %s)'
                       ' (layer "%s") (net "%s"))\n'
                       % (row['start'][0], row['start'][1], row['end'][0],
                          row['end'][1], row['width'], row['layer'], row['net']))
    for c in assignment:
        x, y = (round(c['path'][-1][0], 4), round(c['path'][-1][1], 4))
        span = config['via']['layers']
        inserts.append('(via (at %s %s) (size %s) (drill %s)'
                       ' (layers "%s" "%s") (net "%s"))\n'
                       % (x, y, config['via']['diameter_mm'],
                          config['via']['drill_mm'], span[0], span[1], c['net']))
    body = text if not inserts else \
        text.rstrip()[:-1] + '\n' + ''.join(inserts) + ')\n'
    output.write_text(body, encoding='utf-8', newline='\n')

    original = read_copper(board_path)
    final = _read(output)
    # the reader projects a VIA once per span layer (its measured
    # projection law): the seeded canonical rows follow, one per span layer
    span = tuple(config['via']['layers'])
    seeded = _canon([dict(kind=WIRE, net=r['net'], layer=r['layer'],
                          width=r['width'], start=r['start'], end=r['end'])
                     for r in rows]
                    + [dict(kind=VIA, net=c['net'],
                            x=c['path'][-1][0], y=c['path'][-1][1],
                            size=float(config['via']['diameter_mm']),
                            drill=float(config['via']['drill_mm']),
                            layers=span)
                        for c in assignment])
    seeded += [row for row in seeded if row[0] == VIA]
    remaining = list(_canon(final))
    for row in seeded:
        if row not in remaining:
            return None, 'an inserted escape did not read back: %s' % (row[1:3],)
        remaining.remove(row)
    if remaining != _canon(original):
        return None, 'seeded copy changed retained copper'
    final_planner = Planner(output, config, rules_board=board_path)
    for c in assignment:
        x, y = c['path'][-1]
        end = Point(x, y)
        via = end.buffer(final_planner.via_half, quad_segs=24)
        track = LineString([(a[0], a[1]) for a in c['path']]).buffer(
            final_planner.trace_half, quad_segs=12)
        labels = final_planner.candidate_legal(c, unary_union([track, via]), end, c['net'])
        if labels:
            return None, 'seeded escape no longer legal: %s %s' % (c['pad_label'], labels)
        if any(not final_planner.free(via, layer, c['net'])
               for layer in final_planner.layers):
            return None, 'seeded via copper clearance: %s' % c['pad_label']
        if not final_planner.free(track, c['layer'], c['net']):
            return None, 'seeded track copper clearance: %s' % c['pad_label']
    if final_planner.reserved:
        seeded_layers = {r['layer'] for r in rows} | \
            {c['layer'] for c in assignment}
        if seeded_layers & final_planner.reserved:
            return None, 'seeded copper enters a reserved layer: %s' % \
                sorted(seeded_layers & final_planner.reserved)
    return rows, None


def _canon(objects):
    rows = []
    for o in objects:
        if o['kind'] == WIRE:
            rows.append((o['kind'], o['net'], o['layer'], round(o['width'], 4),
                         round(o['start'][0], 4), round(o['start'][1], 4),
                         round(o['end'][0], 4), round(o['end'][1], 4)))
        elif o['kind'] == VIA:
            rows.append((o['kind'], o['net'], round(o['size'] or 0, 4),
                         round(o['x'], 4), round(o['y'], 4),
                         round(o['drill'] or 0, 4), tuple(o['layers'])[:2]))
        elif o['kind'] == PAD:
            rows.append((o['kind'], o['net'], o['reference'], o['name'],
                         o['layer'], round(o['x'], 4), round(o['y'], 4)))
        else:
            rows.append((o['kind'], o['net'], o['layer'],
                         tuple((round(p[0], 4), round(p[1], 4)) for p in o['points'][:3])))
    return sorted(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--source', type=Path, required=True,
                    help='KiCad board to plan from')
    ap.add_argument('--config', type=Path, required=True,
                    help='per-board planning config JSON')
    ap.add_argument('--output', type=Path, required=True,
                    help='report basename; with --apply also the seeded board copy')
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args(argv)
    config = load_config(args.config)
    planner, assignment, data = plan(args.source, config)
    if args.apply:
        seeded, error = seed_board(args.source, config, assignment, args.output)
        if error:
            raise ValueError(error)
        data['board_sha256'] = hashlib.sha256(args.output.read_bytes()).hexdigest()
        data['applied'] = True
    args.output.with_suffix('.plan.json').write_text(
        json.dumps(data, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: data[k] for k in ('pads_planned', 'partially_routed_nets',
                                            'unescaped')}, indent=2))
    print('Assigned %d of %d pins; search %s; report: %s'
          % (len(data['assigned']), len(data['candidates_per_pin']),
             'exhausted' if data['search_exhausted'] else 'stopped at visit budget',
             args.output.with_suffix('.plan.json')))
    return 5 if data['unescaped'] else 0


if __name__ == '__main__':
    raise SystemExit(main())

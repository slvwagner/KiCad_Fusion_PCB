"""Worker for the board side of the autorouter bridge.

Runs under KiCad's bundled python (``env.kicad_python()``), spawned by
``boards.py`` -- the host interpreter never imports pcbnew, matching how the
rest of the package reaches the engine through subprocesses.

Usage: ``worker.py <op> [--result PATH] args...``; the result JSON goes to PATH
(a file, not stdout: pcbnew prints SWIG teardown noise at interpreter exit, and
anything on stdout interleaves with it).  Failures write the message to stderr
and exit 3, so the caller can raise it rather than read a partial result.
"""

import collections
import json
import sys
from pathlib import Path


def _census(board):
    count = collections.Counter(t.GetClass() for t in board.GetTracks())
    return {'tracks': count.get('PCB_TRACK', 0), 'vias': count.get('PCB_VIA', 0)}


def op_stats(args):
    """Board census: what the export would hand the router."""
    import pcbnew
    board = pcbnew.LoadBoard(args[0])
    board.BuildConnectivity()
    return {
        'footprints': len(list(board.GetFootprints())),
        'pads': sum(len(list(fp.Pads())) for fp in board.GetFootprints()),
        'zones': len(list(board.Zones())),
        **_census(board),
        'unconnected': board.GetConnectivity().GetUnconnectedCount(False),
        'netted_pads': sum(1 for fp in board.GetFootprints() for pad in fp.Pads()
                           if pad.GetNetCode() > 0),
        'copper_mm_by_layer': _copper_by_layer(board),
    }


def _copper_by_layer(board):
    length = collections.Counter()
    for track in board.GetTracks():
        if track.GetClass() == 'PCB_TRACK':
            length[track.GetLayerName()] += track.GetLength() / 1e6
    return dict(length)


def op_export(args):
    import pcbnew
    board = pcbnew.LoadBoard(args[0])
    if not pcbnew.ExportSpecctraDSN(board, args[1]):
        raise SystemExit3(f'ExportSpecctraDSN refused {args[0]}')
    return {'wrote': args[1]}


def op_import(args):
    """Import a session, refill, save -- or fail before anything is written."""
    import pcbnew
    board_path, ses_path, out = args
    import time
    board = pcbnew.LoadBoard(board_path)
    before = _census(board)
    started = time.perf_counter()
    if not pcbnew.ImportSpecctraSES(board, ses_path):
        raise SystemExit3(
            f'ImportSpecctraSES refused {ses_path}; the board was not saved '
            f'and the previous stage stays the input')
    after = _census(board)
    imported = time.perf_counter()
    # Refill a *reloaded* board, never the one the session was imported into:
    # on a six-layer board the in-memory fill after ImportSpecctraSES sat idle
    # for 50 minutes (0.7 CPU s, a wait, not work), while saving, reloading
    # and filling the same copper took 4.9 s (measured 2026-11-19).
    board.Save(out)
    board = _load(out)
    board.BuildConnectivity()
    if not pcbnew.ZONE_FILLER(board).Fill(board.Zones()):
        raise SystemExit3('zone refill failed after import; the board was not '
                          'saved')
    filled = time.perf_counter()
    board.Save(out)
    return {'before': before, 'after': after,
            'zones': len(list(board.Zones())), 'out': out,
            'seconds': {'import': round(imported - started, 1),
                        'refill': round(filled - imported, 1)}}


def op_import_only(args):
    """Import a session and save it -- no refill.  A diagnostic step: on a
    six-layer board the full import sat idle for 50 minutes (0.7 CPU s), and
    splitting import from refill says which one waits."""
    import pcbnew
    import time
    board_path, ses_path, out = args
    board = pcbnew.LoadBoard(board_path)
    started = time.perf_counter()
    if not pcbnew.ImportSpecctraSES(board, ses_path):
        raise SystemExit3('ImportSpecctraSES refused ' + ses_path)
    imported = time.perf_counter()
    board.Save(out)
    return {'after': _census(board), 'seconds': {'import': round(imported - started, 1)}}


def _load(path, attempts=3):
    import pcbnew
    import time
    board = None
    for _ in range(attempts):
        board = pcbnew.LoadBoard(path)
        if board is not None:
            return board
        # Windows can hand a freshly-written file to a scanner before us;
        # a None here is not yet proof the board is bad.
        time.sleep(0.4)
    # KiCad also pops an assert dialog on some init failures; report on
    # stderr and exit 3 so the caller raises instead of tracing None.
    raise SystemExit3(f'LoadBoard returned nothing for {path} '
                      f'after {attempts} attempts')


def op_unconnected(args):
    board = _load(args[0])
    board.BuildConnectivity()
    return {'unconnected': board.GetConnectivity().GetUnconnectedCount(False)}


def op_verify(args):
    """Refill, rebuild, measure, and DRC one candidate -- in place.

    The honest acceptance probe: pours are refilled *after* connectivity is
    rebuilt (a fill computed from stale connectivity lies about joins, and a
    "kept" route measured against it is decoration).  The board is saved
    refilled so the next candidate builds on truth, and the DRC count comes
    from the engine itself, not the raster that drew the copper.
    """
    import pcbnew
    import tempfile, os
    board_path = args[0]
    board = _load(board_path)
    board.BuildConnectivity()
    if not pcbnew.ZONE_FILLER(board).Fill(board.Zones()):
        raise SystemExit3(f'refill failed for {board_path}')
    board.Save(board_path)
    count = board.GetConnectivity().GetUnconnectedCount(False)
    # No WriteDRCReport here: DRC in the editor's scripting process pops an
    # assert dialog headless -- the board is judged by kicad-cli (gate.run_drc)
    # on the refilled file instead.
    return {'unconnected': count, 'refilled': True}


def op_clusters(args):
    import pcbnew
    board = pcbnew.LoadBoard(args[0])
    board.BuildConnectivity()
    conn = board.GetConnectivity()

    pads_by_net = collections.defaultdict(list)
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if pad.GetNetCode() > 0:
                pads_by_net[str(pad.GetNetname())].append(pad)

    want_members = len(args) > 1 and args[1] == 'members'
    label = lambda p: '%s.%s' % (p.GetParentFootprint().GetReference(), p.GetNumber())
    pad_keys = {p.m_Uuid.AsString(): p for pads in pads_by_net.values() for p in pads}
    out, members = {}, {}
    for net, pads in pads_by_net.items():
        if len(pads) < 2:
            out[net] = 1 if pads else 0
            members[net] = [[label(p)] for p in pads]
            continue
        seen, count = set(), 0
        members[net] = []
        for pad in pads:
            key = pad.m_Uuid.AsString()
            if key in seen:
                continue
            count += 1
            group = [label(pad)]
            members[net].append(group)
            stack = [pad]
            seen.add(key)
            while stack:
                item = stack.pop()
                neighbours = list(conn.GetConnectedItems(item))
                try:
                    neighbours += list(conn.GetConnectedPads(item))
                except TypeError:
                    pass
                for other in neighbours:
                    other_key = other.m_Uuid.AsString()
                    if other_key not in seen:
                        seen.add(other_key)
                        stack.append(other)
                        if other_key in pad_keys:
                            group.append(label(pad_keys[other_key]))
        out[net] = count
    if want_members:
        return {'clusters': out, 'members': members}
    return {'clusters': out}


def op_strip_copper(args):
    """Remove routed copper (and, unless kept, copper pours); keep pads,
    keepouts and board art.

    Tracks and vias are the *answer* a routing pass must produce, so a bare
    trial starts by deleting them.  Rule areas (keepouts) are constraints, not
    copper, and stay.  ``keep-pours`` keeps the pour *definitions* -- the pour
    plan, which precedes any route manifest (``docs/findings.md``: rebuild
    the pour before routing) -- with their stale fills dropped, so only a
    refill against rebuilt connectivity can claim a join.

    This op reports only what it removed, counted from its snapshot.  The
    state of the saved board is *measured* by the caller in a fresh process
    (``boards.strip_copper``): the engine cannot reload a board after a save
    in one process, and its emptied containers stop being iterable.
    """
    board_path, out, mode = args
    if mode not in ('all', 'keep-pours'):
        raise SystemExit3('strip-copper mode must be all or keep-pours: ' + mode)
    board = _load(board_path)
    before = _census(board)
    before['zones'] = len(list(board.Zones()))
    # Delete from a snapshot, counted *before* deleting: a deleted item's
    # wrapper is a dangling shell, and ``Remove`` calls the GUI-dependent
    # IsActionRunning() (skills/kicad-pcb/references/native-board-editing.md:
    # "Delete, do not Remove").  Do not re-read the emptied containers either:
    # once the last item is gone their SWIG wrapper stops being iterable.
    doomed_tracks = list(board.GetTracks())
    removed_tracks = sum(1 for t in doomed_tracks if t.GetClass() == 'PCB_TRACK')
    removed_vias = sum(1 for t in doomed_tracks if t.GetClass() == 'PCB_VIA')
    for item in doomed_tracks:
        board.Delete(item)
    removed_zones = kept_rule_areas = kept_pours = 0
    for zone in list(board.Zones()):
        if hasattr(zone, 'GetIsRuleArea') and zone.GetIsRuleArea():
            kept_rule_areas += 1
            continue
        if mode == 'keep-pours':
            zone.UnFill()
            kept_pours += 1
            continue
        board.Delete(zone)
        removed_zones += 1
    board.Save(out)
    return {
        'mode': mode,
        'before': before,
        'removed_tracks': removed_tracks,
        'removed_vias': removed_vias,
        'removed_zones': removed_zones,
        'kept_pours': kept_pours,
        'kept_rule_areas': kept_rule_areas,
        'out': out,
    }


def op_clean_dangling(args):
    """Remove the named uuids' tracks/vias and save; one round by design."""
    import pcbnew
    board_path, out, uuids_path = args
    uuids = set(json.loads(Path(uuids_path).read_text(encoding='utf-8')))
    board = pcbnew.LoadBoard(board_path)
    doomed = [t for t in board.GetTracks() if t.m_Uuid.AsString() in uuids]
    vias = sum(1 for t in doomed if t.GetClass() == 'PCB_VIA')
    removed = len(doomed)
    for item in doomed:
        board.Delete(item)       # Delete, not Remove (native-board-editing.md)
    board.Save(out)
    return {'removed': removed, 'removed_vias': vias, 'out': out}


def op_delete_rule_areas(args):
    """Delete the named rule areas -- on the board and inside footprints -- and save.

    Which rule areas go is the host's decision (``boards.dedupe_rule_areas``
    names exact duplicates); this op only deletes what it is told to, and only
    rule areas.  A named uuid that is not on the board, or that turns out to be
    a copper pour, stops the op before anything is written: a list that does not
    match the board was computed for a different one.
    """
    board_path, out, uuids_path = args
    uuids = set(json.loads(Path(uuids_path).read_text(encoding='utf-8')))
    board = _load(board_path)
    found = [(board, zone) for zone in list(board.Zones())
             if zone.m_Uuid.AsString() in uuids]
    for footprint in board.GetFootprints():
        found += [(footprint, zone) for zone in list(footprint.Zones())
                  if zone.m_Uuid.AsString() in uuids]
    seen = {zone.m_Uuid.AsString() for _, zone in found}
    if seen != uuids:
        raise SystemExit3('no rule area on the board for: %s' % sorted(uuids - seen))
    pours = sorted(zone.m_Uuid.AsString() for _, zone in found if not zone.GetIsRuleArea())
    if pours:
        raise SystemExit3('refusing to delete copper pours as rule areas: %s' % pours)
    removed = sorted(seen)
    for container, zone in found:
        container.Delete(zone)   # Delete, not Remove (native-board-editing.md)
    board.Save(out)
    return {'removed': removed, 'out': out}


def op_widen(args):
    """Widen tracks below their floor.  floors_by_net / floor_nm precomputed
    on the host (it owns the refusal policy); the worker only widens UP."""
    import pcbnew
    board_path, out, plan_path = args
    plan = json.loads(Path(plan_path).read_text(encoding='utf-8'))
    floor_nm = plan.get('floor_nm')
    floors = {name: int(width) for name, width in
              (plan.get('floor_by_net') or {}).items()}
    board = pcbnew.LoadBoard(board_path)
    changed, length_mm = 0, 0.0
    widths_found = set()
    for track in board.GetTracks():
        if track.GetClass() != 'PCB_TRACK':
            continue
        floor = floor_nm if floor_nm is not None else \
            floors.get(str(track.GetNetname()), 0)
        if track.GetWidth() < floor:
            widths_found.add(track.GetWidth() / 1e6)
            length_mm += track.GetLength() / 1e6
            track.SetWidth(int(floor))
            changed += 1
    board.Save(out)
    return {'widened': changed, 'length_mm': length_mm,
            'widths_found': sorted(widths_found), 'out': out}


def op_netclass_widths(args):
    """net name -> netclass track width (nm), from the board's own classes."""
    import pcbnew
    board = pcbnew.LoadBoard(args[0])
    widths = {}
    missing = []
    for netinfo in board.GetNetInfo():
        name = str(netinfo.GetNetname())
        if not name:
            continue
        netclass = netinfo.GetNetClass()
        width = int(netclass.GetTrackWidth()) if netclass is not None else 0
        if width:
            widths[name] = width
        else:
            missing.append(name)
    return {'floor_by_net': widths, 'missing': sorted(set(missing))}


class SystemExit3(Exception):
    """Message-carrying failure; translated to exit 3 in main."""


SITES_PER_ISLAND = 4


def op_contact_via_sites(args):
    """Contact-via sites per fill island of one net, best first, on the refilled board.

    A via whose land lies wholly inside an island's fill on one copper layer
    and inside the same net's fill on the other joins the two by contact --
    no track, so no corridor to collide (``docs/findings.md``: a fenced
    same-net fill island is repaired by one contact via).  The fills already
    keep their clearance from foreign copper and the board edge, so a land
    inside both fills inherits those; the drill is checked here against every
    other hole (``hole_to_hole``).  Sites are sampled on a grid; the margin
    is how far the land could grow and stay inside both fills.  Up to
    ``SITES_PER_ISLAND`` sites per island, best margin first and at least a
    via pitch apart: the engine can still refuse the best one (measured: the
    only proposed site joined the island but left a starved thermal, so the
    gate refused it and the island stayed open).  Read-only.
    """
    import math
    import pcbnew
    board_path, net, via_d, drill, hole_to_hole = args
    via_r = float(via_d) * 5e5
    drill_r = float(drill) * 5e5
    gap = float(hole_to_hole) * 1e6
    board = _load(board_path)
    board.BuildConnectivity()
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    board.BuildConnectivity()
    fills = {}
    for zone in board.Zones():
        if zone.GetNetname() != net or (hasattr(zone, 'GetIsRuleArea') and zone.GetIsRuleArea()):
            continue
        for layer in zone.GetLayerSet().CuStack():
            fills.setdefault(layer, []).append(zone.GetFilledPolysList(layer))
    holes = [(p.GetPosition(), max(p.GetDrillSize().x, p.GetDrillSize().y) / 2)
             for fp in board.GetFootprints() for p in fp.Pads() if p.GetDrillSize().x > 0]
    holes += [(t.GetPosition(), t.GetDrillValue() / 2)
              for t in board.GetTracks() if t.GetClass() == 'PCB_VIA']
    ring = [(math.cos(k * math.pi / 8), math.sin(k * math.pi / 8)) for k in range(16)]

    def inside(polys, x, y, r):
        pts = [pcbnew.VECTOR2I(int(x), int(y))] + \
              [pcbnew.VECTOR2I(int(x + r * c), int(y + r * s)) for c, s in ring]
        return any(all(poly.Contains(p) for p in pts) for poly in polys)

    sites = []
    for layer, island_sets in fills.items():
        others = [o for other, polys in fills.items() if other != layer for o in polys]
        if not others:
            continue
        # The largest island on a layer is its main plane: it needs no stitch
        # to itself, and sampling it is most of the cost (measured: the site
        # search outran 15 minutes on a 505-zone six-layer board).
        areas = [(polys.Outline(i).Area(), zi, i) for zi, polys in enumerate(island_sets)
                 for i in range(polys.OutlineCount())]
        main = max(areas)[1:] if areas else None
        for zi, polys in enumerate(island_sets):
            for index in range(polys.OutlineCount()):
                if (zi, index) == main:
                    continue
                outline = polys.Outline(index)
                island = pcbnew.SHAPE_POLY_SET(); island.AddOutline(outline)
                for h in range(polys.HoleCount(index)):
                    island.AddHole(polys.Hole(index, h))
                box = outline.BBox()
                area = outline.Area() / 1e12
                step = int(max(1e5, math.sqrt(max(area, 1)) * 1e6 / 60))
                found = []
                for x in range(int(box.GetLeft()), int(box.GetRight()), step):
                    for y in range(int(box.GetTop()), int(box.GetBottom()), step):
                        if not inside([island], x, y, via_r) or not inside(others, x, y, via_r):
                            continue
                        if any(math.hypot(x - c.x, y - c.y) - r - drill_r < gap for c, r in holes):
                            continue
                        margin = 0
                        while margin < 2e6 and inside([island], x, y, via_r + margin + 5e4) \
                                and inside(others, x, y, via_r + margin + 5e4):
                            margin += 5e4
                        found.append((margin, x, y))
                chosen = []
                for margin, x, y in sorted(found, key=lambda f: -f[0]):
                    if all(math.hypot(x - cx, y - cy) >= 2 * via_r + gap for _m, cx, cy in chosen):
                        chosen.append((margin, x, y))
                    if len(chosen) >= SITES_PER_ISLAND:
                        break
                for rank, (margin, x, y) in enumerate(chosen):
                    sites.append({'layer': board.GetLayerName(layer), 'island': index,
                                  'area_mm2': round(area, 2), 'x': x / 1e6, 'y': y / 1e6,
                                  'margin_mm': margin / 1e6, 'rank': rank})
                if not chosen:
                    sites.append({'layer': board.GetLayerName(layer), 'island': index,
                                  'area_mm2': round(area, 2), 'x': None, 'y': None,
                                  'margin_mm': None})
    return {'net': net, 'sites': sites}


def op_delete_nets(args):
    """Delete every track and via of the named nets and save to ``out``.

    The rip-up half of a rip-and-reroute move; pads, pours and every other
    net stay.  Counted before deleting (a deleted wrapper is a dangling shell).
    """
    board_path, out, nets_json = args
    nets = set(json.loads(nets_json))
    board = _load(board_path)
    doomed = [t for t in board.GetTracks() if str(t.GetNetname()) in nets]
    counts = collections.Counter(str(t.GetNetname()) for t in doomed)
    for item in doomed:
        board.Delete(item)
    board.Save(out)
    return {'out': out, 'deleted': dict(counts)}


def op_add_via(args):
    """Add one through via of ``net`` at (x, y) mm and save to ``out``."""
    import pcbnew
    board_path, out, net, x, y, via_d, drill = args
    board = _load(board_path)
    item = board.FindNet(net)
    if item is None:
        raise SystemExit3('no net named ' + net)
    via = pcbnew.PCB_VIA(board)
    via.SetPosition(pcbnew.VECTOR2I(int(float(x) * 1e6), int(float(y) * 1e6)))
    via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    via.SetViaType(pcbnew.VIATYPE_THROUGH)
    via.SetWidth(int(float(via_d) * 1e6))
    via.SetDrill(int(float(drill) * 1e6))
    via.SetNet(item)
    board.Add(via)
    board.Save(out)
    return {'out': out, 'via': [float(x), float(y)], 'net': net}


def _crossings(a, b, ring):
    """Parameters t in (0, 1) where segment a-b crosses the closed ``ring``."""
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    ts = []
    for i in range(len(ring)):
        (px, py), (qx, qy) = ring[i], ring[(i + 1) % len(ring)]
        ex, ey = qx - px, qy - py
        den = dx * ey - dy * ex
        if den == 0:
            continue                              # parallel: no single crossing
        t = ((px - ax) * ey - (py - ay) * ex) / den
        u = ((px - ax) * dy - (py - ay) * dx) / den
        if 0 < t < 1 and 0 <= u <= 1:
            ts.append(t)
    return ts


def _inside(point, ring):
    """Even-odd point-in-polygon for a closed ``ring`` of (x, y)."""
    x, y = point
    hit = False
    for i in range(len(ring)):
        (px, py), (qx, qy) = ring[i], ring[(i + 1) % len(ring)]
        if (py > y) != (qy > y) and x < px + (y - py) * (qx - px) / (qy - py):
            hit = not hit
    return hit


def clip_segment(a, b, rings, min_length=0.0):
    """The pieces of segment a-b that lie outside every ring, as (start, end).

    Pure geometry (no engine), so the host suite tests it directly.  Pieces
    shorter than ``min_length`` are dropped -- a silk sliver between two pads
    is noise, not an outline."""
    ts = sorted({0.0, 1.0, *[t for ring in rings for t in _crossings(a, b, ring)]})
    at = lambda t: (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
    kept = []
    for t0, t1 in zip(ts, ts[1:]):
        if t1 - t0 <= 0:
            continue
        if any(_inside(at((t0 + t1) / 2), ring) for ring in rings):
            continue
        if kept and kept[-1][1] == t0:
            kept[-1][1] = t1                      # merge touching pieces
        else:
            kept.append([t0, t1])
    length = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** .5
    return [(at(t0), at(t1)) for t0, t1 in kept if (t1 - t0) * length >= min_length]


def op_silk_clear(args):
    """Trim footprint silk off pad mask openings and move Value fields to Fab.

    The plan names the footprints (from the host's DRC report): ``trim_refs``
    get every silk *segment* clipped against each of their pads' mask
    apertures, inflated by the board's silk clearance plus half the stroke;
    ``value_to_fab_refs`` get a visible silk Value field moved to the same
    side's Fab layer (kept, not deleted).  Nothing else is touched; DRC on the
    host is the judge."""
    import pcbnew
    board_path, out, plan_path = args
    plan = json.loads(Path(plan_path).read_text(encoding='utf-8'))
    trim = set(plan.get('trim_refs') or [])
    to_fab = set(plan.get('value_to_fab_refs') or [])
    margin = int(round(float(plan.get('margin_mm', 0.02)) * 1e6))
    min_piece = float(plan.get('min_piece_mm', 0.1)) * 1e6
    board = pcbnew.LoadBoard(board_path)
    silk_clearance = int(board.GetDesignSettings().m_SilkClearance)
    side = {pcbnew.F_SilkS: (pcbnew.F_Cu, pcbnew.F_Mask, pcbnew.F_Fab),
            pcbnew.B_SilkS: (pcbnew.B_Cu, pcbnew.B_Mask, pcbnew.B_Fab)}
    report = {'trimmed_segments': 0, 'removed_segments': 0, 'added_segments': 0,
              'moved_values': [], 'skipped_shapes': 0, 'silk_clearance_mm': silk_clearance / 1e6}
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        if ref in to_fab:
            value = fp.Value()
            if value.GetLayer() in side and value.IsVisible():
                value.SetLayer(side[value.GetLayer()][2])
                report['moved_values'].append(ref)
        if ref not in trim:
            continue
        for item in list(fp.GraphicalItems()):
            if item.GetClass() != 'PCB_SHAPE' or item.GetLayer() not in side:
                continue
            if item.GetShape() != pcbnew.SHAPE_T_SEGMENT:
                report['skipped_shapes'] += 1
                continue
            copper, mask, _ = side[item.GetLayer()]
            grow = silk_clearance + item.GetWidth() // 2 + margin
            rings = []
            for pad in fp.Pads():
                if not pad.IsOnLayer(mask):
                    continue
                try:
                    grow_pad = grow + int(pad.GetSolderMaskExpansion(mask))
                except TypeError:
                    grow_pad = grow + int(pad.GetSolderMaskExpansion())
                poly = pcbnew.SHAPE_POLY_SET()
                pad.TransformShapeToPolygon(poly, copper, max(grow_pad, 0), 5000,
                                            pcbnew.ERROR_OUTSIDE)
                for i in range(poly.OutlineCount()):
                    chain = poly.Outline(i)
                    rings.append([(chain.CPoint(j).x, chain.CPoint(j).y)
                                  for j in range(chain.PointCount())])
            a, b = item.GetStart(), item.GetEnd()
            pieces = clip_segment((a.x, a.y), (b.x, b.y), rings, min_piece)
            if len(pieces) == 1 and pieces[0] == ((a.x, a.y), (b.x, b.y)):
                continue                          # clear of every opening
            report['trimmed_segments'] += 1
            if not pieces:
                fp.Delete(item)
                report['removed_segments'] += 1
                continue
            (sx, sy), (ex, ey) = pieces[0]
            item.SetStart(pcbnew.VECTOR2I(int(round(sx)), int(round(sy))))
            item.SetEnd(pcbnew.VECTOR2I(int(round(ex)), int(round(ey))))
            for (sx, sy), (ex, ey) in pieces[1:]:
                piece = pcbnew.PCB_SHAPE(fp, pcbnew.SHAPE_T_SEGMENT)
                piece.SetLayer(item.GetLayer())
                piece.SetStroke(item.GetStroke())
                piece.SetStart(pcbnew.VECTOR2I(int(round(sx)), int(round(sy))))
                piece.SetEnd(pcbnew.VECTOR2I(int(round(ex)), int(round(ey))))
                fp.Add(piece)
                report['added_segments'] += 1
    board.Save(out)
    report['out'] = out
    report['library_updates'] = _write_back(pcbnew, board, plan.get('libraries') or {},
                                            set(report['moved_values']) | trim)
    return report


def _write_back(pcbnew, board, libraries, edited):
    """Save edited footprints into their project-local library entries.

    A board footprint whose silk changed no longer matches its library copy
    (DRC ``lib_footprint_mismatch``); KiCad's own "update footprint in library"
    is the fix, normalised the same way: unflipped, orientation 0, at the
    origin.  Only libraries the host mapped (project-local, inside the trial
    copy) are written, and an entry shared with a footprint that was not
    edited is refused -- writing it would mismatch that other instance.
    Runs after the board is saved, so normalising mutates nothing that is kept.
    """
    users = collections.defaultdict(list)
    for fp in board.GetFootprints():
        fpid = fp.GetFPID()
        users[(str(fpid.GetLibNickname()), str(fpid.GetLibItemName()))].append(fp)
    done = []
    for (lib, name), fps in sorted(users.items()):
        if not any(fp.GetReference() in edited for fp in fps):
            continue
        entry = {'library': lib, 'footprint': name, 'refs': sorted(fp.GetReference() for fp in fps)}
        if lib not in libraries:
            entry['refused'] = 'library is not project-local'
        elif not all(fp.GetReference() in edited for fp in fps):
            entry['refused'] = 'entry shared with an unedited footprint'
        else:
            fp = fps[0]
            if fp.IsFlipped():
                try:
                    fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM)
                except (AttributeError, TypeError):
                    fp.Flip(fp.GetPosition(), False)
            fp.SetOrientation(pcbnew.EDA_ANGLE(0, pcbnew.DEGREES_T))
            fp.SetPosition(pcbnew.VECTOR2I(0, 0))
            pcbnew.FootprintSave(libraries[lib], fp)
            entry['written'] = True
        done.append(entry)
    return done


def op_pads(args):
    """Every pad as the engine places it: position, orientation, bounding box (mm).

    The ground truth for the repository's own board readers -- measured: both
    readers rotated a pad's offset the y-up way and added the footprint angle
    to a pad angle that already includes it, so every pad of a part at 90 or
    270 degrees sat mirrored, and routes crossed real pads.  Read-only.
    """
    (board_path,) = args
    board = _load(board_path)
    out = []
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            pos, box = pad.GetPosition(), pad.GetBoundingBox()
            out.append({'label': '%s.%s' % (fp.GetReference(), pad.GetNumber()),
                        'x': pos.x / 1e6, 'y': pos.y / 1e6,
                        'degrees': pad.GetOrientationDegrees(),
                        'box': [box.GetLeft() / 1e6, box.GetTop() / 1e6,
                                box.GetRight() / 1e6, box.GetBottom() / 1e6]})
    return {'pads': out}


OPS = {
    'pads': op_pads, 'import-only': lambda args: op_import_only(args),
    'silk-clear': op_silk_clear,
    'contact-via-sites': op_contact_via_sites, 'add-via': op_add_via,
    'delete-nets': op_delete_nets,
    'stats': op_stats, 'export': op_export, 'import': op_import,
    'unconnected': op_unconnected, 'verify': op_verify, 'clusters': op_clusters,
    'clean-dangling': op_clean_dangling, 'widen': op_widen,
    'netclass-widths': op_netclass_widths, 'strip-copper': op_strip_copper,
    'delete-rule-areas': op_delete_rule_areas,
}


def main(argv):
    result_path = None
    args = list(argv)
    if '--result' in args:
        at = args.index('--result')
        result_path = args[at + 1]
        del args[at:at + 2]
    op = OPS[args[0]]
    try:
        result = op(args[1:])
    except SystemExit3 as error:
        print(str(error), file=sys.stderr)
        return 3
    if result_path:
        Path(result_path).write_text(json.dumps(result), encoding='utf-8')
    else:
        print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))

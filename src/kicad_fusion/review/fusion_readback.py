"""Read an owner's returned Fusion design back into the review: one command, no hand-made recipe.

The returned archive is compared with the review's current state and every difference that
this command supports becomes a hash-bound revision, checked and published exactly as a
hand-written one would be:

- **Connections**: every terminal (part, pin) whose net differs from the current KiCad
  netlist becomes a declared terminal move (``schematic_revision``); the native netlist must
  then equal the returned design terminal by terminal.
- **Schematic drawing**: every net whose terminals changed, or whose wires differ from the
  review's own last Fusion export (``fusion_bundle``), is redrawn as the owner drew it: the
  KiCad drawing connected to its pins and labels (wires, labels, junctions) is removed --
  each object pinned by uuid and sha256 -- and the owner's wires, labels and junctions are
  written in the KiCad frame (x, -y).
- **Copper**: when the returned board's tracks, vias or pours differ from the export's, the
  board revision copies the returned copper (``emit.fusion_routing_return``, replacing the
  previous routing; copper on unmapped layers is a finding).
- **Native libraries**: a native template is composed from all returned designs under
  ``intake/`` (``compose_template``, ``emit.fusion_native_template``): the newest return is the
  base, and every part it holds only in the exporter's generated library takes its native
  identity (managed library, Fusion standard library) from the newest earlier return that has
  one. The export is bound to that template (``refresh_native_library``: library binding
  registry, generated library named as the standalone one), so the owner's parts stay in his
  libraries without a manual swap; the ``.flbr`` beside the returned file (or ``--library``)
  becomes the managed library -- several beside it, none named, is refused. The ground-truth revision stores these inputs (``ir.design_truth``).
- **Placement locks**: a part locked or unlocked in Fusion is locked or unlocked on the KiCad
  board (``board_revision`` ``locks``); the export writes KiCad locks back as ``locked="yes"``.
- **Pads from the owner's library**: where a native package's pads differ from the KiCad
  footprint, the board revision rewrites those pads from the package (``emit.native_pad_sync``,
  frame measured per part); DRC then reports what the corrected footprint collides with.
- **Checks and publication**: board checks bound to the review (fiducials, holes) are run
  again on the new board with their recorded rules; then the revision is published.

Not supported, refused with the reason: connection or drawing changes in a schematic of more
than one sheet (one sheet is written), values or attributes changed without a library swap,
connections removed, parts added or removed, board placements moved,
schematic symbols moved (the owner's wires would not land on the KiCad pins), outline changed
(``fusion_return`` / ``board_revision`` placements are the tools for those).

``--refresh-copper`` copies the returned copper again although it equals the export's -- for a
converter fix, never for an owner change (it replaces copper edited in KiCad since).

    python -m kicad_fusion.review.fusion_readback --root ROOT --design RETURNED.f3z [--publish] [--id NAME]
        [--library MANAGED.flbr] [--refresh-copper]

Exit codes: 0 published (or nothing to do), 5 published with findings in the copper
transfer, 6 done but the return's ancestry is not verified (no export id to compare,
``review.fusion_ancestry``), 2 refused or failed (nothing published; a stale return is refused).
"""
import argparse
from collections import defaultdict
import contextlib
import hashlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

from .. import env
from ..emit.fusion import FusionArchive
from ..emit.linked_import import _run
from ..ir.sexpr import children, child, dumps, parse, value, footprint_reference
from . import build as delivery
from .schematic_revision import pin_map, point, sha

UNROUTED = '19'


def _pin(name):
    return re.sub(r'^P\$?(?=\d)', '', name or '')


def _short(net):
    return net.rsplit('/', 1)[-1] if net.startswith('/') else net


def native_model(design):
    """Terminals, per-net drawing (KiCad frame) and copper signature of a Fusion archive."""
    with FusionArchive(design) as archive:
        sch = ET.fromstring(archive.schematic_bytes())
        brd = ET.fromstring(archive.board_bytes())
    terminals, drawing = {}, {}
    for net in sch.iter('net'):
        name = net.get('name')
        geo = drawing.setdefault(name, dict(wires=set(), labels=[], junctions=set()))
        for ref in net.iter('pinref'):
            terminals[(ref.get('part'), _pin(ref.get('pin')))] = name
        for w in net.iter('wire'):
            a = point((float(w.get('x1')), -float(w.get('y1'))))
            b = point((float(w.get('x2')), -float(w.get('y2'))))
            geo['wires'].add(tuple(sorted((a, b))))
        for l in net.iter('label'):
            geo['labels'].append(point((float(l.get('x')), -float(l.get('y')))))
        for j in net.iter('junction'):
            geo['junctions'].add(point((float(j.get('x')), -float(j.get('y')))))
    board = brd.find('drawing/board')
    copper = defaultdict(list)
    r = lambda v: round(float(v), 3)
    for s in board.find('signals'):
        for c in s:
            if c.tag == 'wire' and c.get('layer') != UNROUTED:
                ends = tuple(sorted(((r(c.get('x1')), r(c.get('y1'))), (r(c.get('x2')), r(c.get('y2'))))))
                copper[s.get('name')].append(('wire', c.get('layer'), r(c.get('width')), ends, r(c.get('curve') or 0)))
            elif c.tag == 'via':
                # diameter and extent too: a changed via size or span compared equal before (GT1)
                copper[s.get('name')].append(('via', r(c.get('x')), r(c.get('y')), r(c.get('drill')),
                                              r(c.get('diameter') or 0), c.get('extent') or ''))
            elif c.tag in ('polygon', 'polygonpour'):
                ring = c.find('polygonoutlineobjects') if c.tag == 'polygonpour' else c
                pts = tuple((r(v.get('x')), r(v.get('y'))) for v in (ring.findall('vertex') if ring is not None else []))
                settings = tuple(c.get(k) or '' for k in ('width', 'isolate', 'thermalwidth', 'rank', 'orphans', 'thermals'))
                copper[s.get('name')].append(('pour', c.get('layer'), tuple(sorted(pts)), settings))
    copper = {k: sorted(v) for k, v in copper.items()}
    elements = {e.get('name'): (e.get('x'), e.get('y'), e.get('rot') or 'R0', e.get('package'))
                for e in board.find('elements')}
    outline = sorted(tuple(sorted(((e.get('x1'), e.get('y1')), (e.get('x2'), e.get('y2')))))
                     for e in board.find('plain') if e.get('layer') == '20' and e.tag == 'wire')
    symbols = {(i.get('part'), i.get('gate')): (round(float(i.get('x')), 3), round(float(i.get('y')), 3), i.get('rot') or 'R0')
               for i in sch.iter('instance')}
    # what a part states beyond its connections: value, attributes and native identity (GT1)
    def attrs(node):
        return tuple(sorted((a.get('name'), a.get('value') or '') for a in node.findall('attribute')
                            if a.get('name') not in ('NAME', 'VALUE')))
    parts = {q.get('name'): dict(value=q.get('value') or '', attributes=attrs(q),
                                 identity=tuple(q.get(k) or '' for k in ('library', 'library_urn', 'deviceset', 'device')))
             for q in sch.findall('drawing/schematic/parts/part')}
    element_data = {e.get('name'): dict(value=e.get('value') or '', attributes=attrs(e),
                                        identity=tuple(e.get(k) or '' for k in ('library', 'library_urn', 'package')))
                    for e in board.find('elements')}
    return dict(terminals=terminals, drawing=drawing, copper=copper, elements=elements, outline=outline, symbols=symbols,
                parts=parts, element_data=element_data, sheets=len(sch.findall('drawing/schematic/sheets/sheet')))


def unapplied_changes(owner, exported):
    """Differences this read-back has no way to apply, as messages (GT1: every incoming
    difference is applied or refused, never dropped): a removed connection, a changed part or
    board value, and a changed attribute on a part whose native identity stayed the same (an
    identity swap brings its library's attributes and is handled by the native template)."""
    found = []
    removed = sorted(t for t in exported['terminals'] if t not in owner['terminals'] and t[0] in
                     {k[0] for k in owner['terminals']})
    if removed:
        found.append('connections removed: ' + ', '.join('%s.%s' % t for t in removed))
    for kind in ('parts', 'element_data'):
        mine, theirs = owner.get(kind, {}), exported.get(kind, {})
        for name in sorted(set(mine) & set(theirs)):
            a, b = mine[name], theirs[name]
            if a['value'] != b['value']:
                found.append('%s value changed: %s %r -> %r' % ('part' if kind == 'parts' else 'board', name, b['value'], a['value']))
            if a['identity'] == b['identity'] and a['attributes'] != b['attributes']:
                changed = sorted({k for k, _ in set(a['attributes']) ^ set(b['attributes'])})
                found.append('%s attributes changed: %s (%s)' % ('part' if kind == 'parts' else 'board', name, ', '.join(changed)))
    return found


def kicad_terminals(schematic, workdir):
    out = Path(workdir) / 'current-netlist.xml'
    _run([env.kicad_cli(), 'sch', 'export', 'netlist', '--format', 'kicadxml', '-o', out, schematic],
         Path(workdir) / 'current-netlist.log')
    xml = ET.fromstring(out.read_bytes())
    return {(n2.get('ref'), n2.get('pin')): n.get('name').replace('{slash}', '/')
            for n in xml.findall('nets/net') for n2 in n.findall('node')}


def sheet_groups(tree, pins):
    """Connected drawing groups of a sheet: wires, labels and junctions with the points they touch."""
    def on(p, a, b):
        return (abs((b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])) < 1e-7 and
                all(min(a[k], b[k])-1e-7 <= p[k] <= max(a[k], b[k])+1e-7 for k in (0, 1)))
    items = []
    for w in children(tree, 'wire'):
        a, b = (point(x[1:]) for x in children(child(w, 'pts'), 'xy'))
        items.append(('wire', w, (a, b)))
    for tag in ('label', 'junction'):
        for n in children(tree, tag):
            items.append((tag, n, (point(child(n, 'at')[1:]),)))
    parent = list(range(len(items)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]; i = parent[i]
        return i
    def touch(i, j):
        (ti, _, gi), (tj, _, gj) = items[i], items[j]
        if ti == 'wire' and tj == 'wire':
            return any(on(p, *gj) for p in gi) or any(on(p, *gi) for p in gj)
        if ti == 'wire':
            return on(gj[0], *gi)
        if tj == 'wire':
            return on(gi[0], *gj)
        return gi[0] == gj[0]
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if find(i) != find(j) and touch(i, j):
                parent[find(i)] = find(j)
    groups = defaultdict(lambda: dict(nodes=[], terminals=set(), labels=set()))
    for i, (tag, node, geo) in enumerate(items):
        g = groups[find(i)]
        g['nodes'].append(node)
        if tag == 'label':
            g['labels'].add(str(node[1]).strip('"'))
        for term, pin in pins.items():
            if (tag == 'wire' and on(pin['at'], *geo)) or (tag != 'wire' and pin['at'] == geo[0]):
                g['terminals'].add(tuple(term.split('.', 1)))
    return list(groups.values())


def plan(root, design, name):
    root = Path(root).resolve()
    cfg = json.loads((root / 'review-source.json').read_bytes())
    previous_plan = json.loads(delivery.require_record(root, cfg['inputs']['schematic_revision_plan']).read_bytes())
    schematic = delivery.require_record(root, cfg['inputs']['schematic'])
    project = schematic.parent
    sheet = project / previous_plan['sheet']
    bundle = delivery.require_record(root, cfg['inputs']['fusion_bundle'])
    # a return made from an older export would undo newer accepted work: refused (GT2)
    from .fusion_ancestry import check as check_ancestry
    from ..roundtrip.workflow import documents
    ancestry = check_ancestry(documents(design), documents(bundle))
    owner, exported = native_model(design), native_model(bundle)
    if owner['elements'].keys() != exported['elements'].keys() and \
            {k for k in owner['elements'] if not k.startswith('U$') and not k.isdigit()} != \
            {k for k in exported['elements'] if not k.startswith('U$') and not k.isdigit()}:
        raise ValueError('Parts added or removed in the returned board; not supported by this read-back')
    moved = sorted(k for k in set(owner['elements']) & set(exported['elements'])
                   if owner['elements'][k][:3] != exported['elements'][k][:3])
    if moved:
        raise ValueError('Placements moved (%s); not supported by this read-back' % ', '.join(moved))
    shifted = sorted('%s' % k[0] for k in set(owner['symbols']) & set(exported['symbols'])
                     if owner['symbols'][k] != exported['symbols'][k])
    if shifted:
        raise ValueError('Schematic symbols moved or rotated (%s); the drawing cannot be read back onto the '
                         'KiCad sheet -- this read-back supports wiring and copper changes only' % ', '.join(shifted))
    if owner['outline'] != exported['outline'] and set(owner['outline']) != set(exported['outline']):
        raise ValueError('Board outline changed; not supported by this read-back')
    unapplied = unapplied_changes(owner, exported)
    if unapplied:
        raise ValueError('The returned design has changes this read-back cannot apply; nothing was applied: '
                         + '; '.join(unapplied))
    work = root / 'revisions' / name
    work.mkdir(parents=True, exist_ok=False)
    current = kicad_terminals(schematic, work)
    prefix = next((n.rsplit('/', 1)[0] + '/' for n in current.values() if n.startswith('/')), '')
    names = {_short(n): n for n in current.values()}
    moves = []
    for term, net in sorted(owner['terminals'].items()):
        if term not in current:
            continue
        if _short(current[term]) != net:
            moves.append({'reference': term[0], 'pin': term[1], 'from': current[term],
                          'to': names.get(net, prefix + net)})
    changed_terms = {(m['reference'], m['pin']) for m in moves}
    redraw = {net for term, net in owner['terminals'].items() if term in changed_terms}
    redraw |= {net for net, geo in owner['drawing'].items()
               if geo['wires'] != exported['drawing'].get(net, {}).get('wires', set())}
    redraw = {n for n in redraw if owner['drawing'].get(n, {}).get('wires')}
    if (moves or redraw) and max(owner.get('sheets', 1), exported.get('sheets', 1)) > 1:
        # the drawing is collected across every Fusion sheet but written onto one KiCad sheet
        # (``previous_plan['sheet']``); there is no general multi-sheet update yet (GT7)
        raise ValueError('The returned schematic has %d sheets; connection and drawing changes are read back onto '
                         'one sheet only, so a multi-sheet return is refused -- nothing was applied'
                         % max(owner.get('sheets', 1), exported.get('sheets', 1)))
    old_names = {_short(current[t]) for t in changed_terms}
    tree = parse(sheet.read_text(encoding='utf-8'))
    pins = pin_map(tree, {t[0] for t in current})
    involved = {t for t, n in owner['terminals'].items() if n in redraw} | changed_terms
    removals = []
    for g in sheet_groups(tree, pins):
        if g['terminals'] & involved or g['labels'] & (redraw | old_names):
            for node in g['nodes']:
                removals.append(dict(uuid=str(value(node, 'uuid')), sha256=hashlib.sha256(dumps(node).encode()).hexdigest(),
                                     action='remove', was=str(node[0])))
    paths, labels, junctions = [], [], []
    for net in sorted(redraw):
        geo = owner['drawing'][net]
        paths += [[list(a), list(b)] for a, b in sorted(geo['wires'])]
        xs = [p[0] for w in geo['wires'] for p in w]
        mid = (min(xs) + max(xs)) / 2 if xs else 0
        labels += [dict(net=net, at=list(p), angle=0, justify='right bottom' if p[0] > mid else 'left bottom')
                   for p in geo['labels']]
        junctions += [list(p) for p in sorted(geo['junctions'])]
    copper_changed = owner['copper'] != exported['copper']
    return dict(cfg=cfg, root=root, work=work, sheet=sheet, previous_plan=previous_plan, moves=moves, redraw=sorted(redraw), ancestry=ancestry,
                removals=removals, paths=paths, labels=labels, junctions=junctions, copper_changed=copper_changed)


def sole_library(design):
    """The managed library (``.flbr``) beside a returned design: the only one, or ``None``.
    Several are refused -- the newest by file time is not an identity (LIB-4); name one with
    ``--library``."""
    beside = sorted(Path(design).parent.glob('*.flbr'))
    if len(beside) > 1:
        raise ValueError('Several managed libraries beside the returned design (%s); name one with --library'
                         % ', '.join(p.name for p in beside))
    return beside[0] if beside else None


def native_library_current(root, design, library=None):
    """True when the export is already bound to a template composed from this returned design."""
    cfg = json.loads((root / 'review-source.json').read_bytes())
    config = json.loads(delivery.require_record(root, cfg['inputs']['fusion_export_config']).read_bytes())
    same_template = config.get('template_source_sha256') == sha(design) and bool(config.get('library_binding_registry'))
    same_library = library is None or config.get('models3d_library', {}).get('sha256') == sha(library)
    return same_template and same_library


def compose_template(root, design):
    """The native template for this return: newest return as base, earlier returns supplying the
    native identity of every part the base holds only in the exporter's generated library
    (``emit.fusion_native_template``). Written under fusion/returns/; returns (path, documents, taken)."""
    from ..emit.fusion import repack
    from ..emit.fusion_native_template import compose
    from ..roundtrip.workflow import documents
    # sorted by path, not by file time: a part whose earlier returns disagree is refused in
    # ``compose`` rather than decided by which file happens to be newer (LIB-4)
    earlier = sorted(q for q in (root / 'intake').rglob('*.f3z') if q.resolve() != design.resolve())
    sources = [documents(design)]
    for q in earlier:
        try:
            sources.append(documents(q))
        except (ValueError, OSError, KeyError):
            continue
    native, taken, skipped = compose(sources)
    # a skipped restoration is a part kept as it now is; it travels with the taken list
    taken = [dict(row, restored=True) for row in taken] + [dict(row, restored=False) for row in skipped]
    folder = root / 'fusion' / 'returns'; folder.mkdir(parents=True, exist_ok=True)
    template = folder / ('template-' + sha(design)[:12] + '.f3z')
    if template.exists():
        template.unlink()
    repack(design, template, schematic=ET.tostring(native['sch'], encoding='utf-8', xml_declaration=True),
           board=ET.tostring(native['brd'], encoding='utf-8', xml_declaration=True))
    return template, native, taken


def native_pad_changes(root, cfg, native):
    """Pads of the current KiCad board that differ from the owner's native packages."""
    from ..emit.fusion_bindings import native_name
    from ..emit.native_pad_sync import plan as pad_plan
    from ..roundtrip.workflow import documents
    tree = parse(delivery.require_record(root, cfg['inputs']['board']).read_text(encoding='utf-8'))
    names = {e.get('name') for e in native['brd'].findall('drawing/board/elements/element')}
    aliases = {}
    for fp in children(tree, 'footprint'):
        ref = footprint_reference(fp)
        n = native_name(ref, names)
        if n and n != ref:
            aliases[ref] = n
    reference = documents(delivery.require_record(root, cfg['inputs']['fusion_bundle']))
    return pad_plan(tree, native, reference, aliases)


def lock_changes(root, cfg, native):
    """Placement locks the owner set or removed in Fusion: {KiCad reference: locked} where they differ."""
    from ..emit.fusion_bindings import native_name
    tree = parse(delivery.require_record(root, cfg['inputs']['board']).read_text(encoding='utf-8'))
    elements = {e.get('name'): e for e in native['brd'].findall('drawing/board/elements/element')}
    changes = {}
    for fp in children(tree, 'footprint'):
        ref = footprint_reference(fp)
        name = native_name(ref, elements)
        if name is None:
            continue
        kicad = 'locked' in fp[1:] or str(value(fp, 'locked', 'no')) == 'yes'
        fusion = elements[name].get('locked') == 'yes'
        if kicad != fusion:
            changes[ref] = fusion
    return changes


def refresh_native_library(root, design, template, native, taken, project_schematic, library=None):
    """Make the owner's returned design the export template and bind its native libraries.

    The owner's Fusion design carries his library identities (a managed library such as the
    board maker's, with its 3D packages). Exporting from an older template re-embeds those
    parts as generated ``CurrentDesign`` parts and the owner loses them. So after every
    read-back: the returned archive becomes ``template``, a ``library_binding_registry`` is
    captured from it against the project being published (``emit.fusion_bindings.capture``),
    ``standalone_library`` names the generated library, and a managed ``.flbr`` given (or
    lying beside the returned archive) becomes ``models3d_library``. The export config and its
    record in review-source.json are rewritten; nothing else is."""
    from ..emit.fusion_bindings import capture
    cfg_path = root / 'review-source.json'; cfg = json.loads(cfg_path.read_bytes())
    record = cfg['inputs']['fusion_export_config']; config_path = delivery.require_record(root, record)
    config = json.loads(config_path.read_bytes())
    registry = capture(project_schematic, native)
    reg_path = template.parent / ('bindings-' + sha(design)[:12] + '.json')
    reg_path.write_text(json.dumps(registry, indent=2) + chr(10), encoding='utf-8')
    rec = lambda path: dict(path=path.relative_to(root).as_posix(), sha256=sha(path))
    config['template'] = rec(template); config['library_binding_registry'] = rec(reg_path)
    config['template_source_sha256'] = sha(design)
    names = [l.get('name') for l in native['sch'].findall('drawing/schematic/libraries/library')]
    if len(names) > 1 and 'CurrentDesign' in names:
        config['standalone_library'] = 'CurrentDesign'
    if library is None:
        library = sole_library(design)
    if library is not None:
        config['models3d_library'] = rec(Path(library))
    config_path.write_text(json.dumps(config, indent=1) + chr(10), encoding='utf-8')
    cfg['inputs']['fusion_export_config'] = rec(config_path)
    cfg_path.write_text(json.dumps(cfg, indent=2) + chr(10), encoding='utf-8')
    return dict(template=config['template'], native_identities_from_earlier_returns=taken,
                library_binding_registry=config['library_binding_registry'],
                models3d_library=config.get('models3d_library'), standalone_library=config.get('standalone_library'),
                native_references=sum(1 for v in registry['symbols'].values() if v['native_reference']))


def run(root, design, name=None, publish=False, library=None, refresh_copper=False):
    from . import schematic_revision, board_revision
    root = Path(root).resolve(); design = Path(design).resolve()
    design.relative_to(root)
    if library is not None:
        library = Path(library).resolve(); library.relative_to(root)
    digest = sha(design)
    name = name or 'fr-' + digest[:10]
    p = plan(root, design, name)
    library_stale = not native_library_current(root, design, library)
    template, native, taken = compose_template(root, design)
    pads = native_pad_changes(root, json.loads((root / 'review-source.json').read_bytes()), native)
    locks = lock_changes(root, json.loads((root / 'review-source.json').read_bytes()), native)
    if refresh_copper:
        # The converter changed (not the owner's file): carry the returned copper over again.
        p['copper_changed'] = True
    if not p['moves'] and not p['redraw'] and not p['copper_changed'] and not library_stale and not pads and not locks:
        return dict(changed=False, reason='the returned design equals the current review', ancestry=p['ancestry'])
    rel = design.relative_to(root).as_posix()
    recipe = dict(id=name, review_title='Fusion read-back %s' % design.name,
                  source=dict(path='review-source.json', sha256=sha(root / 'review-source.json')),
                  expected_version=env.kicad_version(), sheet=p['previous_plan']['sheet'], sheet_sha256=sha(p['sheet']),
                  objects=p['removals'], parts=[], terminal_moves=p['moves'], net_prefix='',
                  connector_contract={}, labels=p['labels'], paths=p['paths'], junctions=p['junctions'], prune=True,
                  engineering=dict(decision='Owner Fusion return read back automatically',
                                   source='%s sha256 %s' % (rel, digest),
                                   change='%d terminal move(s); nets redrawn as drawn in Fusion: %s; copper %s'
                                          % (len(p['moves']), ', '.join(p['redraw']) or 'none',
                                             'replaced from the returned board' if p['copper_changed'] else 'unchanged'),
                                   not_verified='Fusion refill and rules; manufacturing'))
    plans = root / 'spec' / 'revisions'; plans.mkdir(parents=True, exist_ok=True)
    recipe_path = plans / (name + '.json')
    recipe_path.write_text(json.dumps(recipe, indent=2), encoding='utf-8')
    built = p['work'] / 'schematic'
    schematic_revision.build(root, recipe_path, built.relative_to(root))
    report = dict(id=name, design=dict(path=rel, sha256=digest), terminal_moves=len(p['moves']),
                  redrawn_nets=p['redraw'], copper_changed=p['copper_changed'], native_pad_changes=pads, lock_changes=locks,
                  ancestry=p['ancestry'])
    if p['moves'] or p['copper_changed'] or pads or locks:
        cfg = json.loads((root / 'review-source.json').read_bytes())
        layers = json.loads(delivery.require_record(root, cfg['inputs']['fusion_export_config']).read_bytes())['return_policy']['layers']
        board_plan = dict(id=name + '-board', placements={}, net_renames={}, removals=[],
                          engineering=dict(decision='Owner Fusion return read back automatically', change='pad nets from the read-back schematic'
                                           + ('; copper replaced from the returned board' if p['copper_changed'] else ''),
                                           not_verified='Fusion refill and rules'))
        if p['copper_changed']:
            board_plan['routing_from'] = dict(design=rel, sha256=digest, layers=layers, replace_existing=True)
        if locks:
            board_plan['locks'] = locks
            board_plan['engineering']['change'] += '; placement locks as set in Fusion: ' + ', '.join('%s %s' % (r, 'locked' if v else 'unlocked') for r, v in sorted(locks.items()))
        if pads:
            board_plan['native_pads'] = dict(template=dict(path=template.relative_to(root).as_posix(), sha256=sha(template)), changes=pads)
            board_plan['engineering']['change'] += '; %d pad(s) follow the native library package' % len(pads)
        board_plan_path = plans / (name + '-board.json')
        board_plan_path.write_text(json.dumps(board_plan, indent=2), encoding='utf-8')
        board_out = (p['work'] / 'board').relative_to(root)
        report['board'] = board_revision.build(root, built.relative_to(root), board_plan_path, board_out)
        recipe['board_from_revision'] = board_out.as_posix()
        recipe['rebind_evidence'] = rerun_board_checks(root, cfg, root / board_out, name)
        recipe_path.write_text(json.dumps(recipe, indent=2), encoding='utf-8')
        routing = root / board_out / 'routing-return.json'
        if routing.exists():
            report['copper_findings'] = json.loads(routing.read_bytes())['findings']
    if publish:
        # The binding registry must describe the project that is published: build it once,
        # capture against it, rebind the export config, then build the publication from the
        # rebound review (the recipe's source pin moves with it).
        trial = p['work'] / 'trial'
        schematic_revision.build(root, recipe_path, trial.relative_to(root))
        sch = next((trial / 'project').glob('*.kicad_sch'))
        # the rebinding rewrites the review source and the export config before the final build;
        # if anything after it fails, both are put back byte for byte, so the source never runs
        # ahead of the published review (GT4)
        with restored_on_failure(root):
            report['native_library'] = refresh_native_library(root, design, template, native, taken, sch, library)
            recipe['source'] = dict(path='review-source.json', sha256=sha(root / 'review-source.json'))
            recipe_path.write_text(json.dumps(recipe, indent=2), encoding='utf-8')
            out = p['work'] / 'published'
            schematic_revision.build(root, recipe_path, out.relative_to(root))
            report['publication'] = schematic_revision.publish(root, out.relative_to(root))
    save = p['work'] / 'readback-report.json'
    save.write_text(json.dumps(report, indent=2, default=str), encoding='utf-8')
    return report


@contextlib.contextmanager
def restored_on_failure(root):
    """Keep the bytes of ``review-source.json`` and the Fusion export config it names; restore
    both if the block raises (the export config is found through the source as it was)."""
    root = Path(root)
    source = root / 'review-source.json'
    before = source.read_bytes()
    cfg = json.loads(before)
    kept = {source: before}
    record = cfg.get('inputs', {}).get('fusion_export_config')
    if record:
        config = delivery.require_record(root, record)
        kept[config] = config.read_bytes()
    try:
        yield
    except BaseException:
        for path, data in kept.items():
            path.write_bytes(data)
        raise


def rerun_board_checks(root, cfg, board_dir, name):
    """Run the bound fiducial and hole checks again on the new board with their recorded inputs."""
    from ..verify import fiducials, holes
    board = next((board_dir / 'project').glob('*.kicad_pcb'))
    out = root / 'evidence' / ('board-checks-' + name); out.mkdir(parents=True, exist_ok=True)
    bound = {}
    # Each check exits 0, 5 or 6 by its own contract; what counts here is the report it wrote.
    if 'fiducial_check' in cfg['inputs']:
        prior = json.loads(delivery.require_record(root, cfg['inputs']['fiducial_check']).read_bytes())
        rules = out / 'fiducial-rules.json'; rules.write_text(json.dumps(prior['inputs']['rules'], indent=1), encoding='utf-8')
        if fiducials.main(['check', str(board), '--rules', str(rules), '--out', str(out / 'fiducials.json')]) == 2:
            raise ValueError('The fiducial check failed as a tool on the new board')
        bound['fiducial_check'] = (out / 'fiducials.json').relative_to(root).as_posix()
    if 'holes_check' in cfg['inputs']:
        if holes.main([str(board), '--out', str(out / 'holes.json')]) == 2:
            raise ValueError('The holes check failed as a tool on the new board')
        bound['holes_check'] = (out / 'holes.json').relative_to(root).as_posix()
    for rel in bound.values():
        if not (root / rel).exists():
            raise ValueError('Board check wrote no report: ' + rel)
    return bound


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--root', required=True); ap.add_argument('--design', required=True)
    ap.add_argument('--id'); ap.add_argument('--publish', action='store_true')
    ap.add_argument('--refresh-copper', action='store_true', help='copy the returned copper again even if it is unchanged (after a converter fix)')
    ap.add_argument('--library', help='a managed Fusion library (.flbr) to bind; default: the only one beside the design')
    a = ap.parse_args(argv)
    try:
        report = run(a.root, a.design, a.id, a.publish, a.library, a.refresh_copper)
        print(json.dumps(report, indent=2, default=str))
        if report.get('copper_findings'):
            return 5
        return 6 if (report.get('ancestry') or {}).get('status') == 'not_verified' else 0
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())

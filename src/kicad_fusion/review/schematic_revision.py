"""Apply an explicit, hash-bound schematic revision to an isolated project copy.

The JSON recipe declares every removed drawing object, changed property, added
library part and intended terminal move. Existing PCB geometry and electrical
rules remain byte-identical: this is the schematic review stage, and the report
explicitly leaves PCB implementation and physical qualification not_verified.
KiCad exports both netlists; complete terminal multisets must equal the declared
revision. The source Fusion drawing remains baseline evidence, never a claimed
equivalent of an electrically revised KiCad schematic.
"""
import argparse
from collections import Counter
import copy
import csv
import hashlib
import json
from pathlib import Path
import uuid

from .. import env
from ..emit import kicad_sch
from ..emit.linked_import import _run
from ..ir.sexpr import Node, Q, child, children, dumps, parse, value
from ..libs.symbol_index import SymbolIndex
from ..synth.quantize import symbol_transform, direction_transform
from ..verify.parity import parse_netlist
from . import build as delivery
from .playground import copy_electronics, project_entrypoints


#: Saved files a read-back revision applies; any other changed file blocks it (GT3).
READBACK_APPLIED_SUFFIXES = ('.kicad_sch', '.kicad_pcb', '.kicad_pro')

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')


def props(node):
    return {str(p[1]): str(p[2]) for p in children(node, 'property')}


def uid(seed, *parts):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, ':'.join(map(str, ('schematic-revision', seed, *parts)))))


def point(p):
    return tuple(round(float(v), 6) for v in p[:2])


def terminal_multiset(path):
    """Retain open-terminal identities without depending on engine-generated net names."""
    return Counter((None if n.net.startswith('unconnected-(') else n.net, n.ref, n.pin)
                   for n, count in parse_netlist(path).nodes.items() for _ in range(count))


def expected_terminals(before, recipe):
    removed = set(recipe.get('removed_parts', []))
    result = Counter({k: v for k, v in before.items() if k[1] not in removed})
    if removed - {k[1] for k in before}:
        raise ValueError('Removed part absent from baseline: '+', '.join(sorted(removed - {k[1] for k in before})))
    for move in recipe['terminal_moves']:
        old = (move.get('from'), move['reference'], str(move['pin']))
        if move.get('new'):
            # a pin added to the symbol by this revision: it must not exist in the baseline
            if any(r == move['reference'] and p == str(move['pin']) for _, r, p in result):
                raise ValueError('Declared new terminal exists in baseline: '+str(old[1:]))
            result[(move['to'], move['reference'], str(move['pin']))] += 1
            continue
        if result[old] != 1:
            raise ValueError('Terminal move does not match baseline: '+str(old))
        result[old] -= 1
        if not result[old]: del result[old]
        result[(move['to'], move['reference'], str(move['pin']))] += 1
    for entry in recipe['parts']:
        for pin, net in entry['nets'].items():
            result[(recipe['net_prefix']+net if net is not None else None,
                    entry['ref'], str(pin))] += 1
    renamed = Counter()
    for (net, ref, pin), count in result.items():
        renamed[(recipe.get('net_renames', {}).get(net, net), ref, pin)] += count
    return renamed


def replace_power_labels(tree, recipe, project, index):
    """Replace selected local labels with native power symbols; net scope is explicit."""
    hashes = {}
    library_path = project/'RevisionParts.kicad_sym'
    library = parse(library_path.read_text(encoding='utf-8'))
    context = child(child(children(tree, 'symbol')[0], 'instances'), 'project')
    instance_path = str(child(context, 'path')[1])
    references = {props(s).get('Reference') for s in children(tree, 'symbol')}
    ordinal = 90000
    for net, spec in recipe.get('power_symbols', {}).items():
        # Imported supply annotations may already draw this net's symbol.
        # Retain those instances and remove redundant labels on their physical
        # wire component, rather than placing another glyph over them.
        existing_refs = {props(s).get('Reference') for s in children(tree, 'symbol')
                         if props(s).get('Value') == net}
        existing_pins = pin_map(tree, existing_refs)
        segments = [tuple(point(p[1:]) for p in children(child(w, 'pts'), 'xy'))
                    for w in children(tree, 'wire')]
        occupied = {p['at'] for p in existing_pins.values()}
        def connected_to_existing(at):
            reached = {at}
            pending = segments.copy()
            while True:
                joined = []
                for a, b in pending:
                    if any(abs((b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])) < 1e-7
                           and all(min(a[k], b[k])-1e-7 <= p[k] <= max(a[k], b[k])+1e-7 for k in (0, 1))
                           for p in reached):
                        joined.append((a,b)); reached.update((a,b))
                if reached & occupied: return True
                if not joined: return False
                for segment in joined: pending.remove(segment)
        definition = index.get(spec['symbol'])
        if definition is None or not definition.power or len(definition.pins) != 1:
            raise ValueError('Label replacement requires a single-pin power symbol')
        pin = definition.pins[0]
        if pin.at[:2] != (0, 0):
            raise ValueError('Power symbol must connect at its origin')
        source = index.library_names()[definition.library]; hashes[str(source)] = sha(source)
        name = spec['symbol'].replace(':', '_'); lib_id = 'RevisionParts:'+name
        embedded = kicad_sch.sheet_symbol(definition); embedded[1] = Q(lib_id)
        for body in children(embedded, 'symbol'):
            body[1] = Q(name+'_'+str(body[1]).rsplit('_', 2)[1]+'_'+str(body[1]).rsplit('_', 2)[2])
        child(tree, 'lib_symbols').append(embedded)
        portable = copy.deepcopy(embedded); portable[1] = Q(name); library.append(portable)
        # Imported supply artwork was deliberately passive during conversion.
        # Promote that existing one-pin annotation to a native power symbol
        # before removing its explicit net label, preserving its pin identity.
        converted = {}
        for instance in children(tree, 'symbol'):
            if props(instance).get('Reference') not in existing_refs: continue
            old_id = str(value(instance, 'lib_id'))
            if old_id not in converted:
                old = next(s for s in children(child(tree, 'lib_symbols'), 'symbol') if str(s[1]) == old_id)
                old_pins = [p for body in children(old, 'symbol') for p in children(body, 'pin')]
                if len(old_pins) != 1: raise ValueError('Existing supply annotation must have one pin')
                upgraded = copy.deepcopy(embedded)
                new_pin = next(p for body in children(upgraded, 'symbol') for p in children(body, 'pin'))
                child(new_pin, 'number')[1] = Q(str(value(old_pins[0], 'number')))
                new_name = 'Supply_'+old_id.replace(':', '_')
                new_id = 'RevisionParts:'+new_name
                upgraded[1] = Q(new_id)
                if child(upgraded, 'power') is None: upgraded.insert(2, Node(['power']))
                for body in children(upgraded, 'symbol'):
                    body[1] = Q(new_name+'_'+'_'.join(str(body[1]).rsplit('_', 2)[1:]))
                child(tree, 'lib_symbols').append(upgraded)
                portable = copy.deepcopy(upgraded); portable[1] = Q(new_name); library.append(portable)
                converted[old_id] = new_id
            child(instance, 'lib_id')[1] = Q(converted[old_id])
            ref = props(instance)['Reference']
            anchors = [p['at'] for key,p in existing_pins.items() if key.rsplit('.',1)[0] == ref]
            if len(anchors) != 1: raise ValueError('Supply needs one preserved pin anchor')
            x,y = anchors[0]
            child(instance,'at')[1:] = [kicad_sch.mm(x),kicad_sch.mm(y),'0']
            for field in children(instance,'property'):
                if field[1] not in ('Reference','Value'): continue
                hide=field[1]=='Reference' or not spec.get('show_value',False)
                field[:]=[v for v in field if not(isinstance(v,Node) and v[0] in ('at','effects'))]
                field.extend([Node(['at',kicad_sch.mm(x),kicad_sch.mm(y-5.08),'0']),kicad_sch._effects(hidden=hide)])
        for label in list(children(tree, 'label')):
            if str(label[1]) != net: continue
            at = point(child(label, 'at')[1:])
            if connected_to_existing(at):
                tree.remove(label)
                continue
            identity = str(value(label, 'uuid'))
            ordinal += 1
            ref = '#PWR'+str(ordinal)
            if ref in references: raise ValueError('Power-symbol reference already exists')
            references.add(ref)
            symbol = kicad_sch._symbol_instance(dict(ref=ref, at=at, lib_id=lib_id,
                value=net, pin_numbers=[pin.number]), str(context[1]), 'unused')
            child(symbol, 'uuid')[1] = Q(uid(recipe['id'], 'power', identity))
            child(child(child(symbol, 'instances'), 'project'), 'path')[1] = Q(instance_path)
            child(symbol, 'in_bom')[1] = 'no'; child(symbol, 'on_board')[1] = 'no'
            for field in children(symbol, 'property'):
                if field[1] == 'Reference' or (field[1] == 'Value' and not spec.get('show_value', False)):
                    child(field, 'effects').append(Node(['hide', 'yes']))
            tree.remove(label); tree.append(symbol)
            occupied.add(at)
    library_path.write_text(dumps(library)+'\n', encoding='utf-8')
    return hashes


def audit_power_symbols(tree, recipe):
    """One graphical power-symbol convention per net, without duplicate anchors."""
    definitions={str(n[1]):n for n in children(child(tree,'lib_symbols'),'symbol')}
    report={}
    for net in recipe.get('power_symbols',{}):
        signatures=set();anchors=[];refs=[]
        for instance in children(tree,'symbol'):
            if props(instance).get('Value')!=net: continue
            definition=definitions[str(value(instance,'lib_id'))]
            artwork=[]
            for body in children(definition,'symbol'):
                for item in body[1:]:
                    if not isinstance(item,Node): continue
                    item=copy.deepcopy(item)
                    if isinstance(item,Node) and item[0]=='pin':
                        item[:]=[v for v in item if not(isinstance(v,Node) and v[0] in ('number','name'))]
                    artwork.append(dumps(item) if isinstance(item,Node) else str(item))
            signatures.add(tuple(sorted(artwork)))
            anchors.append(point(child(instance,'at')[1:]));refs.append(props(instance)['Reference'])
        labels=[l for l in children(tree,'label') if str(l[1])==net]
        if len(signatures)>1 or len(set(anchors))!=len(anchors) or labels:
            raise ValueError('Inconsistent or duplicate power symbols for net '+net+
                ': variants='+str(len(signatures))+', duplicate anchors='+str([a for a in anchors if anchors.count(a)>1])+', labels='+str(len(labels)))
        report[net]=dict(references=refs,graphical_variants=len(signatures),duplicate_anchors=0,plain_labels=0)
    return report


def prune_dangling(tree):
    """Prune wires that end in nothing, labels that touch nothing and junctions with fewer than
    three connections, until nothing changes; return what was pruned."""
    def on_segment(p, a, b):
        return (abs((b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])) < 1e-7 and
                all(min(a[k], b[k])-1e-7 <= p[k] <= max(a[k], b[k])+1e-7 for k in (0, 1)))
    # Pin landings of remaining parts. A mirrored part has no verified transform, so every
    # point within its pin reach (whichever way it is flipped) counts as anchored: that can
    # only keep a wire, never remove one; the netlist comparison is the final arbiter.
    plain, reach = set(), []
    definitions = {str(n[1]): n for n in children(child(tree, 'lib_symbols'), 'symbol')}
    for s in children(tree, 'symbol'):
        ref = props(s).get('Reference')
        if child(s, 'mirror') is None and len(child(s, 'at')) <= 4:
            plain.add(ref); continue
        lib = definitions[str(value(s, 'lib_id'))]
        r = max([max(abs(float(child(q, 'at')[1])), abs(float(child(q, 'at')[2])))
                 for b in children(lib, 'symbol') for q in children(b, 'pin')] or [0])
        reach.append((float(child(s, 'at')[1]), float(child(s, 'at')[2]), r + 1e-6))
    pinned = {v['at'] for v in pin_map(tree, plain).values()}
    class Anchors:
        def __contains__(self, p):
            return p in pinned or any(abs(p[0]-x) <= r and abs(p[1]-y) <= r for x, y, r in reach)
    anchors = Anchors()
    pruned = Counter()
    while True:
        wires = [(w, tuple(point(x[1:]) for x in children(child(w, 'pts'), 'xy'))) for w in children(tree, 'wire')]
        labels = {point(child(n, 'at')[1:]) for tag in ('label', 'global_label', 'hierarchical_label') for n in children(tree, tag)}
        changed = False
        for w, (a, b) in wires:
            for end in (a, b):
                touches = end in anchors or end in labels or any(
                    other is not w and on_segment(end, *seg) for other, seg in wires)
                if not touches:
                    tree.remove(w); pruned['wire'] += 1; changed = True; break
            if changed: break
        if changed: continue
        segments = [seg for _, seg in wires]
        for tag in ('label', 'global_label'):
            for n in list(children(tree, tag)):
                at = point(child(n, 'at')[1:])
                if at not in anchors and not any(on_segment(at, *seg) for seg in segments):
                    tree.remove(n); pruned[tag] += 1; changed = True
        for j in list(children(tree, 'junction')):
            at = point(child(j, 'at')[1:])
            hits = sum(1 if at in seg else 2 for seg in segments if on_segment(at, *seg)) + (at in anchors)
            if hits < 3:
                tree.remove(j); pruned['junction'] += 1; changed = True
        if not changed: break
    return dict(pruned)


def cut_pin_wires(tree, recipe):
    """Remove every wire that ends on one of the named pins (``cut_pin_wires``: ["J1.3", ...]).

    For rewiring a connector: the pin is then connected again by the recipe's labels, and the
    drawing left without an end is pruned (``prune``). A named pin with no wire is refused,
    so a stale recipe cannot pass silently."""
    wanted = list(recipe.get('cut_pin_wires', []))
    if not wanted: return 0
    pins = pin_map(tree, {p.split('.', 1)[0] for p in wanted})
    cut = 0
    for name in wanted:
        if name not in pins: raise ValueError('Pin not on the sheet: '+name)
        at = pins[name]['at']
        hits = [w for w in children(tree, 'wire') if at in [point(x[1:]) for x in children(child(w, 'pts'), 'xy')]]
        if not hits: raise ValueError('No wire ends on pin '+name)
        for w in hits: tree.remove(w); cut += 1
    return cut


def remove_parts(tree, recipe):
    """Remove whole parts, each guarded by its symbol's preimage, then the drawing left dangling.

    ``removed_parts`` names the references; ``removed_symbols`` pins every symbol instance
    (uuid + sha256). Afterwards wires that end in nothing, labels that touch nothing and
    junctions with fewer than three connections are pruned until nothing changes; a wire
    that still reaches a remaining pin, label or wire stays. Returns what was pruned."""
    refs = set(recipe.get('removed_parts', []))
    if not refs: return {}
    pins = pin_map(tree, refs)
    gone = []
    for operation in recipe.get('removed_symbols', []):
        found = [n for n in children(tree, 'symbol') if value(n, 'uuid') == operation['uuid']]
        if len(found) != 1: raise ValueError('Symbol absent or duplicated')
        if hashlib.sha256(dumps(found[0]).encode()).hexdigest() != operation['sha256']:
            raise ValueError('Symbol preimage changed')
        gone.append(props(found[0]).get('Reference')); tree.remove(found[0])
    if set(gone) != refs:
        raise ValueError('removed_symbols must cover exactly removed_parts')
    if any(props(s).get('Reference') in refs for s in children(tree, 'symbol')):
        raise ValueError('A removed part still has an unpinned unit on the sheet')
    removed_points = {v['at'] for v in pins.values()}
    for n in list(children(tree, 'no_connect')):
        if point(child(n, 'at')[1:]) in removed_points: tree.remove(n)
    return prune_dangling(tree)


def add_symbol_pin(tree, operation):
    """Add one pin to a sheet's embedded library symbol, guarded by the symbol's full preimage.

    For a footprint pad the symbol never had (an exposed pad, a thermal via): the pin number
    must be new in that symbol, and the symbol's bytes must match the hash the recipe was
    written against."""
    lib = child(tree, 'lib_symbols')
    found = [s for s in children(lib, 'symbol') if str(s[1]) == operation['lib_id']]
    if len(found) != 1: raise ValueError('Library symbol absent or duplicated: '+operation['lib_id'])
    symbol = found[0]
    if hashlib.sha256(dumps(symbol).encode()).hexdigest() != operation['sha256']:
        raise ValueError('Library symbol preimage changed')
    pin = operation['pin']; number = str(pin['number'])
    bodies = [b for b in children(symbol, 'symbol') if str(b[1]) == operation['body']]
    if len(bodies) != 1: raise ValueError('Symbol body absent: '+operation['body'])
    if any(str(value(p, 'number')) == number for b in children(symbol, 'symbol') for p in children(b, 'pin')):
        raise ValueError('Pin number already exists in symbol: '+number)
    if pin.get('type', 'passive') not in ('passive', 'power_in', 'input', 'output', 'bidirectional'):
        raise ValueError('Unsupported pin type')
    x, y, angle = pin['at']
    def text(tag, label):
        return Node([tag, Q(label), Node(['effects', Node(['font', Node(['size', '1.016', '1.016'])])])])
    bodies[0].append(Node(['pin', pin.get('type', 'passive'), 'line',
                           Node(['at', kicad_sch.mm(x), kicad_sch.mm(y), str(int(angle))]),
                           Node(['length', kicad_sch.mm(pin.get('length', 2.54))]),
                           text('name', pin.get('name', number)), text('number', number)]))


def edit_objects(tree, recipe):
    """Explicit UUID/preimage guards prevent cuts from drifting onto another revision."""
    for operation in recipe.get('objects', []):
        if operation['action'] == 'symbol_pin':
            add_symbol_pin(tree, operation)
            continue
        found = [n for n in tree if isinstance(n, Node) and value(n, 'uuid') == operation['uuid']]
        if len(found) != 1: raise ValueError('Drawing object absent or duplicated')
        node = found[0]
        if hashlib.sha256(dumps(node).encode()).hexdigest() != operation['sha256']:
            raise ValueError('Drawing object preimage changed')
        action = operation['action']
        if action == 'remove':
            if node[0] not in ('wire', 'junction', 'label', 'text', 'no_connect'):
                raise ValueError('Only declared drawing objects can be removed')
            tree.remove(node)
        elif action == 'label':
            if node[0] != 'label': raise ValueError('Only plain labels can be renamed')
            node[1] = Q(operation['value'])
        elif action == 'text':
            if node[0] != 'text': raise ValueError('Only sheet notes can be rewritten')
            node[1] = Q(operation['value'])
        elif action == 'property':
            if node[0] != 'symbol': raise ValueError('Property owner is not a symbol')
            field = next((p for p in children(node, 'property') if p[1] == operation['name']), None)
            if field is None: raise ValueError('Property absent')
            field[2] = Q(operation['value'])
        else: raise ValueError('Unsupported drawing operation')


def pin_map(tree, wanted_refs=None):
    """Verified library-to-sheet transform, restricted to unmirrored orthogonal instances."""
    definitions = {str(n[1]): n for n in children(child(tree, 'lib_symbols'), 'symbol')}
    result = {}
    for symbol in children(tree, 'symbol'):
        ref = props(symbol).get('Reference'); at = child(symbol, 'at')
        if wanted_refs is not None and ref not in wanted_refs: continue
        angle = float(at[3]) if len(at) > 3 else 0
        mirror = str(child(symbol, 'mirror')[1]) if child(symbol, 'mirror') is not None else None
        # Only 'mirror y' at 0 degrees is qualified: library x is negated (checked against
        # the wire ends of placed connectors, every pin landing on its wire). Every other
        # mirrored placement is still refused rather than guessed.
        if (mirror is not None and (mirror != 'y' or angle % 360 != 0)) or len(at) > 4:
            raise ValueError('Mirrored symbols require a qualified pin transform')
        flip = -1 if mirror == 'y' else 1
        unit = int(value(symbol, 'unit', 1)); lib = definitions[str(value(symbol, 'lib_id'))]
        for body in children(lib, 'symbol'):
            body_unit, style = map(int, str(body[1]).rsplit('_', 2)[1:])
            if body_unit not in (0, unit) or style not in (0, 1): continue
            for pin in children(body, 'pin'):
                p = child(pin, 'at'); number = str(value(pin, 'number'))
                key = ref+'.'+number
                xy = point(symbol_transform(angle, None, float(at[1]), float(at[2]), flip*float(p[1]), float(p[2])))
                vectors = {0: (-1, 0), 90: (0, -1), 180: (1, 0), 270: (0, 1)}
                # Pin angle is in library coordinates; these vectors point away from its body.
                dx, dy = vectors[int(float(p[3])) % 360]
                out = direction_transform(angle, None, flip*dx, dy)
                if key in result and result[key]['at'] != xy:
                    raise ValueError('Repeated pin has different landings: '+key)
                result[key] = dict(at=xy, out=out)
    return result


def merge_revision_library(library_path, selected):
    """A revision built on an earlier revision extends its library: earlier symbols are kept,
    and a symbol of the same name must be byte-identical, never silently replaced."""
    kept = {}
    if library_path.exists():
        for node in children(parse(library_path.read_text(encoding='utf-8-sig')), 'symbol'):
            kept[str(node[1])] = node
    for name, node in selected.items():
        if name in kept and dumps(kept[name]) != dumps(node):
            raise ValueError('Revision library already holds a different symbol named '+name)
        kept[name] = node
    library = Node(['kicad_symbol_lib', Node(['version', '20241209']), Node(['generator', Q('kfr')]), *kept.values()])
    library_path.write_text(dumps(library)+'\n', encoding='utf-8')
    return sorted(kept)


def add_parts(tree, recipe, project, index):
    """Copy the selected library definitions and footprints into a portable project."""
    if not recipe.get('parts'):
        # nothing to add; the sheet may hold no symbol to take a context from (a root sheet
        # that only references child sheets, as a read-back revision's baseline can be)
        return {}
    seed = recipe['id']; lib = child(tree, 'lib_symbols')
    context = children(tree, 'symbol')[0]
    context_project = child(child(context, 'instances'), 'project')
    project_name = str(context_project[1]); instance_path = str(child(context_project, 'path')[1])
    existing = {(props(s).get('Reference'), int(value(s, 'unit', 1))) for s in children(tree, 'symbol')}
    selected = {}; source_hashes = {}; footprint_library = project/'RevisionFootprints.pretty'
    footprint_library.mkdir(exist_ok=True)
    for part in recipe['parts']:
        ref, unit = part['ref'], int(part.get('unit', 1))
        if (ref, unit) in existing: raise ValueError('Duplicate reference/unit: '+ref)
        existing.add((ref, unit))
        definition = index.get(part['symbol'])
        if definition is None: raise ValueError('Library symbol missing: '+part['symbol'])
        source = index.library_names()[definition.library]; source_hashes[str(source)] = sha(source)
        numbers = {p.number for p in definition.pins if p.unit in (0, unit)}
        if set(part['nets']) != numbers: raise ValueError('Every part pin needs explicit net or NC: '+ref)
        name = part['symbol'].replace(':', '_'); lib_id = 'RevisionParts:'+name
        if name not in selected:
            node = kicad_sch.sheet_symbol(definition); node[1] = Q(lib_id)
            for sub in children(node, 'symbol'):
                sub[1] = Q(name+'_'+str(sub[1]).rsplit('_', 2)[1]+'_'+str(sub[1]).rsplit('_', 2)[2])
            if not any(str(s[1]) == lib_id for s in children(lib, 'symbol')):
                lib.append(node)
            selected[name] = copy.deepcopy(node); selected[name][1] = Q(name)
        footprint = part.get('footprint', '')
        if footprint:
            nick, bare = footprint.split(':', 1)
            directory = next((p for p in env.footprint_libraries() if p.stem == nick), None)
            if directory is None: raise ValueError('Footprint library missing: '+nick)
            source_fp = directory/(bare+'.kicad_mod')
            if not source_fp.is_file(): raise ValueError('Footprint missing: '+footprint)
            source_hashes[str(source_fp)] = sha(source_fp)
            local_name = nick+'_'+bare
            target = footprint_library/(local_name+'.kicad_mod')
            footprint_node = parse(source_fp.read_text(encoding='utf-8-sig')); footprint_node[1] = Q(local_name)
            target.write_text(dumps(footprint_node)+'\n', encoding='utf-8')
            footprint = 'RevisionFootprints:'+local_name
        entry = dict(ref=ref, at=part['at'], angle=part.get('angle', 0), unit=unit,
                     lib_id=lib_id, value=part['value'], footprint=footprint,
                     datasheet=part.get('datasheet', definition.properties.get('Datasheet', '')),
                     description=part.get('description', ''), pin_numbers=sorted(numbers))
        node = kicad_sch._symbol_instance(entry, project_name, 'unused')
        child(node, 'uuid')[1] = Q(uid(seed, 'part', ref, unit))
        path = child(child(child(node, 'instances'), 'project'), 'path'); path[1] = Q(instance_path)
        for p in children(node, 'pin'): child(p, 'uuid')[1] = Q(uid(seed, 'pin', ref, unit, p[1]))
        for p in children(node, 'property'):
            if p[1] in part.get('fields', {}):
                pos = part['fields'][str(p[1])]; a = child(p, 'at'); a[1:3] = list(map(kicad_sch.mm, pos))
            if p[1] in part.get('hide_fields', []):
                effects = child(p, 'effects')
                if child(effects, 'hide') is None: effects.append(Node(['hide', 'yes']))
        if not footprint:
            child(node, 'on_board')[1] = 'no'; child(node, 'in_bom')[1] = 'no'
        for key, val in part.get('metadata', {}).items():
            node.append(kicad_sch._property(key, val, *part['at'], hidden=True))
        tree.append(node)
    merge_revision_library(project/'RevisionParts.kicad_sym', selected)
    for filename, tag, nickname, kind, location in (
            ('sym-lib-table', 'sym_lib_table', 'RevisionParts', 'KiCad', '${KIPRJMOD}/RevisionParts.kicad_sym'),
            ('fp-lib-table', 'fp_lib_table', 'RevisionFootprints', 'KiCad', '${KIPRJMOD}/RevisionFootprints.pretty')):
        path = project/filename
        table = parse(path.read_text(encoding='utf-8-sig')) if path.exists() else Node([tag, Node(['version', '7'])])
        registered = [n for n in children(table, 'lib') if value(n, 'name') == nickname]
        if registered:
            if any(value(n, 'uri') != location for n in registered):
                raise ValueError('Revision library name registered to another location: '+nickname)
            continue
        table.append(Node(['lib', Node(['name', Q(nickname)]), Node(['type', Q(kind)]),
                           Node(['uri', Q(location)]), Node(['options', Q('')]), Node(['descr', Q('')])]))
        path.write_text(dumps(table)+'\n', encoding='utf-8')
    return source_hashes


def draw(tree, recipe):
    wanted = {p['ref'] for p in recipe['parts']} | {p.split('.', 1)[0] for p in recipe.get('pin_connections', {})}
    wanted.update(p.split('.', 1)[0] for path in recipe.get('paths', []) for p in path if isinstance(p, str))
    wanted.update(l['at'].split('.', 1)[0] for l in recipe.get('labels', []) if isinstance(l['at'], str))
    pins = pin_map(tree, wanted); seed = recipe['id']; wires = set()
    def xy(p): return pins[p]['at'] if isinstance(p, str) else point(p)
    def wire(a, b):
        a, b = point(a), point(b)
        if a == b: return
        key = tuple(sorted((a, b)))
        if key in wires: return
        wires.add(key)
        tree.append(Node(['wire', Node(['pts', Node(['xy', *map(kicad_sch.mm, a)]), Node(['xy', *map(kicad_sch.mm, b)])]),
                          Node(['stroke', Node(['width', '0']), Node(['type', 'default'])]),
                          Node(['uuid', Q(uid(seed, 'wire', *key))])]))
    for number, at in enumerate(recipe.get('junctions', [])):
        tree.append(Node(['junction', Node(['at', *map(kicad_sch.mm, point(at))]), Node(['diameter', '0']),
                          Node(['color', '0', '0', '0', '0']), Node(['uuid', Q(uid(seed, 'junction', number))])]))
    handled = set()
    for path in recipe.get('paths', []):
        points = [xy(p) for p in path]
        for a, b in zip(points, points[1:]): wire(a, b)
        handled.update(p for p in path if isinstance(p, str))
    labels = list(recipe.get('labels', []))
    declared = {p['ref']+'.'+pin: net for p in recipe['parts'] for pin, net in p['nets'].items()}
    declared.update(recipe.get('pin_connections', {}))
    labelled = set()
    for terminal, net in declared.items():
        pin = pins[terminal]; a = pin['at']
        if net is None:
            tree.append(Node(['no_connect', Node(['at', *map(kicad_sch.mm, a)]), Node(['uuid', Q(uid(seed, 'nc', terminal))])]))
        elif terminal not in handled:
            out = pin['out']; b = point((a[0]+out[0]*5.08, a[1]+out[1]*5.08))
            wire(a, b)
            if (net, b) not in labelled:
                labels.append(dict(net=net, at=b, angle=0, justify='right bottom' if out[0]<0 else 'left bottom')); labelled.add((net, b))
    for number, label in enumerate(labels):
        a = xy(label['at'])
        tree.append(Node(['label', Q(label['net']), Node(['at', *map(kicad_sch.mm, a), str(label.get('angle', 0))]),
                          kicad_sch._effects(justify=label.get('justify', 'left bottom')), Node(['uuid', Q(uid(seed, 'label', number))])]))
    for number, text in enumerate(recipe.get('notes', [])):
        tree.append(Node(['text', Q(text['text']), Node(['at', *map(kicad_sch.mm, text['at']), '0']),
                          Node(['effects', Node(['font', Node(['size', str(text.get('size', 1.27)), str(text.get('size', 1.27))])]), Node(['justify', 'left'])]),
                          Node(['uuid', Q(uid(seed, 'note', number))])]))
    # Explicit T junctions; crossings without an endpoint remain unconnected.
    segments = []
    for w in children(tree, 'wire'):
        pts = children(child(w, 'pts'), 'xy'); segments.append((point(pts[0][1:]), point(pts[1][1:])))
    existing = {point(child(j, 'at')[1:]) for j in children(tree, 'junction')}
    for p in set(q for segment in segments for q in segment):
        hits = 0
        for a, b in segments:
            if abs((b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])) < 1e-7 and all(min(a[k], b[k])-1e-7 <= p[k] <= max(a[k], b[k])+1e-7 for k in (0, 1)):
                hits += 1 if p in (a, b) else 2
        if hits >= 3 and p not in existing:
            tree.append(Node(['junction', Node(['at', *map(kicad_sch.mm, p)]), Node(['diameter', '0']),
                              Node(['color', '0', '0', '0', '0']), Node(['uuid', Q(uid(seed, 'junction', *p))])]))


def copy_revision_models(source_project, project, source_board, report, baseline_project, pins):
    """Copy models only from recorded bytes; pin source and output through the build.

    Older board revisions can retain models already pinned by the baseline. New
    or changed models require the model revision's per-file manifest.
    """
    from .kicad_package import project_models
    manifest = {}
    for row in report.get('models', {}).get('models', []):
        path = delivery.local(source_project, row['path'])
        key = str(path.resolve())
        if key in manifest and manifest[key] != row['sha256']:
            raise ValueError('Conflicting board revision model hashes: ' + row['path'])
        manifest[key] = row['sha256']
    for rel in project_models(source_project, [source_board]):
        src = delivery.local(source_project, rel)
        dst = delivery.local(project, rel)
        expected = manifest.get(str(src.resolve()))
        if expected is None:
            expected = pins.get(str(delivery.local(baseline_project, rel)))
        if expected is None:
            raise ValueError('Board revision model has no recorded hash: ' + rel)
        if not src.is_file():
            raise ValueError('Board revision names a model it does not carry: ' + rel)
        data = src.read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('Board revision model changed after its report: ' + rel)
        if dst.exists() and sha(dst) != expected:
            raise ValueError('Board revision model differs from the project file: ' + rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        pins[str(src)] = expected
        pins[str(dst)] = expected


def build(root, recipe_path, output):
    root, recipe_path = Path(root).resolve(), Path(recipe_path).resolve()
    recipe = json.loads(recipe_path.read_bytes()); output = delivery.local(root, str(output))
    if output.exists(): raise ValueError('Revision output must be new')
    source = delivery.require_record(root, recipe['source']); cfg = json.loads(source.read_bytes())
    publication_source_sha = sha(root/'review-source.json')
    board = delivery.require_record(root, cfg['inputs']['board'])
    schematic = delivery.require_record(root, cfg['inputs']['schematic'])
    if env.kicad_version() != recipe['expected_version']: raise ValueError('KiCad engine version mismatch')
    output.mkdir(parents=True); project = output/'project'
    copied = copy_electronics(board.parent, project)
    pins = {str(board.parent/name): sha(board.parent/name) for name in copied}
    pins.update({str(recipe_path): sha(recipe_path), str(source): sha(source)})
    for rec in recipe.get('evidence', []):
        path = delivery.require_record(root, rec); pins[str(path)] = sha(path)
    save(output/'baseline-review-source.json', cfg); save(output/'revision-plan.json', recipe)
    new_board, new_sch, _ = project_entrypoints(project)
    layer_record = None
    if recipe.get('copper_layers'):
        # A declared, person-authorized board constraint change; everything else on the
        # board stays byte-identical to the baseline apart from the edited layer lists.
        from ..copper_layers import set_layers
        spec = recipe['copper_layers']; staged = output/'copper-layers'/new_board.name
        staged.parent.mkdir()
        layer_record = set_layers(new_board, staged, spec['layers'], spec['authorized_by'], spec['date'], spec.get('reason', ''))
        new_board.write_bytes(staged.read_bytes())
    board_source = None; board_source_sheet = None
    if recipe.get('board_from_revision'):
        # A board revision (review.board_revision) made from exactly this baseline: its
        # board replaces the retained one, bound by the hash its own report states.
        if layer_record: raise ValueError('Declare a layer change or a board revision, not both')
        source_dir = delivery.local(root, recipe['board_from_revision'])
        source_report = json.loads((source_dir/'board-revision-report.json').read_bytes())
        # Either made from the published baseline, or from a build of this same recipe: then
        # its input schematic must equal what this build writes (checked after the edits)
        # and its input board must be the baseline board.
        source_input = Path(source_report['input_revision']).resolve()
        same_baseline = source_input == board.parent.parent.resolve()
        if not same_baseline:
            if sha(source_input/'project'/new_board.name) != sha(board.parent/new_board.name):
                raise ValueError('Board revision was made from another board')
            board_source_sheet = source_input/'project'/recipe['sheet']
        source_board = source_dir/'project'/new_board.name
        if sha(source_board) != source_report['board_sha256']:
            raise ValueError('Board revision output changed after its report')
        new_board.write_bytes(source_board.read_bytes())
        copy_revision_models(source_dir/'project', project, source_board, source_report, board.parent, pins)
        board_source = dict(path=source_dir.relative_to(root).as_posix(), board_sha256=source_report['board_sha256'],
                            removed=source_report.get('removed', []), added=source_report.get('added', []))
        pins[str(source_dir/'board-revision-report.json')] = sha(source_dir/'board-revision-report.json')
    _run([env.kicad_cli(), 'sch', 'export', 'netlist', '--format', 'kicadxml', '-o', output/'before.xml', schematic], output/'before-netlist.log')
    target = delivery.local(project, recipe['sheet']); tree = parse(target.read_text(encoding='utf-8-sig'))
    if sha(target) != recipe['sheet_sha256']: raise ValueError('Baseline sheet changed')
    remove_parts(tree, recipe)
    edit_objects(tree, recipe)
    cut_pin_wires(tree, recipe)
    pins.update(add_parts(tree, recipe, project, SymbolIndex()))
    draw(tree, recipe)
    if recipe.get('power_symbols'):
        pins.update(replace_power_labels(tree, recipe, project, SymbolIndex()))
    if recipe.get('prune'): prune_dangling(tree)
    power_symbol_audit = audit_power_symbols(tree, recipe)
    if recipe.get('paper'): child(tree, 'paper')[1] = Q(recipe['paper'])
    target.write_text(dumps(tree)+'\n', encoding='utf-8')
    if board_source_sheet is not None and sha(board_source_sheet) != sha(target):
        raise ValueError('Board revision was made from a different schematic than this revision writes')
    readback_record = None
    if recipe.get('project_from_readback'):
        # The owner's saved KiCad files are the revision: a hash-verified intake whose
        # baseline is exactly this project. Their changes are recorded, not re-declared.
        from ..roundtrip import intake
        if recipe.get('objects') or recipe.get('parts') or recipe.get('removed_parts') or layer_record or board_source:
            raise ValueError('A read-back revision carries no other declared change')
        folder = delivery.local(root, recipe['project_from_readback'])
        receipt, rb_report, *_ = intake.verify_intake(folder)
        if rb_report['baseline_board_sha256'] != sha(board.parent/new_board.name):
            raise ValueError('Read-back was made from another board')
        # every saved change is applied or the read-back is refused: a library, model, rule or
        # table file this cannot apply would otherwise be skipped while the rest is accepted
        unsupported = [row['path'] for row in rb_report['files']
                       if Path(row['path']).suffix not in READBACK_APPLIED_SUFFIXES]
        if unsupported:
            raise ValueError('Read-back has saved changes this revision cannot apply (libraries, models, '
                             'rules or other project files); reconcile them first, nothing was applied: '
                             + ', '.join(sorted(unsupported)))
        replaced = []
        for row in rb_report['files']:
            src = (folder/'saved'/row['path']).resolve(); src.relative_to(folder.resolve())
            if sha(src) != row['after_sha256']: raise ValueError('Read-back file changed: '+row['path'])
            dst = delivery.local(project, row['path']); dst.write_bytes(src.read_bytes()); replaced.append(row['path'])
        readback_record = dict(path=folder.relative_to(root).as_posix(), readback_id=receipt['readback_id'],
                               files=replaced, findings=len(rb_report['findings']))
        pins[str(folder/'intake.json')] = sha(folder/'intake.json')
    models_record = None
    if recipe.get('model_links'):
        from .model_links import link
        # on a read-back the saved board is the owner's: a model it carries that differs from the
        # map is an edit, kept and refused here rather than overwritten with the map's old entry
        models_record = link(new_board, delivery.local(root, recipe['model_links']), root,
                             keep_edits=bool(readback_record))
        if models_record.get('conflicts'):
            raise ValueError('Owner 3D model edits differ from the model map (%s); accept them into the map '
                             'or revert them, nothing was overwritten' % ', '.join(c['reference'] for c in models_record['conflicts']))
    _run([env.kicad_cli(), 'sch', 'export', 'netlist', '--format', 'kicadxml', '-o', output/'after.xml', new_sch], output/'after-netlist.log')
    after = terminal_multiset(output/'after.xml')
    if readback_record:
        before_terms = terminal_multiset(output/'before.xml')
        readback_record['terminal_changes'] = dict(removed=[[*n, c] for n, c in (before_terms-after).items()],
                                                   added=[[*n, c] for n, c in (after-before_terms).items()])
        expected = after
    else:
        expected = expected_terminals(terminal_multiset(output/'before.xml'), recipe)
    missing, extra = expected-after, after-expected
    delta = dict(missing=[[*n, c] for n, c in missing.items()], extra=[[*n, c] for n, c in extra.items()])
    save(output/'terminal-comparison.json', delta)
    if missing or extra: raise ValueError('Native terminal multiset differs from declared revision; see terminal-comparison.json')
    for ref, contract in recipe['connector_contract'].items():
        for pin, net in contract.items():
            if after[(recipe.get('net_renames', {}).get(net, net), ref, pin)] != 1:
                raise ValueError('Connector contract changed: '+ref+'.'+pin)
    for name in copied:
        changed_here = (layer_record or board_source or models_record) and Path(name).name == new_board.name
        changed_here = changed_here or (readback_record and Path(name).as_posix() in readback_record['files'])
        expected = sha(project/name) if changed_here else pins[str(board.parent/name)]
        if Path(name).suffix in ('.kicad_pcb', '.kicad_pro', '.kicad_dru', '.step', '.stp', '.wrl') and sha(project/name) != expected:
            raise ValueError('Retained board/rules/model changed: '+name)
    _run([env.kicad_cli(), 'sch', 'erc', '--format', 'json', '--severity-all', '--exit-code-violations', '-o', output/'erc.json', new_sch], output/'erc.log')
    # A board saved by the owner in KiCad carries the pour fill of the moment it was saved; when
    # tracks moved without a refill, that stale fill overlaps them (measured: 9 false clearance
    # errors after a track fix). The fill is derived from the copper, so a read-back board is
    # refilled before it is checked and published; the owner's copper itself is unchanged.
    refill = ['--refill-zones', '--save-board'] if (readback_record and any(f.endswith('.kicad_pcb') for f in readback_record['files'])) or recipe.get('refill_zones') else []
    pro_bytes = new_board.with_suffix('.kicad_pro').read_bytes() if refill and new_board.with_suffix('.kicad_pro').exists() else None
    _run([env.kicad_cli(), 'pcb', 'drc', *refill, '--schematic-parity', '--format', 'json', '--severity-all', '--exit-code-violations', '-o', output/'drc.json', new_board], output/'drc.log')
    if pro_bytes is not None: new_board.with_suffix('.kicad_pro').write_bytes(pro_bytes)
    if any(sha(path) != pin for path, pin in pins.items()): raise ValueError('Revision input changed during build')
    if sha(root/'review-source.json') != publication_source_sha: raise ValueError('Current review advanced during build')
    origin_inputs = {str(recipe_path): pins.pop(str(recipe_path)), str(source): pins.pop(str(source))}
    pins.update({str(output/'revision-plan.json'): sha(output/'revision-plan.json'),
                 str(output/'baseline-review-source.json'): sha(output/'baseline-review-source.json')})
    erc = json.loads((output/'erc.json').read_bytes()); drc = json.loads((output/'drc.json').read_bytes())
    findings = sum(len(s.get('violations', [])) for s in erc.get('sheets', [])) + sum(len(drc.get(k, [])) for k in ('violations', 'unconnected_items', 'schematic_parity'))
    report = dict(schema_version=1, inputs=pins, source_provenance=origin_inputs,
                  publication_source_sha256=publication_source_sha, engine=recipe['expected_version'], findings=findings,
                  board_sha256=sha(new_board), schematic_sha256=sha(new_sch),
                  declared_terminal_revision_verified=True, retained_board_and_rules_unchanged=layer_record is None and board_source is None, copper_layers=layer_record,
                  board_revision=board_source, readback=readback_record, model_links=models_record,
                  board_changed=bool(refill or layer_record or board_source or models_record or (readback_record and any(f.endswith('.kicad_pcb') for f in readback_record['files']))),
                  connector_contract=recipe['connector_contract'], engineering=recipe['engineering'],power_symbol_audit=power_symbol_audit,
                  pcb_implementation='not_verified', fusion_return='not_verified',
                  not_verified=_not_verified(recipe),
                  outputs={p.relative_to(output).as_posix(): sha(p) for p in project.rglob('*') if p.is_file() and p.suffix.lower() in ('.kicad_sch', '.kicad_pcb', '.kicad_pro', '.kicad_sym', '.kicad_mod', '.step', '.stp', '.wrl')})
    if recipe.get('placement_envelope'):
        from .placement_envelope import build as envelope
        report['placement_envelope'] = envelope(new_board, project, recipe, output)
    save(output/'revision-report.json', report)
    with (output/'added-components.csv').open('w', encoding='utf-8', newline='') as handle:
        # every metadata key any added part carries becomes a column, in sorted order:
        # the recipe names its own fields; none is assumed here
        placed = [p for p in recipe['parts'] if p.get('footprint')]
        keys = sorted({k for p in placed for k in (p.get('metadata') or {})})
        writer = csv.writer(handle); writer.writerow(['Reference', 'Value', 'Symbol', 'Footprint', *keys])
        seen = set()
        for part in placed:
            if part['ref'] in seen: continue
            seen.add(part['ref']); metadata = part.get('metadata') or {}
            writer.writerow([part['ref'], part['value'], part['symbol'], part['footprint'], *[metadata.get(k, '') for k in keys]])
    return report


#: Id suffix of the one note the tool itself writes; ``board_delivery`` closes it when the
#: board implements the revision.
PCB_IMPLEMENTATION = 'pcb-implementation'


def _not_verified(recipe):
    """What the revision plan declares not verified (``engineering.not_verified``: text or list)."""
    value = (recipe.get('engineering') or {}).get('not_verified')
    if not value or value == 'as before':
        return []
    return [str(v) for v in value] if isinstance(value, list) else [str(value)]


def _open_notes(recipe):
    """The open items the revision plan publishes as findings: ``open_notes`` = [{key, title, description}].

    Project facts (a supply budget, a calibration still open) are the project's to declare;
    the tool publishes them as given and adds none of its own."""
    notes = []; keys = set()
    for item in recipe.get('open_notes') or []:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k].strip()
                                                for k in ('key', 'title', 'description')):
            raise ValueError('Each open note needs a key, a title and a description')
        if item['key'] == PCB_IMPLEMENTATION:
            raise ValueError('The open note key %r is reserved' % PCB_IMPLEMENTATION)
        if item['key'] in keys:
            raise ValueError('Duplicate open note key: ' + item['key'])
        keys.add(item['key'])
        notes.append((item['key'], item['title'], item['description']))
    return notes


def _merge_revision_notes(rows, recipe, pcb_pending):
    """Carry project notes forward; only the generated PCB implementation note is replaced.

    Stable note keys retain finding IDs and dispositions when wording is updated.
    Omission in a later recipe is not an owner's decision to resolve a finding.
    Legacy notes without keys remain intact rather than guessing their ownership.
    """
    rows = [copy.deepcopy(row) for row in rows if not (
        row.get('kind') == 'schematic_revision' and (
            row.get('note_key') == PCB_IMPLEMENTATION or
            row.get('id', '').endswith('-' + PCB_IMPLEMENTATION)))]
    notes = _open_notes(recipe)
    if pcb_pending:
        notes.insert(0, (PCB_IMPLEMENTATION, 'Schematic revision awaits PCB implementation',
                        'The PCB/3D views retain the baseline. Added parts and routing must be implemented before use.'))
    for key, title, description in notes:
        matches = [r for r in rows if r.get('kind') == 'schematic_revision' and
                   (r.get('note_key') == key or r.get('id') == recipe['id']+'-'+key)]
        if len(matches) > 1:
            raise ValueError('Ambiguous project note key: ' + key)
        if matches:
            matches[0].update(note_key=key, title=title, description=description)
        else:
            rows.append(dict(id=recipe['id']+'-'+key, note_key=key, kind='schematic_revision',
                             status='open', severity='warning', references=[], title=title, description=description))
    return rows


def rebuild_model_check(root, cfg, board, name):
    """Run the 3D model pre-check (``verify.model_fit``, both sides) on the board being published,
    with the review's bound model map, and return the record that binds its report."""
    from ..verify import model_fit
    out = Path(root) / 'evidence' / ('model-check-' + name + '.json')
    argv = ['--board', str(board), '--root', str(root), '--output', str(out)]
    if cfg['inputs'].get('model_map'):
        argv += ['--model-map', str(delivery.require_record(root, cfg['inputs']['model_map']))]
    if model_fit.main(argv) == 2:
        raise ValueError('The model pre-check failed as a tool on the new board')
    if not out.exists():
        raise ValueError('The model pre-check wrote no report for the new board')
    return delivery.record(root, out)


def publish(root, output):
    """Publish the schematic revision with the retained PCB explicitly identified as baseline."""
    from . import checks, kicad_package, prepare, schematic
    from .tasks import review_id
    root = Path(root).resolve(); output = delivery.local(root, str(output))
    report = json.loads((output/'revision-report.json').read_bytes())
    recipe = json.loads((output/'revision-plan.json').read_bytes())
    for path, pin in report['inputs'].items():
        if sha(path) != pin: raise ValueError('Revision input changed before publication: '+path)
    for path, pin in report['outputs'].items():
        if sha(output/path) != pin: raise ValueError('Revision output changed before publication: '+path)
    cfg_path = root/'review-source.json'; previous = cfg_path.read_bytes(); cfg = json.loads(previous)
    if sha(cfg_path) != report['publication_source_sha256']: raise ValueError('Current review advanced')
    project = output/'project'; board, sch, _ = project_entrypoints(project)
    open_items = _not_verified(recipe)
    not_verified_text = (' Not verified, as the revision plan declares: ' + '; '.join(open_items) + '.') if open_items else ''
    scope = ('Schematic revision: declared terminal changes and connector pinout verified by native netlist. '
             'PCB and supplied 3D assembly are the retained baseline: new circuitry is not placed or routed there.'
             + not_verified_text + ' Existing ERC/DRC findings remain open.')
    prior = json.loads(delivery.require_record(root, cfg['inputs']['findings']).read_bytes())
    rows = copy.deepcopy(prior.get('findings', []))
    board_changed = bool(report.get('board_changed'))
    if board_changed or not report.get('retained_board_and_rules_unchanged', True):
        board_changed = True
        scope = ('Schematic and board revision: declared terminal changes verified by native netlist; the board '
                 'is the revised one (%s).' % (report.get('board_revision') or {}).get('path', 'board changed in this revision')
                 + not_verified_text)
    # Open connections are those of the board being published, from this revision's own DRC of
    # it -- never carried over from a board measured earlier (a carried row named nets that no
    # longer existed). Project notes remain until explicitly disposed of by the owner.
    from .playground import open_connection_findings
    drc_now = json.loads((output/'drc.json').read_bytes())
    rows = [r for r in rows if r.get('kind') != 'native_open']
    rows += open_connection_findings(drc_now, sha(board), scope, board)['findings']
    rows = _merge_revision_notes(rows, recipe, pcb_pending=not board_changed and bool(drc_now.get('schematic_parity')))
    findings = dict(schema_version=1, board_sha256=sha(board), engine=report['engine'], findings=rows,
                    input_hashes={'revision_report': sha(output/'revision-report.json')}, scope=scope)
    findings['review_id'] = review_id(findings); save(output/'findings.json', findings)
    package, _ = kicad_package.build(root, project, out_zip=(output/'KiCad-project.zip').relative_to(root),
                                    doc_path=(output/'kicad-review.json').relative_to(root), source_id=cfg['review_id'])
    policy = json.loads(delivery.require_record(root, cfg['policy']).read_bytes())
    # Keep historical artifacts downloadable, but label their role as baseline evidence.
    for role in ('connection_report', 'connection_plan', 'corrected_fusion_archive', 'native_drc_report', 'previous_native_drc_report'):
        if role in cfg['inputs']:
            alias = 'baseline_'+role; cfg['inputs'].setdefault(alias, cfg['inputs'][role]); cfg['inputs'].pop(role)
            policy['downloads'] = [alias if r == role else r for r in policy['downloads']]
    for role, path in [('board', board), ('schematic', sch), ('findings', output/'findings.json'),
                       ('kicad_review', output/'kicad-review.json'), ('schematic_revision_report', output/'revision-report.json'),
                       ('schematic_revision_plan', output/'revision-plan.json'), ('added_components', output/'added-components.csv'),
                       ('native_drc_report', output/'drc.json')]:
        cfg['inputs'][role] = delivery.record(root, path)
        if role not in policy['downloads']: policy['downloads'].append(role)
    cfg['inputs']['kicad_package'] = package['archive']; cfg['scope'] = scope
    for filename in ('placement-envelope.json', 'placement-envelope.svg'):
        path=output/filename
        if path.exists():
            role=filename.replace('.','_').replace('-','_'); cfg['inputs'][role]=delivery.record(root,path)
            if role not in policy['downloads']:policy['downloads'].append(role)
    policy['downloads'] = list(dict.fromkeys(policy['downloads']))
    cfg['title'] = recipe.get('review_title', 'Schematic revision - PCB implementation pending')
    cfg['evidence_binding'] = dict(board_sha256=sha(board), schematic_sha256=sha(sch))
    if report.get('board_changed') or report.get('copper_layers'):
        # The 3D views are bound to the old board's bytes; they are rebuilt for the new
        # board after publication (kfr review board3d), never relabelled as if they matched.
        # Board checks the gate reads are re-run for the new board before publication and
        # named in the recipe; each must declare exactly the new board's bytes.
        rebind = dict(recipe.get('rebind_evidence', {}))
        if not rebind:
            # No checks supplied: run the bound board checks on exactly the board published here.
            from .fusion_readback import rerun_board_checks
            rebind = rerun_board_checks(root, cfg, output, recipe['id'])
        for role, path in rebind.items():
            path = delivery.local(root, path); doc = json.loads(path.read_bytes())
            if doc.get('board_sha256') != sha(board):
                raise ValueError('Rebound evidence was not made for the new board: '+role)
            cfg['inputs'][role] = delivery.record(root, path)
        # Everything bound to the previous board's bytes is rebuilt for this board -- never dropped.
        # The 3D view is rebuilt after the review source is saved (it reads the bound board);
        # an item with no rebuilder refuses the publication by name.
        if 'model_check' in cfg['inputs'] and 'model_check' not in rebind:
            cfg['inputs']['model_check'] = rebuild_model_check(root, cfg, board, recipe['id'])
        stale = {'views3d', 'model_check', 'fiducial_check', 'holes_check'}
        unrebuilt = [r for r in ('fiducial_check', 'holes_check') if r in cfg['inputs'] and r not in rebind]
        if unrebuilt:
            # the recipe named only some checks: the others are re-run with their recorded inputs
            from .fusion_readback import rerun_board_checks
            for role, path in rerun_board_checks(root, cfg, output, recipe['id']).items():
                if role in unrebuilt:
                    cfg['inputs'][role] = delivery.record(root, delivery.local(root, path))
        if 'views3d' in cfg['inputs']:
            # marked for the rebuild below; the record of the previous board is not shown meanwhile
            cfg['inputs'].pop('views3d')
            cfg.setdefault('missing_inputs', []).append('views3d: rebuilt for this board at publication')
        cfg['missing_inputs'] = [m for m in cfg.get('missing_inputs', [])
                                 if not any(m.startswith(r + ':') for r in ('model_check', 'fiducial_check', 'holes_check'))]
        policy['downloads'] = list(dict.fromkeys(policy['downloads'] + [r for r in sorted(stale) if r in cfg['inputs']]))
    if 'views3d' in cfg['inputs']:
        view = json.loads(delivery.require_record(root, cfg['inputs']['views3d']).read_bytes())
        note = ' Retained PCB baseline: newly added schematic circuitry is not included in this assembly.'
        if note not in view['model']['note']:
            view['model']['note'] += note
        save(output/'baseline-views3d.json', view); cfg['inputs']['views3d'] = delivery.record(root, output/'baseline-views3d.json')
    policy_path = output/'review-policy.json'; save(policy_path, policy); cfg['policy'] = delivery.record(root, policy_path)
    try:
        save(cfg_path, cfg)
        if any(m.startswith('views3d:') for m in cfg.get('missing_inputs', [])) and 'views3d' not in cfg['inputs']:
            # The 3D view was made for the previous board; it is rebuilt for this one now
            # (review.board3d re-pins 'views3d' in review-source.json) instead of being dropped.
            from . import board3d
            board3d.build(root)
            cfg = json.loads(cfg_path.read_bytes())
            cfg['missing_inputs'] = [m for m in cfg.get('missing_inputs', []) if not m.startswith('views3d:')]
            save(cfg_path, cfg)
        schematic.build(root, (output/'schematic').relative_to(root))
        return delivery.build(root, 'review-source.json', publish=True,
            prepare=lambda r,c,p,pl,publish=False: prepare.build_preparation(r,c,p,pl,publish=publish,runner=checks.kicad_runner))
    except Exception:
        cfg_path.write_bytes(previous)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--root', required=True, type=Path); parser.add_argument('--plan', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    try:
        result = build(args.root, args.plan, args.out)
        if args.publish: publish(args.root, args.out)
        print(json.dumps(dict(declared_terminal_revision_verified=True, output=str(args.out), pcb_implementation=result['pcb_implementation'])))
        return 5 if result['findings'] else 6
    except (ValueError, OSError, KeyError, env.ConfigError) as error:
        print(json.dumps({'error': str(error)})); return 2


if __name__ == '__main__': raise SystemExit(main())

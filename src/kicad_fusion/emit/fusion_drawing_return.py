"""Copy the board drawing an owner added in Fusion (texts, lines) onto the KiCad board it came from.

The counterpart of ``emit.fusion_routing_return`` for the non-copper part of a board: an owner
opens a design this repository wrote, adds a silkscreen note or a drawing line, saves, and the
KiCad project stays the design record. What changed is found by comparing the returned board
with the board that was handed out (``reference``): free board items (``plain``) are compared as
rounded multisets, so Fusion's re-serialization (defaults such as ``rot="R0"`` left out,
float noise) is not a change.

- an added ``text`` -> ``gr_text`` (position, size, rotation, mirror ``MR``, alignment; stroke
  thickness from Fusion's ``ratio``, default 8 % of the size);
- an added ``wire`` -> ``gr_line`` (``gr_arc`` when it has a ``curve``);
- a text removed and added again with the same layer and content was **moved**: the one KiCad
  text with that content on that layer takes the new position, rotation and justification;
- an item **removed** in Fusion is not deleted here: it is listed as a finding, because a
  removal cannot be told apart from an item the converter never wrote;
- with ``--schematic``: a part name/value label moved in the Fusion schematic moves the KiCad
  symbol's ``Reference``/``Value`` property (``field_moves``);
- an added item on a layer without a KiCad counterpart, on copper (signals carry copper; see
  ``fusion_routing_return``) or on the outline layer (``emit.fusion_outline``) is a finding too.

Layers map back through ``emit.fusion_board.LAYERS``; a user layer maps back by its **name**
(``User_N`` -> ``User.N``, ``Margin`` -> ``Margin``, as ``fusion_board.user_layers`` writes it,
whatever number it got),
and only a board without a layer table falls back to the number ``100 + N``. A moved text that
matches more than one KiCad text is a finding and nothing is written for it, so a text is never
duplicated. The frame comes from the outline (``emit.fusion_board.frame``): both boards must
have the same outline (within 0.1 um: Fusion re-saves coordinates with float noise), otherwise
nothing is written.

    python -m kicad_fusion.emit.fusion_drawing_return RETURNED.f3z REFERENCE.f3z BOARD.kicad_pcb OUT.kicad_pcb \
        [--schematic SCHEMATIC.kicad_sch OUT.kicad_sch]

Exit codes: 0 written, nothing left; 5 written with findings (removed items, unmapped layers);
2 bad input (outline mismatch, unreadable file).
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys
import uuid
import xml.etree.ElementTree as ET

from ..ir.sexpr import Node, Q, child, dumps, parse
from .fusion import FusionArchive
from .fusion_board import LAYERS, NAMED_USER_LAYERS, USER_LAYER_BASE, frame
from .fusion_routing_return import arc_mid as _arc_mid, kicad_number as _n

OUTLINE = '20'
NUMERIC = ('x', 'y', 'x1', 'y1', 'x2', 'y2', 'width', 'size', 'curve', 'radius')


#: KiCad's highest numbered user layer: ``User.1`` .. ``User.45`` (KiCad 10 source,
#: ``include/layer_ids.h``: ``MAX_USER_DEFINED_LAYERS 45``); only 1..9 came back before.
MAX_USER_LAYER = 45

def layer_names(board):
    """{Fusion layer number: name} of a board document's layer table (empty when it has none)."""
    return {l.get('number'): l.get('name') for l in board.findall('drawing/layers/layer')}


def kicad_layer(number, names=None):
    """The KiCad layer a Fusion layer number stands for, or None.

    ``names`` is the returned board's layer table: a user layer is recognised by its name
    ``User_N``. A number in the user range whose layer has another name means something else
    and maps to nothing."""
    back = {v: k for k, v in LAYERS.items()}
    if number in back:
        return back[number]
    name = (names or {}).get(str(number))
    named = {label: kicad for kicad, label in NAMED_USER_LAYERS.items()}
    if name is not None and int(number) >= USER_LAYER_BASE and name in named:
        return named[name]
    if name is not None:
        suffix = name[5:] if name.startswith('User_') else ''
        return 'User.%d' % int(suffix) if suffix.isdigit() and 1 <= int(suffix) <= MAX_USER_LAYER else None
    if names:
        return None
    n = int(number) - USER_LAYER_BASE if str(number).isdigit() else 0
    return 'User.%d' % n if 1 <= n <= MAX_USER_LAYER else None


def _key(item):
    attrs = {k: (str(round(float(v), 3)) if k in NUMERIC else v) for k, v in item.attrib.items()}
    if item.get('rot', 'R0') in ('R0', 'R0.0'):
        attrs.pop('rot', None)
    attrs.pop('font', None)
    return (item.tag, tuple(sorted(attrs.items())), (item.text or '').strip())


def changes(returned, reference):
    """(added, removed) free board items of the returned board against the reference board."""
    plain = lambda b: [e for e in b.find('drawing/board/plain') if e.tag in ('text', 'wire', 'circle', 'rectangle', 'polygon')]
    ref = Counter(_key(e) for e in plain(reference))
    added = []
    for e in plain(returned):
        k = _key(e)
        if ref[k]:
            ref[k] -= 1
        else:
            added.append(e)
    removed = [k for k, n in ref.items() for _ in range(n)]
    return added, removed


def _text(item, at, layer):
    rot = item.get('rot', 'R0')
    mirror = 'M' in rot
    angle = float(rot.lstrip('SMR') or 0)
    size = float(item.get('size', 1.27))
    thickness = size * float(item.get('ratio', 8)) / 100
    align = item.get('align', 'bottom-left')
    vertical, _, horizontal = align.partition('-') if '-' in align else ('', '', align)
    justify = [j for j in (horizontal if horizontal in ('left', 'right') else None,
                           vertical if vertical in ('top', 'bottom') else None) if j]
    if align == 'bottom-left' or 'align' not in item.attrib:
        justify = ['left', 'bottom']
    if mirror:
        justify.append('mirror')
    effects = [Node(['font', Node(['size', _n(size), _n(size)]), Node(['thickness', _n(round(thickness, 4))])])]
    if justify:
        effects.append(Node(['justify', *justify]))
    return Node(['gr_text', Q(item.text or ''), Node(['at', _n(at[0]), _n(at[1]), _n(angle % 360)]),
                 Node(['layer', Q(layer)]), Node(['uuid', Q(str(uuid.uuid4()))]), Node(['effects', *effects])])


def _same_outline(returned, reference, tolerance=1e-4):
    """Refuse unless both boards have the same outline wires (Fusion re-saves coordinates with
    float noise of about 1e-6 mm, so they are compared within ``tolerance`` mm)."""
    wires = lambda b: sorted(tuple(round(float(w.get(k)) / tolerance) for k in ('x1', 'y1', 'x2', 'y2'))
                             for w in b.findall('drawing/board/plain/wire[@layer="20"]'))
    a, b = wires(returned), wires(reference)
    if len(a) != len(b) or any(max(abs(u - v) for u, v in zip(p, q)) > 1 for p, q in zip(a, b)):
        raise ValueError('The returned board has a different outline; outline edits return through emit.fusion_outline')


def transfer(returned, reference, kicad_text):
    """Return (new board text, report): items added in ``returned`` written onto the KiCad board."""
    tree = parse(kicad_text)
    dx, dy = frame(reference, tree)
    _same_outline(returned, reference)
    to_kicad = lambda x, y: (round(float(x) + dx, 6), round(dy - float(y), 6))
    added, removed = changes(returned, reference)
    names = layer_names(returned) or layer_names(reference)
    written, findings = Counter(), []
    # a text removed and added with the same layer and content was moved: move the KiCad text
    moved = set()
    for item in list(added):
        key = ('text', item.get('layer'), (item.text or '').strip())
        if item.tag != 'text' or key not in {(tg, dict(at).get('layer'), c) for tg, at, c in removed} or key in moved:
            continue
        target = kicad_layer(item.get('layer'), names)
        nodes = [n for n in tree[1:] if isinstance(n, list) and n and n[0] == 'gr_text'
                 and str(n[1]) == key[2] and str(child(n, 'layer')[1]) == target]
        if len(nodes) > 1:
            # more than one KiCad text could be the one moved: decide explicitly, write nothing
            findings.append(dict(kind='ambiguous_move', item='text %s "%s"' % (item.get('layer'), key[2]),
                                 reason='%d KiCad texts with this content on %s; none moved' % (len(nodes), target)))
            moved.add(key); added.remove(item)
            continue
        if len(nodes) != 1:
            continue
        x, y = to_kicad(item.get('x'), item.get('y'))
        at = child(nodes[0], 'at')
        at[1:3] = [_n(x), _n(y)]
        rot = item.get('rot', 'R0')
        if len(at) > 3 or float(rot.lstrip('SMR') or 0):
            at[3:] = [_n(float(rot.lstrip('SMR') or 0) % 360)]
        # the position is now Fusion's anchor, so the justification becomes Fusion's too
        effects = child(nodes[0], 'effects')
        old = child(effects, 'justify') if effects is not None else None
        if old is not None:
            effects.remove(old)
        new = _text(item, (x, y), target)
        just = child(child(new, 'effects'), 'justify')
        if just is not None and effects is not None:
            effects.append(just)
        moved.add(key); added.remove(item); written['gr_text moved'] += 1
    for item in added:
        layer = item.get('layer')
        target = kicad_layer(layer, names)
        what = '%s on layer %s%s' % (item.tag, layer, (' "%s"' % item.text) if item.text else '')
        if layer == OUTLINE:
            findings.append(dict(kind='outline', item=what, reason='outline edits return through emit.fusion_outline'))
            continue
        if target is None or target.endswith('.Cu'):
            findings.append(dict(kind='unmapped_layer', item=what, reason='no KiCad drawing layer for Fusion layer %s' % layer))
            continue
        if item.tag == 'text':
            tree.append(_text(item, to_kicad(item.get('x'), item.get('y')), target))
        elif item.tag == 'wire':
            p1, p2 = (float(item.get('x1')), float(item.get('y1'))), (float(item.get('x2')), float(item.get('y2')))
            stroke = Node(['stroke', Node(['width', _n(float(item.get('width', 0)))]), Node(['type', 'solid'])])
            common = [stroke, Node(['layer', Q(target)]), Node(['uuid', Q(str(uuid.uuid4()))])]
            curve = float(item.get('curve', 0) or 0)
            if abs(curve) > 1e-9:
                m = _arc_mid(p1, p2, curve)
                tree.append(Node(['gr_arc', Node(['start', *map(_n, to_kicad(*p1))]), Node(['mid', *map(_n, to_kicad(*m))]),
                                  Node(['end', *map(_n, to_kicad(*p2))]), *common]))
            else:
                tree.append(Node(['gr_line', Node(['start', *map(_n, to_kicad(*p1))]), Node(['end', *map(_n, to_kicad(*p2))]), *common]))
        else:
            findings.append(dict(kind='unsupported', item=what, reason='only texts and lines are carried back'))
            continue
        written['gr_' + ('text' if item.tag == 'text' else 'line')] += 1
    for tag, attrs, content in removed:
        if (tag, dict(attrs).get('layer'), content) in moved:
            continue
        findings.append(dict(kind='removed_in_fusion', item='%s %s %s' % (tag, dict(attrs).get('layer'), content),
                             reason='not deleted from the KiCad board; decide explicitly'))
    report = dict(written=dict(written), added=len(added), removed=len(removed) - len(moved), findings=findings,
                  frame_mm=[dx, dy])
    return dumps(tree) + '\n', report


def field_moves(returned, reference, schematic_text):
    """Return (new schematic text, report): part name/value labels the owner moved in Fusion.

    A label (instance ``attribute`` NAME or VALUE) whose position or rotation differs from the
    reference design moves the KiCad symbol's ``Reference``/``Value`` property; a part instance
    in Fusion maps to KiCad as (x, -y). A changed rotation is carried back as the inverse of the
    export (``fusion_schematic``: Fusion angle = KiCad field angle + symbol angle, mod 180).
    A label of a part the KiCad schematic does not have is a finding."""
    tree = parse(schematic_text)
    def labels(doc):
        out = {}
        for inst in doc.iter('instance'):
            for a in inst.findall('attribute'):
                angle = round(float((a.get('rot') or 'R0').lstrip('SMR') or 0) % 180, 3)
                out[(inst.get('part'), a.get('name'))] = (round(float(a.get('x')), 3), round(float(a.get('y')), 3), angle)
        return out
    new, old = labels(returned), labels(reference)
    symbols = {}
    for s in tree[1:]:
        if isinstance(s, list) and s and s[0] == 'symbol':
            for prop in s[1:]:
                if isinstance(prop, list) and prop and prop[0] == 'property' and prop[1] == 'Reference':
                    symbols[str(prop[2])] = s
    moved, findings = [], []
    for (part, name), pos in sorted(new.items()):
        if old.get((part, name)) in (None, pos):
            continue
        symbol = symbols.get(part)
        field = 'Reference' if name == 'NAME' else 'Value'
        prop = next((p for p in (symbol or [])[1:] if isinstance(p, list) and p[:2] == ['property', field]), None)
        if prop is None:
            findings.append(dict(kind='unknown_part', item='%s %s' % (part, name), reason='no KiCad symbol field to move'))
            continue
        at = child(prop, 'at')
        at[1:3] = [_n(pos[0]), _n(-pos[1])]
        entry = dict(part=part, field=field, to=[pos[0], -pos[1]])
        if old[(part, name)][2] != pos[2]:
            symbol_at = child(symbol, 'at')
            symbol_angle = float(symbol_at[3]) if symbol_at is not None and len(symbol_at) > 3 else 0.0
            angle = (pos[2] - symbol_angle) % 180
            at[3:] = [_n(angle)]
            entry['angle'] = angle
        moved.append(entry)
    return dumps(tree) + '\n', dict(moved=moved, findings=findings)


def _schematic(path):
    with FusionArchive(path) as archive:
        return ET.fromstring(archive.schematic_bytes())


def _board(path):
    with FusionArchive(path) as archive:
        return ET.fromstring(archive.board_bytes())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('returned'); ap.add_argument('reference'); ap.add_argument('board'); ap.add_argument('out')
    ap.add_argument('--schematic', nargs=2, metavar=('SCHEMATIC.kicad_sch', 'OUT.kicad_sch'),
                    help='also move the part labels the owner moved in the Fusion schematic')
    a = ap.parse_args(argv)
    try:
        text, report = transfer(_board(a.returned), _board(a.reference), Path(a.board).read_text(encoding='utf-8-sig'))
        if a.schematic:
            sch_text, sch_report = field_moves(_schematic(a.returned), _schematic(a.reference),
                                               Path(a.schematic[0]).read_text(encoding='utf-8-sig'))
            report['schematic'] = sch_report
            report['findings'] += sch_report['findings']
    except (ValueError, OSError, KeyError, ET.ParseError) as error:
        print(json.dumps({'error': str(error)})); return 2
    Path(a.out).write_text(text, encoding='utf-8', newline='\n')
    if a.schematic:
        Path(a.schematic[1]).write_text(sch_text, encoding='utf-8', newline='\n')
    print(json.dumps(report, indent=2))
    return 5 if report['findings'] else 0


if __name__ == '__main__':
    sys.exit(main())

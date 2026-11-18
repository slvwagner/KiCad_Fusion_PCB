"""The board's own copper stack and poured nets -- never assumed.

Routing code written on a two-layer board hard-coded its layers as "top and
bottom" and its ground as "GND"; on a six-layer board that silently ignores
the inner layers, and on a board whose ground is named otherwise it treats
ground as a signal.  Everything here is read from the board file:

- :func:`copper_layers` -- the signal-capable copper layers in stack order
  (top, inner ..., bottom), from the ``(layers ...)`` block;
- :func:`pad_layers` -- a pad's copper layers with ``*.Cu`` / ``F&B.Cu``
  expanded against that stack (a through-hole pad reaches every layer);
- :func:`poured_nets` -- the nets that own copper pours, largest first;
- :func:`ground_nets` -- the profile's ``ground_nets`` when given, else the
  board's poured nets (pours carry the return; a profile can always narrow).
"""

import re
from pathlib import Path

_LAYER_ROW = re.compile(r'\(\s*\d+\s+"([^"]+\.Cu)"\s+(signal|power|mixed|jumper)(?:\s+"([^"]*)")?')


def copper_layers(board):
    """Copper layer names in stack order, read from the board's layer table."""
    text = Path(board).read_text(encoding='utf-8')
    start = text.find('(layers')
    if start < 0:
        raise ValueError('board has no (layers ...) table: ' + str(board))
    block = text[start:text.find('(setup', start) if '(setup' in text else len(text)]
    names = [m.group(1) for m in _LAYER_ROW.finditer(block)]
    if not names:
        raise ValueError('board declares no copper layers: ' + str(board))
    inner = sorted((n for n in names if n not in ('F.Cu', 'B.Cu')),
                   key=lambda n: int(re.sub(r'\D', '', n) or 0))
    return [n for n in ('F.Cu',) if n in names] + inner + [n for n in ('B.Cu',) if n in names]


def plane_layers(board):
    """Copper layers the board's own table declares ``power`` (planes), stack order."""
    text = Path(board).read_text(encoding='utf-8')
    start = text.find('(layers')
    block = text[start:text.find('(setup', start) if '(setup' in text else len(text)]
    planes = {m.group(1) for m in _LAYER_ROW.finditer(block) if m.group(2) == 'power'}
    return [l for l in copper_layers(board) if l in planes]


def pad_layers(layers, stack):
    """A pad's copper layers within ``stack`` (``*.Cu`` and ``F&B.Cu`` expanded)."""
    layers = set(layers or ())
    if '*.Cu' in layers:
        return list(stack)
    out = [l for l in stack if l in layers]
    if 'F&B.Cu' in layers:
        out = sorted(set(out) | {stack[0], stack[-1]}, key=stack.index)
    return out


def poured_nets(board):
    """Nets owning copper pours (rule areas excluded), most pours first."""
    text = Path(board).read_text(encoding='utf-8')
    counts = {}
    for match in re.finditer(r'\n\t\(zone\b', text):
        end = text.find('\n\t(', match.end())
        block = text[match.start(): end if end > 0 else len(text)]
        if '(keepout' in block or '(rule_area' in block:
            continue
        net = re.search(r'\(net "([^"]+)"\)', block) or re.search(r'\(net_name "([^"]+)"\)', block)
        if net and net.group(1):
            counts[net.group(1)] = counts.get(net.group(1), 0) + 1
    return [n for n, _c in sorted(counts.items(), key=lambda kv: -kv[1])]


def ground_nets(profile, board):
    """The profile's ground nets, else the board's poured nets (most poured first)."""
    named = list((profile or {}).get('ground_nets') or [])
    return named or poured_nets(board)


def layer_names(board):
    """``{KiCad name: common name}`` -- the shared language for copper layers.

    The outer layers are always **top** and **bottom**.  Inner layers have no
    standard name, so they go by the board's own user name (``(4 "In1.Cu"
    signal "GND")`` reads "GND"), falling back to the KiCad name.
    """
    text = Path(board).read_text(encoding='utf-8')
    start = text.find('(layers')
    block = text[start:text.find('(setup', start) if '(setup' in text else len(text)]
    names = {}
    for m in _LAYER_ROW.finditer(block):
        kicad, user = m.group(1), m.group(3)
        names[kicad] = {'F.Cu': 'top', 'B.Cu': 'bottom'}.get(kicad) or user or kicad
    return names


def resolve_layer(name, board):
    """A layer named in the common language (top, bottom, a board name) -> KiCad name."""
    wanted = str(name).strip().lower()
    for kicad, common in layer_names(board).items():
        if wanted in (common.lower(), kicad.lower()):
            return kicad
    raise ValueError('no copper layer named %r on this board' % name)

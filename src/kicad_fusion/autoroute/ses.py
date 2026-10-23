"""Specctra session (SES) reading: per-net copper, and the difference.

A staged router run claims it routed one stage and left the rest alone.  That
claim is only checkable by comparing the *copper*: a session that gained stage
tracks and also lost another net's hand-routed copper has not respected the
order, whatever the log says.  So the reading here is symmetric by construction
-- nets that vanish, lose length or lose vias are reported with the same weight
as nets that gain.

Session coordinates are in 0.1 um units -- ten times finer than the DSN's
microns -- so the divisor is 10000, not 1000.

Adapted from a measured pipeline; see vendor/PROVENANCE.md.  The source's
parser read every net name as if quoted and matched vias only without a
``(type ...)`` flag -- on bare-named nets it misattributed the net name to the
first quoted via padstack inside the body and missed typed vias entirely.  This
port reads names quoted *or* bare (:func:`text.read_token`) and counts typed
and untyped vias; the docstring says so because that defect is the reason
"no net lost copper" could not be left to the source reader.
"""

import collections
import math
import re

from .text import matching_paren, read_token

PATH = re.compile(r'\(path\s+(?:"([^"]*)"|(\S+))\s+([\d.]+)([^)]*)\)')
VIA = re.compile(r'\(via\s+(?:"[^"]*"|[^\s()]+)\s+(-?\d+)\s+(-?\d+)\b')


def _net_blocks(text):
    """``(name, body)`` for every net block inside the session's routes."""
    start = text.find('(routes')
    if start < 0:
        return
    at = text.find('(net ', start)
    while at != -1:
        end = matching_paren(text, at)
        name, _ = read_token(text, at + len('(net '))
        yield name, text[at:end]
        at = text.find('(net ', end)


def session_nets(text):
    """Per-net copper inventory of one session: length (mm), vias, segments.

    Measured per net, because a total that hides a swap is how "nothing lost"
    gets claimed over a session that both gained and lost.
    """
    nets = {}
    for name, body in _net_blocks(text):
        entry = nets.setdefault(name, {'length_mm': 0.0, 'vias': 0,
                                       'segments': 0})
        for match in PATH.finditer(body):
            nums = [float(v) for v in match.group(4).split()]
            pts = list(zip(nums[0::2], nums[1::2]))
            entry['length_mm'] += sum(
                math.hypot(b[0] - a[0], b[1] - a[1])
                for a, b in zip(pts, pts[1:])) / 10000.0
            entry['segments'] += max(len(pts) - 1, 0)
        entry['vias'] += len(VIA.findall(body))
    return nets


def sessions_differ(before, after, tolerance_mm=0.05):
    """Compare two sessions' per-net copper, catching loss as well as gain.

    Both arguments are :func:`session_nets` results.  Returns a dict with the
    per-net length deltas split into ``gained`` / ``lost`` (a delta inside
    ``tolerance_mm`` is layout noise, not copper moved), ``vias_delta`` per net,
    and the nets present on one side only.  Nothing is folded into totals --
    a total is where a swap hides.
    """
    nets = set(before) | set(after)
    gained, lost, vias_delta = {}, {}, {}
    for net in sorted(nets):
        b = before.get(net, {'length_mm': 0.0, 'vias': 0, 'segments': 0})
        a = after.get(net, {'length_mm': 0.0, 'vias': 0, 'segments': 0})
        delta = a['length_mm'] - b['length_mm']
        if delta > tolerance_mm:
            gained[net] = delta
        elif delta < -tolerance_mm:
            lost[net] = delta
        if a['vias'] != b['vias']:
            vias_delta[net] = a['vias'] - b['vias']
    return {
        'gained': gained,
        'lost': lost,
        'vias_delta': vias_delta,
        'new_nets': sorted(set(after) - set(before)),
        'vanished_nets': sorted(set(before) - set(after)),
    }

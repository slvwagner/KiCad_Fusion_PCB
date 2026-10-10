"""The correctness oracle: compare KiCad's own netlist against what we intended.

This is the trust anchor for the whole synthesizer.  A generated schematic is
only correct if KiCad's netlister, reading our emitted file, produces exactly the
connectivity the spec asked for.  That is genuinely independent evidence -- KiCad
parsed our bytes with its own grammar -- rather than our own reader agreeing with
our own writer.

Comparison is by **multiset**, not by count.  The source project learned this the
expensive way: *"Counts alone are insufficient evidence of a faithful
conversion."*  Two netlists with 2071 nodes each can still disagree about which
component is on which net, so :func:`compare` diffs the node multisets and
reports what is missing and what is extra.

Pin numbers are normalized through :func:`normalize_pin` because KiCad and other
tools spell multi-land pins differently (``6 EP`` versus ``6_EP``).  Normalizing
must be confined to comparison -- see the source project's rule that a
compatibility mapping "must never leak back into the user's upload profile".
"""

import collections
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

from .. import env

__all__ = ['Node', 'Netlist', 'Comparison', 'parse_netlist', 'compare', 'export_netlist',
           'normalize_pin', 'nodes_from_pairs']

# A netlist node is (net name, reference designator, pin number as spelled by KiCad).
Node = collections.namedtuple('Node', 'net ref pin')

_WHITESPACE_RUN = re.compile(r'\s+')

_KNOWN_ROOT = 'export'


class NetlistError(ValueError):
    """Raised when a netlist is not the KiCad export format."""


class Netlist:
    """A parsed KiCad netlist.

    ``nodes`` is a :class:`collections.Counter` of :class:`Node`, so duplicate
    identical nodes are preserved rather than collapsed -- a multiset, which is
    what makes "same counts, different contents" detectable.
    """

    def __init__(self, nodes, components, nets, tool=None, source=None):
        self.nodes = nodes
        self.components = components
        self.nets = nets
        self.tool = tool
        self.source = source

    def __repr__(self):
        return (f'Netlist(nodes={sum(self.nodes.values())}, nets={len(self.nets)}, '
                f'components={len(self.components)}, tool={self.tool!r})')

    @property
    def node_count(self):
        return sum(self.nodes.values())

    def components_on(self, net):
        """Every (ref, pin) attached to ``net``."""
        return {(node.ref, node.pin) for node in self.nodes if node.net == net}


class Comparison:
    """The difference between an expected and an actual netlist."""

    def __init__(self, missing, extra, component_diffs):
        self.missing = missing
        self.extra = extra
        self.component_diffs = component_diffs

    @property
    def ok(self):
        return not (self.missing or self.extra or self.component_diffs)

    def summary(self):
        if self.ok:
            return 'netlist matches'
        parts = []
        if self.missing:
            parts.append(f'{len(self.missing)} node(s) missing')
        if self.extra:
            parts.append(f'{len(self.extra)} node(s) extra')
        if self.component_diffs:
            parts.append(f'{len(self.component_diffs)} component value/footprint difference(s)')
        return '; '.join(parts)

    def report(self, limit=20):
        """A human-readable diff, truncated so a large mismatch stays readable."""
        lines = [self.summary()]
        for label, items in (('missing', self.missing), ('extra', self.extra)):
            for node, count in sorted(items.items())[:limit]:
                suffix = f' x{count}' if count > 1 else ''
                lines.append(f'  {label}: {node.net} <{node.ref}.{node.pin}>{suffix}')
            if len(items) > limit:
                lines.append(f'  ... and {len(items) - limit} more {label}')
        for ref, diff in sorted(self.component_diffs.items())[:limit]:
            lines.append(f'  changed: {ref} {diff}')
        return '\n'.join(lines)


def normalize_pin(pin):
    """Canonical spelling of a pin number for comparison.

    ``6 EP`` and ``6_EP`` name the same land.  Interior whitespace becomes a
    single underscore; leading and trailing whitespace is dropped.
    """
    if pin is None:
        return ''
    return _WHITESPACE_RUN.sub('_', pin.strip())


def parse_netlist(source):
    """Parse a KiCad ``sch export netlist`` XML document.

    ``source`` may be a path, raw bytes, or the XML text itself.  A ``str`` is
    treated as text when it begins with ``<`` and as a path otherwise, so both
    ``parse_netlist(some_path)`` and ``parse_netlist(subprocess_output)`` work
    without the caller having to say which it has.
    """
    if isinstance(source, (bytes, bytearray)):
        root = ET.fromstring(source)
    elif isinstance(source, Path):
        root = ET.parse(str(source)).getroot()
    elif isinstance(source, str):
        if source.lstrip('﻿ \t\r\n').startswith('<'):
            root = ET.fromstring(source)
        else:
            root = ET.parse(source).getroot()
    else:
        raise TypeError(f'cannot read a netlist from {type(source).__name__}')
    if root.tag != _KNOWN_ROOT:
        raise NetlistError(f'not a KiCad netlist export: root element is <{root.tag}>')

    tool = None
    design = root.find('design')
    if design is not None:
        tool = design.findtext('tool')

    components = {}
    for comp in root.findall('components/comp'):
        ref = comp.get('ref')
        if not ref:
            continue
        components[ref] = {
            'value': (comp.findtext('value') or '').strip(),
            'footprint': (comp.findtext('footprint') or '').strip(),
        }

    nodes = collections.Counter()
    nets = {}
    for net in root.findall('nets/net'):
        name = net.get('name')
        if name is None:
            continue
        attached = set()
        for node in net.findall('node'):
            ref = node.get('ref')
            if not ref:
                continue
            pin = normalize_pin(node.get('pin'))
            nodes[Node(name, ref, pin)] += 1
            attached.add((ref, pin))
        nets[name] = attached

    return Netlist(nodes, components, nets, tool=tool)


def nodes_from_pairs(pairs):
    """Build a node multiset from ``(net, ref, pin)`` triples.

    The spec side of a comparison goes through here, so a spec and a netlist are
    compared in the same normalized form.
    """
    counter = collections.Counter()
    for net, ref, pin in pairs:
        counter[Node(net, ref, normalize_pin(pin))] += 1
    return counter


def compare(expected, actual, check_components=True):
    """Diff two netlists by node multiset, and optionally by component metadata.

    ``expected`` and ``actual`` may each be a :class:`Netlist` or a path.
    """
    if not isinstance(expected, Netlist):
        expected = parse_netlist(expected)
    if not isinstance(actual, Netlist):
        actual = parse_netlist(actual)

    missing = expected.nodes - actual.nodes
    extra = actual.nodes - expected.nodes

    diffs = {}
    if check_components:
        for ref in sorted(set(expected.components) & set(actual.components)):
            want = expected.components[ref]
            got = actual.components[ref]
            changed = {k: (want[k], got[k]) for k in want if want[k] != got[k]}
            if changed:
                diffs[ref] = changed

    return Comparison(missing, extra, diffs)


def export_netlist(schematic, output, cli=None):
    """Run ``kicad-cli sch export netlist`` for ``schematic`` into ``output``.

    Returns the subprocess exit code; 0 means the export succeeded.  A non-zero
    code is a tooling failure, not a netlist mismatch -- see the source project's
    rule that exit 5 means findings while anything else is a crash.
    """
    command = [
        str(cli or env.kicad_cli()),
        'sch', 'export', 'netlist',
        '--format', 'kicadxml',
        '--output', str(output),
        str(schematic),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=300)
    return result.returncode, result.stdout, result.stderr

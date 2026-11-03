"""DSN rewriting: which nets a routing stage may touch, and which class owns them.

Both tools take the *policy* as a parameter -- a predicate or a rank function --
because the policy is the design decision.  What the source scripts baked in as
board knowledge (a fixed rank table, one board's net names) is here the caller's
argument; what they measured about the router's behaviour is kept in the
docstrings, because that is what transfers.

Adapted from a measured pipeline; see vendor/PROVENANCE.md.
"""

import re
from collections import defaultdict

from . import AutorouteError
from .text import matching_paren, read_token

NET_WITH_PINS = re.compile(r'\(net\s+(?:"([^"]+)"|([^\s()]+))\s*\(pins\s[^)]*\)\s*\)')


def stage_by_pins(text, keep, strip_wiring=False, protect_existing=True):
    """Cut a DSN down to the nets one routing stage may route.

    ``keep`` -- callable ``(net_name) -> bool`` -- is where the stage decision
    lives in this port; the source consulted a board-specific rank table instead.

    Why surgery instead of freerouting's own ``-inc`` switch: ``-inc`` excludes
    nets from autorouting but *not* from the fanout pre-pass, so the excluded
    pins keep being fanned, never complete, and the fanout stage never converges
    (measured on a live run: passes still climbing at eight where the board
    converged in five unexcluded).  Here a net outside the stage keeps its entry
    and its copper but loses its pins: nothing to connect, nothing to fan out,
    and every pad stays a physical obstacle.

    ``protect_existing`` rewrites ``(type route)`` to ``(type protect)`` for all
    pre-existing wiring.  That is not an optimisation: measured with it left
    alone, the optimizer's trace normalisation split and re-merged pin-less
    wires and broke them (one staged run closed 8 connections and opened 8
    others).  A routing pass adds to the board; it does not get to rewrite it.

    ``strip_wiring`` empties the ``(wiring ...)`` section.  Required whenever the
    previous stage's session is passed back with ``-de``: the router *appends*
    the session to the DSN's wiring, and the session already contains it, so the
    board ends up with every track twice (measured: 1025 -> 3004 tracks).

    Returns ``(new_text, stats)``; stats names every net kept and dropped, so the
    caller can report the stage it actually built rather than the one it meant.
    """
    kept, dropped = [], []

    def rewrite(match):
        name = match.group(1) if match.group(1) is not None else match.group(2)
        if keep(name):
            kept.append(name)
            return match.group(0)
        dropped.append(name)
        return f'(net "{name}")'

    out = NET_WITH_PINS.sub(rewrite, text)
    protected = 0
    if protect_existing:
        out, protected = re.subn(r'\(type route\)', '(type protect)', out)

    wires_stripped = 0
    if strip_wiring:
        try:
            start = out.index('(wiring')
        except ValueError:
            raise AutorouteError('no (wiring ...) section to strip') from None
        end = matching_paren(out, start)
        wires_stripped = out[start:end].count('(wire ')
        out = out[:start] + '(wiring\n  )' + out[end:]

    stats = {'kept': kept, 'dropped': dropped, 'protected': protected,
             'wires_stripped': wires_stripped}
    return out, stats


def split_classes(text, rank, class_names=None, allow_degenerate=False):
    """Split every net class into one class per rank, rules carried verbatim.

    ``rank`` -- callable ``(net_name) -> rank_key`` -- is the classless board's
    whole routing order in one function; the source hardcoded a net-name table,
    and this parameter is what that table became.  ``class_names`` maps rank keys
    to class labels (default ``RANK_<key>``).

    The class rules (``(circuit ...)`` and anything else in the tail) are copied
    verbatim into every derived class, so splitting classes changes which nets a
    stage may route and *nothing* about width, clearance or via.  Two source
    classes disagreeing about their rules is not silently flattened: that raises.

    A rank that puts every net in one bucket is refused: a priority key that
    returns a constant *looks* like it ran.  Pass ``allow_degenerate`` for the
    one-net case that buckets honestly.

    Returns ``(new_text, stats)`` with the member count per derived class.
    """
    class_spans = []
    at = 0
    while True:
        at = text.find('(class ', at)
        if at < 0:
            break
        class_spans.append((at, matching_paren(text, at)))
        at += len('(class ')
    if not class_spans:
        raise AutorouteError('no (class ...) block in this DSN')

    # Members are the tokens between the class name and the first child group;
    # everything from that first child on (including the closing paren) is the
    # rules tail, copied into every derived class unchanged.
    members = []
    tails = set()
    tail = None
    for start, end in class_spans:
        block = text[start:end]
        _, body_at = read_token(block, len('(class '))    # the class name
        child_at = block.index('(', body_at)
        block_tail = block[child_at:]
        tails.add(block_tail.rstrip())
        tail = block_tail.rstrip()
        head = block[body_at:child_at]
        # findall yields '' for the unmatched side of the alternation, so the
        # pick is ``or``, not an ``is None`` test -- an empty first group for a
        # bare name must still yield the bare name.
        members.extend(first or bare for first, bare in
                       re.findall(r'"((?:[^"\\]|\\.)*)"|([^\s()]+)', head))
    if len(tails) > 1:
        raise AutorouteError('source classes carry different rules; splitting '
                             'would silently flatten them -- split by hand')

    buckets = defaultdict(list)
    for name in members:
        buckets[rank(name)].append(name)
    if len(buckets) == 1 and len(members) > 1 and not allow_degenerate:
        raise AutorouteError('degenerate rank: every net in one class -- a '
                             'constant rank key looks identical to a correct '
                             'one, so it is refused; pass allow_degenerate '
                             'only if one class is what you meant')
    names = class_names or {}
    stats = {'classes': {}, 'nets': len(members)}

    lines = []
    for key in sorted(buckets, key=str):
        label = names.get(key, f'RANK_{key}').replace(' ', '_')
        lines.append(f'    (class {label}')
        for name in sorted(buckets[key]):
            lines.append(f'      "{name}"')
        lines.append(tail)
        stats['classes'][label] = len(buckets[key])

    start = class_spans[0][0]
    end = class_spans[-1][1]
    between = text[class_spans[0][1]:class_spans[-1][0]] if len(class_spans) > 1 else ''
    if between.strip():
        raise AutorouteError('content between class blocks would be lost')
    out = text[:start].rstrip(' \t') + '\n' + '\n'.join(lines) + text[end:]
    return out, stats


def widen_class(text, label, width):
    """Raise one DSN class's ``(rule (width ...))`` to ``width`` -- widening only.

    A routing profile may ask the router for wider copper than the board's
    floor (a power rail), never for narrower: a narrower class would be a
    relaxed rule handed to the router behind the board's back, so it raises.
    Clearance and via are left exactly as exported.  ``width`` is in DSN
    units.  Returns ``(new_text, previous_width)``.
    """
    at = 0
    while True:
        at = text.find('(class ', at)
        if at < 0:
            raise AutorouteError('no DSN class named ' + label)
        end = matching_paren(text, at)
        name, _ = read_token(text, at + len('(class '))
        if name == label:
            break
        at = end
    block = text[at:end]
    match = re.search(r'\(width\s+([0-9.]+)\)', block)
    if match is None:
        raise AutorouteError('class %s carries no (width ...) rule' % label)
    previous = float(match.group(1))
    if width < previous:
        raise AutorouteError('class %s would narrow from %s to %s; a routing '
                             'profile may only widen' % (label, previous, width))
    block = block[:match.start(1)] + ('%g' % width) + block[match.end(1):]
    return text[:at] + block + text[end:], previous

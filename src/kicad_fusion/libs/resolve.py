"""Resolve a spec's parts to library symbols, and say what was rejected.

Two rules shape this module.

**Never guess.**  A part is identified by an explicit symbol, by a manufacturer part
number through the project's MPN map, or by a search hint.  The three are tried in
that order, and the search hint is the only one allowed to be clever -- so it is the
one required to be honest: it reports every candidate it found, ranked, and if more
than one scores equally it picks *none* and raises a finding.  A wrong symbol that
resolves silently is worse than an unresolved part, because everything downstream
would then faithfully agree with it.

**Say what was rejected, not just what was chosen.**  The report names every candidate
that was considered and turned down, with the reason.  That is the anti-plausibility
device for this stage: a report listing only successes cannot be audited, and "it
resolved" would be indistinguishable from "it resolved correctly".

Precedence, and which selectors were present but unused, are both recorded -- a
precedence decision that is not visible is one that cannot be argued with.

Cost note: the `hint:` selector is the only one that searches, and it reads every
symbol in the corpus (about 30 s against the pinned libraries).  A spec that names
symbols or MPNs never pays it.
"""

from pathlib import Path

from .. import env, evidence
from ..ir import spec as spec_module
from . import redraw
from .footprint_index import FootprintIndex
from .symbol_index import SymbolIndex

__all__ = ['ResolutionError', 'resolve', 'symbol_index_for', 'intended_nodes',
           'selectors_of', 'load_mpn_map']

_SELECTOR_ORDER = ('symbol', 'mpn', 'hint')


class ResolutionError(RuntimeError):
    """Raised when resolution cannot run at all -- a bad spec, or an unreadable map."""


def symbol_index_for(spec, symbols=None):
    """The symbol index a spec should be resolved against.

    KiCad's own libraries, plus whatever libraries the spec names.  A spec that needs
    a part KiCad does not ship -- a specific BGA, a part from a converted design -- has
    to be able to say where it lives, and that is project data, not something to be
    guessed at or baked into this package.  A path that does not exist is refused here
    rather than surfacing later as an unexplained "no such symbol".
    """
    if symbols is not None:
        return symbols
    paths = list(env.symbol_libraries())
    for entry in spec.get('libs') or ():
        path = Path(entry)
        if not path.is_absolute() and spec.get('path'):
            path = Path(spec['path']).parent / entry
        if not path.is_file():
            raise ResolutionError(f'the spec names a symbol library that is not '
                                  f'there: {path}')
        paths.append(path)
    return SymbolIndex(paths)


def selectors_of(component):
    """Which selectors a component carries, in precedence order."""
    return [name for name in _SELECTOR_ORDER if component.get(name) is not None]


def resolve(spec, symbols=None, footprints=None, mpn_map=None):
    """Resolve every component in ``spec``.  Returns the report dict.

    A plain dict, JSON-serialisable: the live ``SymbolDef`` objects -- which hold a
    parsed s-expression tree each -- are kept out of it deliberately.  The report is
    always returned, even when ``ok`` is false; a caller that only ever got an
    exception would learn nothing about *which* parts failed.
    """
    if not isinstance(spec, dict) or 'components' not in spec:
        raise ResolutionError('not a spec: no components')
    symbols = symbol_index_for(spec, symbols)
    footprints = footprints if footprints is not None else FootprintIndex()
    if mpn_map is None:
        mpn_map = load_mpn_map(spec)

    components, candidates, findings, live = {}, {}, [], {}
    for component in spec['components']:
        ref = component['ref']
        record, considered, problems, definition = _resolve_component(
            component, symbols, footprints, mpn_map)
        components[ref] = record
        candidates[ref] = considered
        findings.extend(problems)
        if definition is not None:
            live[ref] = definition

    nets, net_findings = _resolve_nets(spec, components, live)
    findings.extend(net_findings)

    # A component is unresolved if anything about it is still a finding, including
    # a pin on one of its nets -- so this is computed last, not at the moment the
    # symbol was chosen.
    troubled = {finding['ref'] for finding in findings}
    for ref, record in components.items():
        record['ok'] = ref not in troubled

    rejected = [{'ref': ref, 'candidate': item['candidate'], 'why': item['why']}
                for ref, block in candidates.items()
                for key in _SELECTOR_ORDER if block.get(key)
                for item in block[key].get('rejected', [])]

    return {
        'spec': _spec_identity(spec),
        'tool': {
            'kicad_version': env.kicad_version(),
            'symbol_library_count': symbols.library_count,
            'footprint_library_count': footprints.library_count,
            'mpn_map_entries': len(mpn_map),
        },
        'components': components,
        'candidates': candidates,
        'nets': nets,
        'rejected': rejected,
        'findings': findings,
        'ok': not findings,
    }


def _spec_identity(spec):
    identity = {'path': spec.get('path')}
    if spec.get('path'):
        try:
            identity['sha256'] = evidence.digest(Path(spec['path']))
        except (OSError, evidence.EvidenceError):
            identity['sha256'] = None
    return identity


def load_mpn_map(spec):
    """Read the project's MPN map, or return ``{}`` when there is not one.

    A missing map is not an error in itself: a spec that names every symbol explicitly
    needs no map.  It becomes a finding later, per component, if a part asked for an
    MPN and the map could not answer.
    """
    name = spec.get('mpn_map')
    if not name or not spec.get('path'):
        return {}
    path = Path(spec['path']).parent / name
    if not path.is_file():
        return {}
    try:
        mapping = spec_module.parse_document(path.read_text(encoding='utf-8'), source=str(path))
    except (OSError, spec_module.SpecError) as error:
        raise ResolutionError(f'{path}: {error}') from None
    if not isinstance(mapping, dict):
        raise ResolutionError(f'{path}: expected a mapping of MPN to library symbol')
    for key, value in mapping.items():
        if not isinstance(value, str):
            raise ResolutionError(f'{path}: {key} must map to a "Library:Symbol" string')
    return mapping


def _resolve_component(component, symbols, footprints, mpn_map):
    """Returns ``(record, considered, findings, definition)``."""
    ref = component['ref']
    record = {
        'ref': ref,
        'value': component.get('value'),
        'unit': component.get('unit', 1),
        # None, not 0, when the spec said nothing: placement supplies a rotation
        # of its own for a part on a ring, and a default of 0 here would shadow it.
        'rotate': component.get('rotate'),
        'mirror': component.get('mirror'),
        'near': component.get('near'),
        'around': component.get('around'),
        'merge_units': bool(component.get('merge_units')),
        'supply': bool(component.get('supply')),
        'lib_id': None,
        'footprint': None,
        'pins': {},              # pin name -> number, for a human reading the report
        'pin_numbers': [],       # every pin in the unit, named or not
        'hidden_power_pins': [],
        'footprint_pads': [],
        'unmatched_pins': [],
        'selectors_present': selectors_of(component),
        'selector_used': None,
        'ok': False,
    }
    findings = []

    lib_id, considered, problems = _choose_library_id(component, symbols, mpn_map)
    findings.extend(problems)
    if lib_id is None:
        return record, considered, findings, None

    definition = symbols.get(lib_id)
    if definition is None:
        findings.append({'ref': ref, 'kind': 'no-such-symbol',
                         'detail': f'{lib_id} is not in the installed libraries'})
        return record, considered, findings, None

    # A component may ask to be drawn as one symbol instead of the units the library
    # ships.  Applied *here* rather than at the emitter, because it decides which pins
    # exist: a 196-pin part whose units stay separate resolves to the 32 pins of unit 1
    # and reports the other 164 as "no such pin".
    definition = redraw.for_component(record, definition)

    unit = record['unit']
    pins = [pin for pin in definition.pins if pin.unit in (0, unit)]
    record['lib_id'] = lib_id
    record['selector_used'] = _selector_used(component, considered)
    record['pin_numbers'] = [pin.number for pin in pins]
    record['pins'] = {pin.name: pin.number for pin in pins if pin.name}
    record['hidden_power_pins'] = [pin.number for pin in symbols.hidden_power_pins(lib_id)]

    footprint_id = component.get('footprint')
    if footprint_id:
        record['footprint'] = footprint_id
        pads = footprints.pads(footprint_id)
        if not pads:
            findings.append({'ref': ref, 'kind': 'no-such-footprint',
                             'detail': f'{footprint_id} is not in the installed libraries'})
        else:
            record['footprint_pads'] = list(pads)
            missing = sorted(set(record['pin_numbers']) - set(pads))
            record['unmatched_pins'] = missing
            if missing:
                # Nothing downstream reports this.  The pin has no land to fail to
                # reach, so it is not an unconnected item and DRC stays clean.
                findings.append({
                    'ref': ref, 'kind': 'pin-without-pad',
                    'detail': f'{lib_id} declares pin(s) {", ".join(missing)} that '
                              f'{footprint_id} has no pad for; the part cannot be '
                              f'soldered and DRC will not say so'})

    return record, considered, findings, definition


def _selector_used(component, considered):
    for name in _SELECTOR_ORDER:
        if component.get(name) is not None and considered.get(name) is not None:
            return name
    return None


def _choose_library_id(component, symbols, mpn_map):
    """The precedence chain, with every candidate it passed over recorded."""
    ref = component['ref']
    considered = {name: None for name in _SELECTOR_ORDER}
    findings = []

    if component.get('symbol'):
        wanted = str(component['symbol'])
        considered['symbol'] = {'asked': wanted, 'rejected': []}
        if symbols.has(wanted):
            return wanted, considered, findings
        elsewhere = _same_name_elsewhere(symbols, wanted)
        considered['symbol']['rejected'] = elsewhere
        findings.append({'ref': ref, 'kind': 'no-such-symbol',
                         'detail': f'symbol {wanted} is not installed'
                                   + (f'; the same name exists in {len(elsewhere)} '
                                      f'other library(ies)' if elsewhere else '')})

    if component.get('mpn'):
        wanted = str(component['mpn'])
        block = {'asked': wanted, 'map_hit': wanted in mpn_map, 'rejected': []}
        considered['mpn'] = block
        if wanted in mpn_map:
            return mpn_map[wanted], considered, findings
        # Not in the map.  Report what the corpus does offer for this number, as
        # considered-and-rejected: a bare "not mapped" invites someone to guess.
        block['rejected'] = _matches_in_corpus(symbols, wanted)
        findings.append({'ref': ref, 'kind': 'mpn-not-mapped',
                         'detail': f'MPN {wanted} is not in the project MPN map'})

    if component.get('hint'):
        wanted = str(component['hint'])
        ranked = _rank_candidates(symbols, wanted)
        top = [item for item in ranked if item['score'] == ranked[0]['score']] if ranked else []
        considered['hint'] = {'asked': wanted, 'ranked': ranked,
                              'rejected': ranked[1:]}
        if len(top) == 1:
            return top[0]['candidate'], considered, findings
        if not top:
            findings.append({'ref': ref, 'kind': 'hint-found-nothing',
                             'detail': f'hint {wanted!r} matched no symbol in the corpus'})
        else:
            findings.append({'ref': ref, 'kind': 'ambiguous-hint',
                             'detail': f'hint {wanted!r} scored equally for '
                                       f'{len(top)} symbols: '
                                       + ', '.join(item['candidate'] for item in top[:6])})

    if not selectors_of(component):
        findings.append({'ref': ref, 'kind': 'no-selector',
                         'detail': 'no symbol, mpn or hint to identify the part by'})
    return None, considered, findings


def _same_name_elsewhere(symbols, wanted):
    """Symbols with the same name in other libraries -- the likely typo."""
    _, _, name = str(wanted).partition(':')
    if not name:
        return []
    found = [{'candidate': f'{nick}:{name}', 'why': 'same symbol name, different library'}
             for nick in symbols.library_names()
             if f'{nick}:{name}' != wanted and name in symbols.names(nick)]
    return sorted(found, key=lambda item: item['candidate'])


def _matches_in_corpus(symbols, query, limit=10):
    """Symbols whose name or metadata mentions ``query``.  Reported, never chosen."""
    needle = query.lower()
    found = []
    for nick in symbols.library_names():
        for name in symbols.names(nick):
            candidate = f'{nick}:{name}'
            if needle in name.lower():
                found.append({'candidate': candidate,
                              'why': f'the symbol name mentions {query!r}'})
                continue
            definition = symbols.get(candidate)
            if definition is None:
                continue
            text = ' '.join(str(value) for value in definition.properties.values()
                            if isinstance(value, str)).lower()
            if needle in text:
                found.append({'candidate': candidate,
                              'why': f'the symbol metadata mentions {query!r}'})
    return sorted(found, key=lambda item: item['candidate'])[:limit]


def _rank_candidates(symbols, query, limit=10):
    """Rank every symbol in the corpus against a hint.

    Slow on purpose-made grounds: it is the fallback nobody should need, and a fast
    fuzzy match here would be a fast wrong answer.  Every entry carries a ``why`` so a
    rejected candidate reads the same whether it was turned down by the symbol, MPN or
    hint selector -- one shape for the report, not three.
    """
    needle = query.lower()
    ranked = []
    for nick in symbols.library_names():
        for name in symbols.names(nick):
            definition = symbols.get(f'{nick}:{name}')
            if definition is None:
                continue
            score = _score(name, definition.properties, needle)
            if score:
                ranked.append({'candidate': f'{nick}:{name}', 'score': score,
                               'why': f'scored {score} against the hint'})
    ranked.sort(key=lambda item: (-item['score'], item['candidate']))
    return ranked[:limit]


def _score(name, properties, needle):
    """A crude, explainable score.

    Deterministic ordering matters more than finesse, because an equal score is a
    refusal rather than a coin toss -- so the scoring is deliberately too simple to
    be subtly wrong.
    """
    score = 0
    lowered = name.lower()
    if lowered == needle:
        score += 100
    elif needle in lowered:
        score += 50
    for key in ('ki_keywords', 'Description', 'Value'):
        raw = properties.get(key)
        if isinstance(raw, str) and needle in raw.lower():
            score += 20 if key == 'ki_keywords' else 10
    return score


def _resolve_nets(spec, components, live):
    """Bind each ``REF.PIN`` terminal to a real pin number, by number then name."""
    nets = []
    findings = []
    for net in spec['nets']:
        name = net['name']
        terminals = []
        ok = True
        for token in net['terminals']:
            ref, _, pin_token = str(token).partition('.')
            definition = live.get(ref)
            if definition is None:
                # The component did not resolve, and that failure is already a finding
                # naming the ref.  Re-reporting it once per terminal would bury the
                # cause under its symptoms, so the terminal is left visibly unbound
                # and the finding count stays honest about how many things are wrong.
                terminals.append({'ref': ref, 'pin': pin_token, 'number': None})
                ok = False
                continue
            record = components[ref]
            pins = [pin for pin in definition.pins if pin.unit in (0, record['unit'])]
            matched = ([pin.number for pin in pins if pin.number == pin_token]
                       or [pin.number for pin in pins if pin.name == pin_token]
                       or [pin.number for pin in pins if pin_token in pin.alternates])
            if len(matched) == 1:
                terminals.append({'ref': ref, 'pin': pin_token, 'number': matched[0]})
            else:
                terminals.append({'ref': ref, 'pin': pin_token, 'number': None})
                ok = False
                findings.append({
                    'ref': ref,
                    'kind': 'pin-ambiguous' if matched else 'no-such-pin',
                    'detail': f'{name}: {token} matches '
                              + (f'{len(matched)} pins' if matched
                                 else f'none of {record["pin_numbers"]}')})
        nets.append({'name': name, 'supply': bool(net.get('supply')),
                     'terminals': terminals, 'ok': ok})
    return nets, findings


def intended_nodes(result):
    """``[(net, ref, pin_number)]`` for the parity oracle, from a resolution report.

    This is the spec's intended connectivity expressed in the terms KiCad's netlister
    will report it in -- the thing the oracle is handed as *expected*.
    """
    nodes = []
    for net in result['nets']:
        for terminal in net['terminals']:
            if terminal['number'] is not None:
                nodes.append((net['name'], terminal['ref'], terminal['number']))
    return nodes

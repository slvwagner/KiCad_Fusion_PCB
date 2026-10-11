"""Turn a resolved spec into sheets: what goes on which sheet, and what joins what.

Thin on purpose.  In this milestone the spec *is* the netlist, so partitioning is
bookkeeping and validation rather than search -- the sheet is the whole design and
the interesting partitioning work is Phase 6's.  What it does do is refuse to pass on
anything it cannot vouch for, so the stages after it can assume a well-formed shape
instead of re-checking one.
"""

__all__ = ['PartitionError', 'partition']


class PartitionError(RuntimeError):
    """Raised when a resolved spec cannot be arranged into sheets."""


def partition(spec, resolution):
    """Group a spec's components and nets into sheets.

    Returns ``{'sheets': [...], 'incidence': {ref: [net, ...]}}``.  The incidence map
    exists so placement can group a part with the part it is told to sit near.
    """
    if not resolution.get('ok'):
        raise PartitionError('the spec did not resolve, so there is nothing to '
                            'partition')

    components = resolution['components']
    nets = []
    for net in resolution['nets']:
        terminals = []
        for terminal in net['terminals']:
            if terminal['number'] is None:
                raise PartitionError(
                    f'{net["name"]}: {terminal["ref"]}.{terminal["pin"]} has no pin '
                    f'number, so no wire could be drawn to it')
            terminals.append({'ref': terminal['ref'], 'pin': terminal['pin'],
                              'number': terminal['number']})
        nets.append({'name': net['name'], 'supply': net['supply'],
                     'terminals': terminals})

    # One pin belongs to exactly one net.  Two nets claiming the same pin is a short
    # written into the spec, and no later stage could tell it apart from a mistake.
    owner = {}
    for net in nets:
        for terminal in net['terminals']:
            key = (terminal['ref'], terminal['number'])
            if key in owner:
                raise PartitionError(
                    f'{terminal["ref"]} pin {terminal["number"]} is on two nets, '
                    f'{owner[key]!r} and {net["name"]!r}')
            owner[key] = net['name']

    incidence = {ref: [] for ref in sorted(components)}
    for net in nets:
        for terminal in net['terminals']:
            incidence[terminal['ref']].append(net['name'])
    for ref in incidence:
        incidence[ref] = sorted(set(incidence[ref]))

    return {
        'sheets': [{'name': spec['project'],
                    'components': sorted(components),
                    'nets': nets}],
        'incidence': incidence,
    }

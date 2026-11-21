"""Which design elements a requirement *names*, read literally from its text.

A project specification may carry no allocation table.  Until it does, the only
honest link between a requirement and the design is the text itself: a
reference designator that occurs literally in the statement or in a
verification criterion and exists in the bound design.  That is what this
module finds, and it is all it finds -- the result is "named in the requirement
text", never an approved allocation, and a requirement that names nothing links
to nothing.

Matching is literal and bounded: a reference matches only where it is not
adjacent to a letter, digit, ``_`` or ``$``, so ``J1`` does not match inside
``J10`` and a reference such as ``U$1`` is matched as written.  Nets are not
linked: the viewers select components only.
"""
import re

_EDGE = r'A-Za-z0-9_$'


def _pattern(reference):
    return re.compile('(?<![' + _EDGE + '])' + re.escape(reference) + '(?![' + _EDGE + '])')


def named_elements(rows, references):
    """``{requirement id: [{'reference', 'fields'}]}`` for every row, in row order.

    ``rows`` are ``project_spec`` rows; ``references`` the designators that
    exist in the design.  ``fields`` says where the name was found
    (``statement`` and/or ``criterion``).  References come back in the order
    given, deduplicated; a row that names nothing maps to ``[]``.
    """
    ordered = []
    for reference in references:
        if isinstance(reference, str) and reference and reference not in ordered:
            ordered.append(reference)
    patterns = [(reference, _pattern(reference)) for reference in ordered]
    result = {}
    for row in rows:
        texts = (('statement', row.get('statement') or ''),
                 ('criterion', '\n'.join(c.get('criterion') or ''
                                         for c in row.get('criteria') or [])))
        named = []
        for reference, pattern in patterns:
            fields = [name for name, text in texts if pattern.search(text)]
            if fields:
                named.append({'reference': reference, 'fields': fields})
        result[row['id']] = named
    return result


def reverse_index(named):
    """``{reference: [requirement ids]}``, ids in row order."""
    index = {}
    for ident, entries in named.items():
        for entry in entries:
            index.setdefault(entry['reference'], []).append(ident)
    return index

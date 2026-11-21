"""Which decisions and owner statements a requirement row *cites*, read literally.

Three links, each exactly as strong as what is written in the specification:

- **decision**: a row cites a decision when its ``source.ref`` holds that
  decision's identifier, character for character.  A decision named only in a
  rationale sentence is not a citation.
- **record**: a row cites a bound document as a whole when its ``source.ref``
  holds the identifier of an entry of the specification's ``references`` list
  whose ``path`` ends in the bound file's name.  That is a link to the file,
  not to one decision or one statement in it.
- **statement**: a row names statement N of a later-statements addendum when
  its statement, rationale or supersession reason says ``addendum N`` or
  ``statement N`` (also ``N and M``, ``N, M and K``, ``N to M``) and N is a
  number of the bound list.  This is a reading of prose, labelled as such on
  the page: *named in the row's text*, never an approved trace.

Nothing is inferred beyond these: a row that cites nothing links to nothing.
"""
import re

STATEMENT_BASIS = "named in the row's text as 'addendum N' or 'statement N' (not an approved trace)"
_CITATION = re.compile(r'\b(?:addendum|statements?)\s+(\d+(?:\s*(?:,|and|to)\s*\d+)*)', re.I)


def decision_links(rows, decision_ids):
    """``{requirement id: [decision ids]}`` in ``source.ref`` order, for every row."""
    known = set(decision_ids)
    return {row['id']: [ref for ref in dict.fromkeys(row.get('refs') or []) if ref in known]
            for row in rows}


def document_refs(references, file_name):
    """Identifiers of the ``references`` entries whose ``path`` ends in ``file_name``."""
    if not file_name:
        return []
    out = []
    for entry in references or []:
        path = (entry.get('path') or '').replace('\\', '/')
        if path and path.rsplit('/', 1)[-1] == file_name and entry.get('id'):
            out.append(entry['id'])
    return out


def record_links(rows, reference_ids):
    """``[requirement ids]`` whose ``source.ref`` holds one of ``reference_ids``."""
    known = set(reference_ids)
    return [row['id'] for row in rows if known.intersection(row.get('refs') or [])]


def cited_numbers(text):
    """Statement numbers cited in ``text``, as strings, in order of first mention."""
    numbers = []
    for match in _CITATION.finditer(text or ''):
        tokens = re.findall(r'\d+|to', match.group(1))
        index = 0
        while index < len(tokens):
            if tokens[index] == 'to':
                index += 1
                continue
            value = int(tokens[index])
            if index + 2 < len(tokens) and tokens[index + 1] == 'to':
                last = int(tokens[index + 2])
                span = range(value, last + 1) if last >= value else [value, last]
                index += 3
            else:
                span = [value]
                index += 1
            for number in span:
                if str(number) not in numbers:
                    numbers.append(str(number))
    return numbers


def statement_links(rows, numbers):
    """``{requirement id: [statement numbers]}`` for every row, numbers that exist only."""
    known = set(numbers)
    result = {}
    for row in rows:
        superseded = row.get('superseded') or {}
        text = '\n'.join((row.get('statement') or '', row.get('rationale') or '',
                          superseded.get('reason') or ''))
        result[row['id']] = [number for number in cited_numbers(text) if number in known]
    return result


def reverse(links):
    """``{target: [requirement ids]}`` of a ``{requirement id: [targets]}`` map, in row order."""
    index = {}
    for ident, targets in links.items():
        for target in targets:
            index.setdefault(target, []).append(ident)
    return index

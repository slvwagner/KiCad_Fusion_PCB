"""Read a small, stated subset of Markdown into blocks a page can draw as text.

For records written for a person (a decision record, a statement list) that a
page shows read-only.  The result is data, never markup: the page builds its
own nodes from it, so nothing in a record can become an element.

Blocks, in document order::

    {'type': 'heading', 'level': 1..6, 'spans': [...], 'line': n}
    {'type': 'p', 'spans': [...], 'line': n}
    {'type': 'table', 'header': [[...]], 'rows': [[[...]]], 'line': n}
    {'type': 'list', 'ordered': bool, 'items': [[...]], 'line': n}

``spans`` is a list of ``[text, style]`` with style ``''``, ``'b'`` (bold),
``'i'`` (emphasis) or ``'c'`` (code).  What is read: ATX headings, paragraphs
(consecutive lines joined by one space), pipe tables with a delimiter row,
``-``/``*`` and ``1.`` lists whose items may continue on indented lines, and a
``---`` rule (dropped).  Nothing else is interpreted: a link, an image, a
nested list or raw HTML stays the text it was written as.  A table whose row
has another cell count than its header is a ``ValueError`` -- a table drawn
with a cell missing reads as a complete one.
"""
import re

_INLINE = re.compile(r'(\*\*.+?\*\*|`[^`]+`|(?<![\w*])\*(?!\s)[^*]+?(?<!\s)\*(?![\w*]))')
_ITEM = re.compile(r'(\s*)(?:([-*])|(\d+)[.)])\s+(.*)$')


def spans(text):
    """``[[text, style]]`` for one line of inline Markdown; adjacent plain text is one span."""
    out = []
    for part in _INLINE.split(text):
        if not part:
            continue
        if part.startswith('**') and part.endswith('**') and len(part) > 4:
            out.append([part[2:-2], 'b'])
        elif part.startswith('`') and part.endswith('`') and len(part) > 2:
            out.append([part[1:-1], 'c'])
        elif part.startswith('*') and part.endswith('*') and len(part) > 2:
            out.append([part[1:-1], 'i'])
        elif out and out[-1][1] == '':
            out[-1][0] += part
        else:
            out.append([part, ''])
    return out


def text_of(value):
    """The words of spans, of a block, or of a list of blocks, without styling."""
    if isinstance(value, dict):
        if value['type'] == 'table':
            return ' '.join(text_of(cell) for row in [value['header']] + value['rows'] for cell in row)
        if value['type'] == 'list':
            return ' '.join(text_of(item) for item in value['items'])
        return text_of(value['spans'])
    if value and isinstance(value[0], dict):
        return ' '.join(text_of(block) for block in value)
    return ''.join(part[0] for part in value)


def cells(line):
    """The cells of one pipe-table line; ``\\|`` is a literal bar."""
    text = line.strip()
    if text.startswith('|'):
        text = text[1:]
    if text.endswith('|') and not text.endswith('\\|'):
        text = text[:-1]
    out, current, index = [], '', 0
    while index < len(text):
        if text[index] == '\\' and text[index + 1:index + 2] == '|':
            current += '|'
            index += 2
            continue
        if text[index] == '|':
            out.append(current.strip())
            current = ''
        else:
            current += text[index]
        index += 1
    out.append(current.strip())
    return out


def _is_delimiter(line):
    row = cells(line)
    return bool(row) and all(re.fullmatch(r':?-+:?', cell) for cell in row)


def parse(text, source='<memory>'):
    """The blocks of ``text`` in document order."""
    lines = text.splitlines()
    blocks, index = [], 0
    while index < len(lines):
        line = lines[index]
        number = index + 1
        stripped = line.strip()
        if not stripped or re.fullmatch(r'(-\s*){3,}|(\*\s*){3,}|(_\s*){3,}', stripped):
            index += 1
            continue
        heading = re.match(r'(#{1,6})\s+(.*?)\s*#*\s*$', line)
        if heading:
            blocks.append({'type': 'heading', 'level': len(heading.group(1)),
                           'spans': spans(heading.group(2)), 'line': number})
            index += 1
            continue
        if stripped.startswith('|'):
            rows = []
            while index < len(lines) and lines[index].strip().startswith('|'):
                rows.append((index + 1, lines[index]))
                index += 1
            if len(rows) < 2 or not _is_delimiter(rows[1][1]):
                raise ValueError('%s:%d: a table has no delimiter row' % (source, number))
            header = cells(rows[0][1])
            body = []
            for row_number, row_line in rows[2:]:
                row = cells(row_line)
                if len(row) != len(header):
                    raise ValueError('%s:%d: table row has %d cells, the header has %d'
                                     % (source, row_number, len(row), len(header)))
                body.append([spans(cell) for cell in row])
            blocks.append({'type': 'table', 'header': [spans(cell) for cell in header],
                           'rows': body, 'line': number})
            continue
        item = _ITEM.match(line)
        if item and not item.group(1):
            ordered = item.group(3) is not None
            items = []
            while index < len(lines):
                match = _ITEM.match(lines[index])
                if match and not match.group(1) and (match.group(3) is not None) == ordered:
                    items.append(match.group(4).strip())
                elif items and lines[index].strip() and lines[index][:1] in (' ', '\t'):
                    items[-1] += ' ' + lines[index].strip()
                else:
                    break
                index += 1
            blocks.append({'type': 'list', 'ordered': ordered,
                           'items': [spans(entry) for entry in items], 'line': number})
            continue
        paragraph = []
        while index < len(lines):
            current = lines[index]
            if not current.strip() or current.strip().startswith('|') \
                    or re.match(r'#{1,6}\s', current) or (_ITEM.match(current) and paragraph
                                                           and not _ITEM.match(current).group(1)):
                break
            paragraph.append(current.strip())
            index += 1
        blocks.append({'type': 'p', 'spans': spans(' '.join(paragraph)), 'line': number})
    return blocks


def sections(blocks, level):
    """``(preamble, [(heading block, [blocks])])`` split at headings of ``level``.

    Deeper headings stay inside their section; a shallower heading ends the
    section it interrupts and is kept in the preamble only before the first
    section, otherwise in the section it follows.
    """
    preamble, out = [], []
    for block in blocks:
        if block['type'] == 'heading' and block['level'] == level:
            out.append((block, []))
        elif out:
            out[-1][1].append(block)
        else:
            preamble.append(block)
    return preamble, out

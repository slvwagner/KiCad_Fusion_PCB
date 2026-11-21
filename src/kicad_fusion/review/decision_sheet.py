"""Read the first questions of an owner decision sheet (Markdown) for display.

The sheet is written for a person; this reader takes two things from it, both
from the first level-2 section whose heading starts with ``A.``:

- ``first_questions``: the first pipe table of that section, with its columns
  found by header name (``#``, ``Question``, ``Why it matters``, ``Unblocks``).
- ``answered``: the table under the section's level-3 heading that starts with
  ``Answered`` -- questions of an earlier sheet that are not asked again, with
  the answer given and the rows it produced.  Its columns are found by the
  words ``question``, ``answer`` and ``row`` in their headers.

Text only -- emphasis markers are stripped, nothing is rendered as markup.  A
sheet without the section or the heading yields an empty list, which the page
states; a table that is there but malformed is a ``ValueError``, because a list
shown with a row missing reads as a complete list.

Nothing is recorded here: no answers of this sitting, no minutes, no decisions.
An "answered" row is what the sheet itself says was answered earlier.
"""
import re

COLUMNS = (('number', '#'), ('question', 'question'), ('why', 'why it matters'),
           ('unblocks', 'unblocks'))


def _cells(line):
    text = line.strip()
    if text.startswith('|'):
        text = text[1:]
    if text.endswith('|') and not text.endswith('\\|'):
        text = text[:-1]
    cells, current, index = [], '', 0
    while index < len(text):
        if text[index] == '\\' and text[index + 1:index + 2] == '|':
            current += '|'
            index += 2
            continue
        if text[index] == '|':
            cells.append(current.strip())
            current = ''
        else:
            current += text[index]
        index += 1
    cells.append(current.strip())
    return cells


def plain(text):
    """Strip ``**bold**``, ``*emphasis*``, ``__bold__`` and code ticks; keep the words."""
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    # A run of underscores is a blank to fill in, not emphasis: keep it.
    text = re.sub(r'(?<!\w)__(?=[^\s_])(.+?)(?<=[^\s_])__(?!\w)', r'\1', text)
    text = re.sub(r'(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])', r'\1', text)
    return text.replace('`', '').strip()


def first_questions(text, source='<memory>'):
    """``[{'number', 'question', 'why', 'unblocks'}]`` from section A; ``[]`` without one."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if re.match(r'##\s+A\.', line)), None)
    if start is None:
        return []
    table = []
    for number in range(start + 1, len(lines)):
        line = lines[number]
        if re.match(r'#{1,2}\s', line):
            break
        if line.lstrip().startswith('|'):
            table.append((number + 1, line))
        elif table:
            break
    if not table:
        return []
    header = [plain(cell).lower() for cell in _cells(table[0][1])]
    index = {}
    for key, name in COLUMNS:
        if header.count(name) != 1:
            raise ValueError('%s:%d: the first-questions table needs exactly one %r column'
                             % (source, table[0][0], name))
        index[key] = header.index(name)
    if len(table) < 2 or not all(re.fullmatch(r':?-+:?', cell) for cell in _cells(table[1][1])):
        raise ValueError('%s:%d: the first-questions table has no delimiter row'
                         % (source, table[0][0]))
    rows = []
    for number, line in table[2:]:
        cells = _cells(line)
        if len(cells) != len(header):
            raise ValueError('%s:%d: table row has %d cells, the header has %d'
                             % (source, number, len(cells), len(header)))
        row = {key: plain(cells[index[key]]) for key, _ in COLUMNS}
        if not row['number'] or not row['question']:
            raise ValueError('%s:%d: a question row needs a number and a question'
                             % (source, number))
        rows.append(row)
    return rows


def _section_a(lines):
    """``(start, end)`` line indexes of the body of section ``A.``, or ``None``."""
    start = next((i for i, line in enumerate(lines) if re.match(r'##\s+A\.', line)), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if re.match(r'#{1,2}\s', lines[i])),
               len(lines))
    return start + 1, end


def answered(text, source='<memory>'):
    """``{'title', 'rows': [{'question', 'answer', 'rows'}]}`` of the answered list.

    ``title`` is the heading as written; ``rows`` is ``[]`` when section ``A.``
    has no level-3 heading that starts with ``Answered``.
    """
    lines = text.splitlines()
    bounds = _section_a(lines)
    if bounds is None:
        return {'title': '', 'rows': []}
    at = next((i for i in range(*bounds) if re.match(r'###\s+answered\b', lines[i], re.I)), None)
    if at is None:
        return {'title': '', 'rows': []}
    title = plain(re.sub(r'^###\s+', '', lines[at]))
    table = []
    for number in range(at + 1, bounds[1]):
        line = lines[number]
        if re.match(r'#{1,6}\s', line):
            break
        if line.lstrip().startswith('|'):
            table.append((number + 1, line))
        elif table:
            break
    if not table:
        return {'title': title, 'rows': []}
    header = [plain(cell).lower() for cell in _cells(table[0][1])]
    index = {}
    for key, word in (('question', 'question'), ('answer', 'answer'), ('rows', 'row')):
        found = [i for i, name in enumerate(header) if re.search(r'\b' + word, name)]
        if len(found) != 1:
            raise ValueError('%s:%d: the answered table needs exactly one %r column'
                             % (source, table[0][0], word))
        index[key] = found[0]
    if len(table) < 2 or not all(re.fullmatch(r':?-+:?', cell) for cell in _cells(table[1][1])):
        raise ValueError('%s:%d: the answered table has no delimiter row' % (source, table[0][0]))
    rows = []
    for number, line in table[2:]:
        cells = _cells(line)
        if len(cells) != len(header):
            raise ValueError('%s:%d: table row has %d cells, the header has %d'
                             % (source, number, len(cells), len(header)))
        row = {key: plain(cells[index[key]]) for key in index}
        if not row['answer']:
            raise ValueError('%s:%d: an answered row needs an answer' % (source, number))
        rows.append(row)
    return {'title': title, 'rows': rows}

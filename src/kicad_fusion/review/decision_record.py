"""Read an engineering decision record (Markdown) for display on the workbench page.

Read-only, and nothing is judged here.  The record is written for a person; this
reader takes its structure and leaves its words alone:

- a level-2 heading that starts with an identifier (letters, a dash, digits:
  ``XX-001 Title``) is **one decision**.  Its first paragraph, when it starts
  with a bold ``Decided:``, says who decided; every bold phrase of that
  paragraph is read as one mark of the record's own legend (``Owner``,
  ``Owner, on recommendation``, ``Open``).  A decision without that line is
  reported as *not stated*, never guessed.
- the level-2 heading ``Not decided`` holds a table of items that are **not**
  decisions.  They are returned apart from the decisions and can never be
  listed among them.
- every other level-2 section, and the text before the first one, is kept as
  background.

The body of each section is returned as ``markdown_blocks`` blocks, so the page
can show the full text of the file without a second hand-typed copy.
A duplicate decision identifier is a ``ValueError``: two cards with one id
would make every link to that id ambiguous.
"""
import re

from . import markdown_blocks

ID_PATTERN = re.compile(r'([A-Z][A-Z0-9]*-\d+)\b[\s.:]*(.*)$')
MARKS = {'owner': 'owner', 'owner, on recommendation': 'owner-on-recommendation', 'open': 'open'}
MARK_TEXT = {'owner': 'your decision',
             'owner-on-recommendation': 'your decision on recommendation',
             'mixed': 'your decision, partly on recommendation',
             'open': 'open: proposed, not accepted',
             'not-stated': 'who decided is not stated in the record'}


def _decided(blocks):
    """``(text, marks, rest)`` from the leading ``**Decided: ...**`` paragraph."""
    if not blocks or blocks[0]['type'] != 'p' or not blocks[0]['spans'] \
            or blocks[0]['spans'][0][1] != 'b' \
            or not blocks[0]['spans'][0][0].lower().startswith('decided:'):
        return '', [], blocks
    spans = blocks[0]['spans']
    marks = []
    for index, (text, style) in enumerate(spans):
        if style != 'b':
            continue
        word = text.strip()
        if index == 0:
            word = word[len('decided:'):].strip()
        word = word.rstrip('.').strip().lower()
        mark = MARKS.get(word)
        if mark and mark not in marks:
            marks.append(mark)
    text = markdown_blocks.text_of(spans).strip()
    text = text[len('decided:'):].strip()
    return text, marks, blocks[1:]


def mark_of(marks):
    """One summary mark for a decision's ``marks``; the full line is kept beside it."""
    if not marks:
        return 'not-stated'
    if 'open' in marks:
        return 'open'
    if len(marks) > 1:
        return 'mixed'
    return marks[0]


def _has_open_points(blocks):
    for block in blocks:
        if block['type'] == 'p' and block['spans'] and block['spans'][0][1] == 'b' \
                and block['spans'][0][0].strip().lower().rstrip(':').startswith('open'):
            return True
    return False


def _not_decided(blocks, source, line):
    table = next((block for block in blocks if block['type'] == 'table'), None)
    if table is None:
        return {'columns': [], 'rows': [], 'blocks': blocks}
    header = [markdown_blocks.text_of(cell).strip() for cell in table['header']]
    if len(header) < 2:
        raise ValueError('%s:%d: the not-decided table needs an item and a state column'
                         % (source, table['line']))
    lowered = [name.lower() for name in header]
    state_at = lowered.index('state') if 'state' in lowered else 1
    item_at = 0 if state_at != 0 else 1
    rows = []
    for row in table['rows']:
        item = markdown_blocks.text_of(row[item_at]).strip()
        if not item:
            raise ValueError('%s:%d: a not-decided row has no item' % (source, table['line']))
        rows.append({'item': item, 'state': row[state_at]})
    return {'columns': [header[item_at], header[state_at]], 'rows': rows,
            'blocks': [block for block in blocks if block is not table]}


def parse(text, source='<memory>'):
    """``{'title', 'preamble', 'decisions', 'not_decided', 'sections'}`` of one record.

    ``decisions``: ``[{'id', 'title', 'decided', 'marks', 'mark', 'mark_text',
    'open_points', 'blocks', 'line'}]`` in file order.  ``not_decided``:
    ``None`` or ``{'title', 'columns', 'rows': [{'item', 'state'}], 'blocks'}``.
    ``sections``: the remaining level-2 sections as ``{'title', 'blocks'}``.
    """
    blocks = markdown_blocks.parse(text, source=source)
    title = next((markdown_blocks.text_of(block['spans']).strip() for block in blocks
                  if block['type'] == 'heading' and block['level'] == 1), '')
    preamble, parts = markdown_blocks.sections(blocks, 2)
    preamble = [block for block in preamble
                if not (block['type'] == 'heading' and block['level'] == 1)]
    decisions, others, not_decided, seen = [], [], None, set()
    for heading, body in parts:
        name = markdown_blocks.text_of(heading['spans']).strip()
        match = ID_PATTERN.match(name)
        if match:
            ident = match.group(1)
            if ident in seen:
                raise ValueError('%s:%d: duplicate decision id %s' % (source, heading['line'], ident))
            seen.add(ident)
            decided, marks, rest = _decided(body)
            mark = mark_of(marks)
            decisions.append({'id': ident, 'title': match.group(2).strip(), 'decided': decided,
                              'marks': marks, 'mark': mark, 'mark_text': MARK_TEXT[mark],
                              'open_points': _has_open_points(rest), 'blocks': rest,
                              'line': heading['line']})
        elif name.lower().startswith('not decided'):
            if not_decided is not None:
                raise ValueError('%s:%d: a second not-decided section' % (source, heading['line']))
            not_decided = dict(_not_decided(body, source, heading['line']), title=name)
        else:
            others.append({'title': name, 'blocks': body})
    return {'title': title, 'preamble': preamble, 'decisions': decisions,
            'not_decided': not_decided, 'sections': others}

"""Read a list of numbered owner statements (Markdown) for display.

A later-statements addendum: what the owner said after a draft was started, one
numbered row per statement with what it replaces or adds.  This reader takes
the first pipe table that has a ``#`` column and a column whose header starts
with ``Statement``; every other column of that table is the statement's
*effect*, labelled by its own header.  Text before the table and after it is
kept as blocks -- a record may list reference facts there that are explicitly
**not** owner statements, and they are shown apart, never as statements.

Nothing is recorded or judged here.  A file without such a table yields no
statements, which the page states; a table that is there but malformed (a row
without a number or a statement, a number used twice) is a ``ValueError``.
"""
from . import markdown_blocks


def parse(text, source='<memory>'):
    """``{'title', 'intro', 'statement_label', 'effect_label', 'rows', 'after'}``.

    ``rows``: ``[{'number', 'statement': spans, 'effect': spans}]`` in file order.
    """
    blocks = markdown_blocks.parse(text, source=source)
    title = next((markdown_blocks.text_of(block['spans']).strip() for block in blocks
                  if block['type'] == 'heading' and block['level'] == 1), '')
    body = [block for block in blocks if not (block['type'] == 'heading' and block['level'] == 1)]
    at = None
    for index, block in enumerate(body):
        if block['type'] != 'table':
            continue
        header = [markdown_blocks.text_of(cell).strip() for cell in block['header']]
        lowered = [name.lower() for name in header]
        if lowered.count('#') == 1 and sum(name.startswith('statement') for name in lowered) == 1:
            at = index
            break
    if at is None:
        return {'title': title, 'intro': body, 'statement_label': '', 'effect_label': '',
                'rows': [], 'after': []}
    table = body[at]
    number_at = lowered.index('#')
    statement_at = next(i for i, name in enumerate(lowered) if name.startswith('statement'))
    effect_at = [i for i in range(len(header)) if i not in (number_at, statement_at)]
    rows, seen = [], set()
    for row in table['rows']:
        number = markdown_blocks.text_of(row[number_at]).strip()
        if not number or not markdown_blocks.text_of(row[statement_at]).strip():
            raise ValueError('%s:%d: a statement row needs a number and a statement'
                             % (source, table['line']))
        if number in seen:
            raise ValueError('%s:%d: statement number %s is used twice'
                             % (source, table['line'], number))
        seen.add(number)
        effect = []
        for position, index in enumerate(effect_at):
            if position and row[index]:
                effect.append([' · ', ''])
            effect.extend(row[index])
        rows.append({'number': number, 'statement': row[statement_at], 'effect': effect})
    return {'title': title, 'intro': body[:at], 'statement_label': header[statement_at],
            'effect_label': ' · '.join(header[i] for i in effect_at), 'rows': rows,
            'after': body[at + 1:]}

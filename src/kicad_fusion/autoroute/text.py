"""Text-level s-expression surgery for Specctra DSN/SES files.

These files are parsed as *text*, not by the board reader: the router speaks a
slightly different grammar than KiCad (bare atoms next to quoted strings,
coordinates spanning lines), and the useful operations -- staging a net out of a
session, splitting one net class into several -- are rewrites, not loads.  The
two helpers here are the pieces every rewriter needs: a paren walker that
respects quoted strings, and a token reader that takes a name quoted or bare.
"""


def matching_paren(text, start):
    """Index just past the ``)`` that closes the group opened at ``start``.

    ``text[start]`` must be ``(``.  Quoted strings are skipped, so a paren
    inside a name cannot unbalance the walk.
    """
    if text[start] != '(':
        raise ValueError('matching_paren must start on an opening paren')
    depth, i, in_string = 0, start, False
    while i < len(text):
        ch = text[i]
        if in_string:
            if ch == '\\':
                i += 1
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError('unbalanced parentheses')


def read_token(text, at):
    """Read the atom starting at or after ``at`` -- quoted or bare.

    Specctra files mix the two spellings for the same slot (``(net "GND A")``
    and ``(net GND)`` are both legal), so anything reading a name must take
    both.  Returns ``(token, end_index)``; ``end_index`` sits just past the
    token.
    """
    i = at
    while i < len(text) and text[i] in ' \t\r\n':
        i += 1
    if i >= len(text):
        raise ValueError('no token before end of file')
    if text[i] == '"':
        j = i + 1
        while j < len(text):
            if text[j] == '\\':
                j += 1
            elif text[j] == '"':
                return text[i + 1:j], j + 1
            j += 1
        raise ValueError('unterminated quoted token')
    j = i
    while j < len(text) and text[j] not in ' \t\r\n()"':
        j += 1
    if j == i:
        raise ValueError(f'no token at offset {at}')
    return text[i:j], j

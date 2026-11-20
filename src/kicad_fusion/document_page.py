"""Render a Markdown draft as one self-contained dark HTML page, bound to the source's hash.

Read-only on the Markdown.  A draft is easier to read in a browser than in an
editor, and the pages beside the drafts used to be made by code that was never
saved.

    python -m kicad_fusion.document_page <in.md> <out.html> [--title TITLE]

The output path is required and is refused when it is the input.  One line of
JSON goes to stdout with the sha256 of the input and of the page written.  Exit
0, or 2 for input that cannot be read as UTF-8 or an output that cannot be
written.

The page has no external asset: no script, no stylesheet link, no font, no
image fetched by the page itself.  Its colours are the review skin's, read at
render time from ``review/assets/review_theme.css`` -- the dark ``:root`` rule
there is the one statement of those values, and a second copy here would drift.
The footer names the source file, its size and its sha256, so a page can be
checked against the bytes it was rendered from; a page whose source has moved on
says so to anyone who compares the two.

Standard library only (the package declares no runtime dependency), so this is a
renderer for the subset the drafts use and not a Markdown implementation:
headings, paragraphs, ``**bold**``, ``*italic*``, inline code, links, bullet and
numbered lists (nested by indentation), pipe tables with alignment, fenced code,
block quotes and horizontal rules.  **Everything is escaped**, and what is not
in the subset is shown as written and never dropped: raw HTML appears as text,
and a link whose target is not ``http(s)``, ``mailto``, a fragment or a relative
path stays the literal ``[text](target)``.
"""

import argparse
import html
import json
import re
import sys
from pathlib import Path

from . import evidence, io, readonly

__all__ = ['render', 'render_body', 'theme_tokens', 'main']

_THEME = Path(__file__).resolve().parent / 'review' / 'assets' / 'review_theme.css'

_FENCE = re.compile(r'^(\s*)(`{3,}|~{3,})\s*([\w+#.-]*)\s*$')
_HEADING = re.compile(r'^(#{1,6})\s+(.*?)\s*#*\s*$')
_RULE = re.compile(r'^\s{0,3}([-*_])(\s*\1){2,}\s*$')
_ITEM = re.compile(r'^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$')
_SEPARATOR = re.compile(r'^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$')
_LINK = re.compile(r'\[([^\]\[]+)\]\(([^()\s]+)\)')
_SAFE_TARGET = re.compile(r'^(https?://|mailto:|#|\.{0,2}/|[\w.-]+(/|$|#|\?))', re.I)

_STYLE = '''
html,body{background:var(--page);color:var(--text)}
body{margin:0;font:16px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:62rem;margin:0 auto;padding:1.5rem 1.25rem 3rem}
h1,h2,h3,h4,h5,h6{line-height:1.25;margin:1.8em 0 .5em}
h1{font-size:1.9rem;margin-top:0}h2{font-size:1.45rem;border-bottom:1px solid var(--line);padding-bottom:.25em}
h3{font-size:1.2rem}h4,h5,h6{font-size:1rem}
a{color:var(--link)}
code,pre{font-family:ui-monospace,Consolas,"Cascadia Mono",monospace;font-size:.9em}
code{background:var(--control);padding:.1em .3em;border-radius:3px}
pre{background:var(--surface);border:1px solid var(--line);border-radius:6px;padding:.8rem 1rem;overflow:auto}
pre code{background:none;padding:0}
.table{overflow-x:auto;margin:1em 0}
table{border-collapse:collapse;min-width:50%}
th,td{border:1px solid var(--line);padding:.4rem .6rem;vertical-align:top;text-align:left}
th{background:var(--surface)}
blockquote{margin:1em 0;padding:.1rem 1rem;border-left:4px solid var(--accent);background:var(--surface)}
hr{border:0;border-top:1px solid var(--line);margin:2em 0}
li{margin:.2em 0}
footer{margin-top:3rem;padding-top:.8rem;border-top:1px solid var(--line);color:var(--muted);font-size:.8rem;overflow-wrap:anywhere}
'''


def theme_tokens():
    """The dark ``:root{...}`` rule of the review skin, as written there."""
    text = _THEME.read_text(encoding='utf-8')
    found = re.search(r':root\{[^}]*\}', text)
    if found is None or 'color-scheme:dark' not in found.group(0):
        raise ValueError(f'{_THEME.name} no longer opens with the dark :root rule')
    return found.group(0)


# --- inline -----------------------------------------------------------------

def _emphasis(text):
    """Bold, italic and links in already-escaped text."""
    def link(match):
        target = html.unescape(match.group(2))
        if not _SAFE_TARGET.match(target):
            return match.group(0)
        return '<a href="%s">%s</a>' % (html.escape(target, quote=True), match.group(1))
    text = _LINK.sub(link, text)
    text = re.sub(r'\*\*(?=\S)(.+?)(?<=\S)\*\*', r'<strong>\1</strong>', text)
    text = re.sub(r'(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])', r'<em>\1</em>', text)
    text = re.sub(r'(?<![\w_])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![\w_])', r'<em>\1</em>', text)
    return text


def _inline(text):
    """One run of text: code spans kept literal, the rest escaped then marked up."""
    out = []
    for index, piece in enumerate(re.split(r'(`+)(.+?)\1', text)):
        # re.split with two groups yields: text, ticks, code, text, ticks, code, ...
        if index % 3 == 0:
            out.append(_emphasis(html.escape(piece, quote=False)))
        elif index % 3 == 2:
            out.append('<code>%s</code>' % html.escape(piece.strip(), quote=False))
    return ''.join(out)


# --- blocks -----------------------------------------------------------------

def _cells(line):
    """A table row's cells: split on ``|`` outside code spans, ``\\|`` kept as a bar."""
    line = line.strip()
    cells, current, ticks = [], [], False
    index = 0
    while index < len(line):
        char = line[index]
        if char == '\\' and line[index + 1:index + 2] == '|':
            current.append('|')
            index += 2
            continue
        if char == '`':
            ticks = not ticks
        if char == '|' and not ticks:
            cells.append(''.join(current).strip())
            current = []
        else:
            current.append(char)
        index += 1
    cells.append(''.join(current).strip())
    if line.startswith('|'):
        cells = cells[1:]
    if line.endswith('|') and not line.endswith('\\|'):
        cells = cells[:-1]
    return cells


def _slug(text, used):
    base = re.sub(r'[^\w\- ]', '', re.sub(r'<[^>]+>', '', text).lower()).strip()
    base = re.sub(r'\s+', '-', base) or 'section'
    slug, count = base, 1
    while slug in used:
        count += 1
        slug = '%s-%d' % (base, count)
    used.add(slug)
    return slug


def _starts_block(lines, index):
    line = lines[index]
    return bool(_FENCE.match(line) or _HEADING.match(line) or _RULE.match(line)
                or _ITEM.match(line) or line.lstrip().startswith('>')
                or ('|' in line and index + 1 < len(lines)
                    and _SEPARATOR.match(lines[index + 1]) and '-' in lines[index + 1]))


def _table(lines, index, out):
    header = _cells(lines[index])
    marks = _cells(lines[index + 1])
    align = []
    for mark in marks:
        left, right = mark.startswith(':'), mark.endswith(':')
        align.append('center' if left and right else 'right' if right else '')
    index += 2
    rows = []
    while index < len(lines) and lines[index].strip() and '|' in lines[index]:
        rows.append(_cells(lines[index]))
        index += 1

    def cell(tag, text, column):
        style = ' style="text-align:%s"' % align[column] \
            if column < len(align) and align[column] else ''
        return '<%s%s>%s</%s>' % (tag, style, _inline(text), tag)

    out.append('<div class="table"><table><thead><tr>%s</tr></thead><tbody>'
               % ''.join(cell('th', text, n) for n, text in enumerate(header)))
    for row in rows:
        # a short row is padded, a long one keeps every cell: nothing is dropped
        row = row + [''] * (len(header) - len(row))
        out.append('<tr>%s</tr>' % ''.join(cell('td', text, n) for n, text in enumerate(row)))
    out.append('</tbody></table></div>')
    return index


def _list(lines, index, out, used):
    first = _ITEM.match(lines[index])
    indent = len(first.group(1))
    ordered = first.group(2)[0].isdigit()
    tag = 'ol' if ordered else 'ul'
    start = ' start="%d"' % int(first.group(2)[:-1]) \
        if ordered and int(first.group(2)[:-1]) != 1 else ''
    out.append('<%s%s>' % (tag, start))
    while index < len(lines):
        match = _ITEM.match(lines[index])
        if not match or len(match.group(1)) != indent \
                or match.group(2)[0].isdigit() != ordered:
            break
        body = [match.group(3)]
        index += 1
        while index < len(lines):
            line = lines[index]
            if not line.strip():
                # a blank line stays in the item only when indented text follows
                following = lines[index + 1] if index + 1 < len(lines) else ''
                if following.strip() and len(following) - len(following.lstrip()) > indent:
                    body.append('')
                    index += 1
                    continue
                break
            if len(line) - len(line.lstrip()) <= indent:
                if _starts_block(lines, index):
                    break
                body.append(line.strip())       # a lazy continuation line
            else:
                body.append(line)
            index += 1
        width = min((len(l) - len(l.lstrip()) for l in body[1:] if l.strip()), default=0)
        inner = [body[0]] + [l[width:] for l in body[1:]]
        rendered = _blocks(inner, used)
        if len(rendered) == 1 and rendered[0].startswith('<p>'):
            rendered = [rendered[0][3:-4]]
        elif rendered and rendered[0].startswith('<p>'):
            rendered[0] = rendered[0][3:-4]
        out.append('<li>%s</li>' % '\n'.join(rendered))
    out.append('</%s>' % tag)
    # blank lines between this list and what follows belong to nobody
    return index


def _blocks(lines, used):
    out, index = [], 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        fence = _FENCE.match(line)
        if fence:
            closing = re.compile(r'^\s*%s+\s*$' % re.escape(fence.group(2)[0] * 3))
            body, index = [], index + 1
            while index < len(lines) and not (
                    closing.match(lines[index])
                    and len(lines[index].strip()) >= len(fence.group(2))):
                body.append(lines[index][len(fence.group(1)):]
                            if lines[index].startswith(fence.group(1)) else lines[index])
                index += 1
            index += 1                              # the closing fence, or the end
            language = ' class="language-%s"' % html.escape(fence.group(3), quote=True) \
                if fence.group(3) else ''
            out.append('<pre><code%s>%s</code></pre>'
                       % (language, html.escape('\n'.join(body), quote=False)))
            continue
        heading = _HEADING.match(line)
        if heading:
            level, text = len(heading.group(1)), _inline(heading.group(2))
            out.append('<h%d id="%s">%s</h%d>' % (level, _slug(text, used), text, level))
            index += 1
            continue
        if _RULE.match(line):
            out.append('<hr>')
            index += 1
            continue
        if '|' in line and index + 1 < len(lines) and '-' in lines[index + 1] \
                and _SEPARATOR.match(lines[index + 1]):
            index = _table(lines, index, out)
            continue
        if line.lstrip().startswith('>'):
            quoted = []
            while index < len(lines) and lines[index].lstrip().startswith('>'):
                quoted.append(re.sub(r'^\s*> ?', '', lines[index]))
                index += 1
            out.append('<blockquote>%s</blockquote>' % '\n'.join(_blocks(quoted, used)))
            continue
        if _ITEM.match(line):
            index = _list(lines, index, out, used)
            continue
        paragraph = [line.strip()]
        index += 1
        while index < len(lines) and lines[index].strip() and not _starts_block(lines, index):
            paragraph.append(lines[index].strip())
            index += 1
        out.append('<p>%s</p>' % '\n'.join(
            _inline(text[:-1].rstrip()) + '<br>' if text.endswith('\\') else _inline(text)
            for text in paragraph))
    return out


def render_body(markdown_text):
    """The Markdown subset as an HTML fragment (no page around it)."""
    lines = markdown_text.replace('\r\n', '\n').replace('\r', '\n').expandtabs(4).split('\n')
    return '\n'.join(_blocks(lines, set()))


def render(markdown_text, title=None, source=None):
    """One complete page.  ``source``: ``{'name', 'sha256', 'bytes'}`` for the footer."""
    body = render_body(markdown_text)
    if title is None:
        first = re.search(r'<h1[^>]*>(.*?)</h1>', body, re.S)
        title = html.unescape(re.sub(r'<[^>]+>', '', first.group(1))) if first else 'Document'
    footer = ''
    if source:
        footer = ('<footer>Rendered from <code>%s</code> &middot; %d bytes &middot; '
                  'sha256 <code>%s</code></footer>'
                  % (html.escape(str(source['name']), quote=False), source['bytes'],
                     html.escape(str(source['sha256']), quote=False)))
    return ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
            '<title>%s</title>\n<style>\n%s%s</style>\n</head>\n<body>\n<main>\n%s\n%s\n'
            '</main>\n</body>\n</html>\n'
            % (html.escape(title, quote=False), theme_tokens(), _STYLE, body, footer))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Render a Markdown file as one self-contained dark HTML page. '
                    'Never writes the input. Exit 0, or 2 for bad input or output.')
    parser.add_argument('markdown', type=Path)
    parser.add_argument('out', type=Path, help='the HTML file to write (required)')
    parser.add_argument('--title', help='page title (default: the first top-level heading)')
    args = parser.parse_args(argv)
    try:
        payload = args.markdown.read_bytes()
        text = payload.decode('utf-8-sig')
        target = readonly.refuse_input_as_output(args.out, [args.markdown])
        if not target.parent.is_dir():
            raise ValueError(f'the directory {target.parent} does not exist')
        if target.is_dir():
            raise ValueError(f'{target} is a directory')
        digest = evidence.digest_bytes(payload)
        page = render(text, args.title, {'name': args.markdown.name, 'sha256': digest,
                                         'bytes': len(payload)}).encode('utf-8')
        io.write_bytes(target, page)
    except (OSError, ValueError, RuntimeError) as error:
        print(f'document_page: {error}', file=sys.stderr)
        return readonly.TOOLING
    print(json.dumps({'input': str(args.markdown), 'input_sha256': digest,
                      'output': str(target), 'output_sha256': evidence.digest_bytes(page),
                      'output_bytes': len(page)}, ensure_ascii=True))
    return readonly.OK


if __name__ == '__main__':
    raise SystemExit(main())

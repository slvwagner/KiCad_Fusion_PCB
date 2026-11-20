"""The Markdown page: the subset renders, everything is escaped, the page names its source.

On invented text.  What is proved: tables, fenced code, lists, quotes and inline
marks render; raw HTML and unsafe link targets are shown as text; the page pulls
in nothing from outside and carries the review skin's own colours; the footer
binds it to the input's sha256; the input is never written.
"""
import contextlib
import hashlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import document_page

SAMPLE = '''# Draft *one*

Intro with **bold**, `code <b>` and a [link](https://example.org/a?b=1&c=2).

## Table

| # | Question | Value |
|---|:--------:|------:|
| 1 | Is `a|b` kept? | 5 < 6 |
| 2 | short row |

```python
if a < b and c > d:
    print("<tag>")
```

- first
- second
  1. nested one
  2. nested two
- third

> quoted **text**

---

<script>alert(1)</script>
'''


class RenderTest(unittest.TestCase):

    def setUp(self):
        self.body = document_page.render_body(SAMPLE)

    def test_headings_and_inline_marks(self):
        self.assertIn('<h1 id="draft-one">Draft <em>one</em></h1>', self.body)
        self.assertIn('<h2 id="table">Table</h2>', self.body)
        self.assertIn('<strong>bold</strong>', self.body)
        self.assertIn('<code>code &lt;b&gt;</code>', self.body)
        self.assertIn('<a href="https://example.org/a?b=1&amp;c=2">link</a>', self.body)

    def test_a_pipe_table_with_alignment_and_a_bar_inside_code(self):
        self.assertIn('<th style="text-align:center">Question</th>', self.body)
        self.assertIn('<th style="text-align:right">Value</th>', self.body)
        self.assertIn('<td style="text-align:center">Is <code>a|b</code> kept?</td>', self.body)
        self.assertIn('<td style="text-align:right">5 &lt; 6</td>', self.body)
        # a short row is padded to the header's width, not dropped
        self.assertEqual(self.body.count('<tr>'), 3)
        self.assertEqual(len(re.findall(r'<td', self.body)), 6)

    def test_fenced_code_is_literal(self):
        self.assertIn('<pre><code class="language-python">if a &lt; b and c &gt; d:\n'
                      '    print("&lt;tag&gt;")</code></pre>', self.body)

    def test_lists_nest_by_indentation(self):
        self.assertIn('<ul>\n<li>first</li>\n<li>second\n<ol>\n<li>nested one</li>\n'
                      '<li>nested two</li>\n</ol></li>\n<li>third</li>\n</ul>', self.body)

    def test_quote_and_rule(self):
        self.assertIn('<blockquote><p>quoted <strong>text</strong></p></blockquote>', self.body)
        self.assertIn('<hr>', self.body)

    def test_raw_html_is_shown_not_run(self):
        self.assertNotIn('<script', self.body)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', self.body)

    def test_an_unsafe_link_target_stays_literal(self):
        body = document_page.render_body('[x](javascript:alert(1)) and [y](data:text/html,z)')
        self.assertNotIn('<a ', body)
        self.assertIn('[x](javascript:alert(1))', body)
        relative = document_page.render_body('[a](other.md#part) [b](#top) [c](./x/y.html)')
        self.assertEqual(relative.count('<a href='), 3)

    def test_emphasis_does_not_eat_identifiers_or_arithmetic(self):
        body = document_page.render_body('net_name_a and 2 * 3 * 4 and a*b*c stay; *this* turns')
        self.assertEqual(body, '<p>net_name_a and 2 * 3 * 4 and a*b*c stay; '
                               '<em>this</em> turns</p>')

    def test_an_unclosed_fence_keeps_the_rest_as_code(self):
        body = document_page.render_body('```\nline <1>\nline 2')
        self.assertEqual(body, '<pre><code>line &lt;1&gt;\nline 2</code></pre>')

    def test_repeated_headings_get_distinct_anchors(self):
        body = document_page.render_body('## Same\n\n## Same')
        self.assertIn('id="same"', body)
        self.assertIn('id="same-2"', body)


class PageTest(unittest.TestCase):

    def test_the_page_is_self_contained_and_wears_the_review_skin(self):
        page = document_page.render(SAMPLE)
        self.assertTrue(page.startswith('<!doctype html>'))
        self.assertIn('<title>Draft one</title>', page)
        self.assertIn('<meta charset="utf-8">', page)
        tokens = document_page.theme_tokens()
        self.assertIn('color-scheme:dark', tokens)
        self.assertIn(tokens, page)
        self.assertIn('background:var(--page)', page)
        for outside in ('<link', '<script', '<img', '<iframe', 'url(', '@import', ' src='):
            self.assertNotIn(outside, page)

    def test_the_footer_binds_the_page_to_its_source(self):
        page = document_page.render('text', 'T', {'name': 'draft <1>.md', 'sha256': 'ab' * 32,
                                                  'bytes': 4})
        self.assertIn('<footer>Rendered from <code>draft &lt;1&gt;.md</code> &middot; 4 bytes '
                      '&middot; sha256 <code>%s</code></footer>' % ('ab' * 32), page)
        self.assertNotIn('<footer>', document_page.render('text', 'T'))


class CommandTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = document_page.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()

    def test_it_writes_the_page_and_reports_both_hashes(self):
        payload = ('# Größe\n\n' + SAMPLE).encode('utf-8')
        source = self.tmp / 'draft.md'
        source.write_bytes(payload)
        target = self.tmp / 'draft.html'
        code, out, _ = self.run_main(source, target)
        report = json.loads(out)
        self.assertEqual(code, 0)
        page = target.read_bytes()
        self.assertEqual(report['input_sha256'], hashlib.sha256(payload).hexdigest())
        self.assertEqual(report['output_sha256'], hashlib.sha256(page).hexdigest())
        text = page.decode('utf-8')
        self.assertIn('<title>Größe</title>', text)
        self.assertIn(hashlib.sha256(payload).hexdigest(), text)
        self.assertIn('draft.md', text)
        self.assertEqual(source.read_bytes(), payload)

    def test_the_input_is_never_the_output(self):
        source = self.tmp / 'draft.md'
        source.write_bytes(b'# kept')
        code, out, err = self.run_main(source, self.tmp / '.' / 'draft.md')
        self.assertEqual((code, out), (2, ''))
        self.assertIn('never written', err)
        self.assertEqual(source.read_bytes(), b'# kept')

    def test_bad_input_and_bad_output_exit_2(self):
        self.assertEqual(self.run_main(self.tmp / 'absent.md', self.tmp / 'o.html')[0], 2)
        latin = self.tmp / 'latin.md'
        latin.write_bytes('Gr\u00f6\u00dfe'.encode('latin-1'))
        self.assertEqual(self.run_main(latin, self.tmp / 'o.html')[0], 2)
        good = self.tmp / 'good.md'
        good.write_bytes(b'ok')
        self.assertEqual(self.run_main(good, self.tmp / 'no-such-dir' / 'o.html')[0], 2)
        self.assertFalse((self.tmp / 'o.html').exists())


if __name__ == '__main__':
    unittest.main()

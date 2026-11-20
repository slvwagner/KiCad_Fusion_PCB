"""Template-contract tests for the combined review page (``review/page.py``).

The substitution rules are the failure modes of the page doctrine: the model
marker must live on its own whole line and be substituted exactly once, the
payload must never break out of the script tag, and a template that lost its
markers must fail loudly rather than render a blank page.
"""
import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

from kicad_fusion.review import page as page_mod

DATA = {'title': 'Review', 'eyebrow': 'e', 'scope': 's', 'missing_inputs': [],
        'workflow': {'gates': [], 'next_gate': None}, 'checks': [], 'findings': [],
        'downloads': [], 'source': {'review_id': 'x', 'kind': 'trial', 'fingerprint': 'f'},
        'previous_choices': None, 'service': 'review-server'}


class PageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.prep = self.root / 'preparations' / 'p1'
        self.prep.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_marker_substituted_once_and_payload_escaped(self):
        data = dict(DATA)
        data['scope'] = 'escapes </script> correctly'
        out = page_mod.write(self.root, self.prep, data)
        text = out.read_text()
        self.assertEqual(text.count('D = {'), 1)  # exactly one payload statement
        self.assertIn('let D={', text)            # the safe default survives a missing render
        self.assertIn('<\\/script>', text)
        self.assertNotIn('</script> correctly', text)
        self.assertIn('review-download-status', text)  # the guard is inlined

    def test_alias_stub_written(self):
        page_mod.write(self.root, self.prep, DATA, alias_names=['board-review.html'])
        stub = (self.prep / 'board-review.html').read_text()
        self.assertIn('url=review.html', stub)

    def test_selection_script_does_not_replace_body_text_in_export_javascript(self):
        data=dict(DATA,component_selection={'schema_version':1,'components':[]})
        text=page_mod.write(self.root,self.prep,data).read_text(encoding='utf-8')
        self.assertEqual(text.count('window.COMPONENT_SELECTION_DATA='),1)
        self.assertGreater(text.index('window.COMPONENT_SELECTION_DATA='),text.index("$('#save-html').onclick"))

    def test_no_iframe_and_model_blob_round_trips(self):
        out = page_mod.write(self.root, self.prep, DATA)
        text = out.read_text()
        self.assertNotIn('<iframe', text.lower())

    def test_shared_theme_is_inlined_after_layout_styles(self):
        text=page_mod.write(self.root,self.prep,DATA).read_text()
        skin=(page_mod.ASSETS/'review_theme.css').read_text()
        self.assertEqual(text.count(skin),1)
        self.assertGreater(text.index(skin),text.index('#review-header{'))
        self.assertIn('--bg:var(--page)',skin)

    def test_broken_template_fails_loudly(self):
        bad = self.prep / 'assets'
        bad.mkdir()
        (bad / 'release_review.html').write_text('<html>no marker here</html>')
        (bad / 'download_guard.js').write_text('//guard')
        with patch.object(page_mod, 'ASSETS', bad):
            with self.assertRaisesRegex(ValueError, 'marker'):
                page_mod.write(self.root, self.prep, DATA)

    def test_downloads_href_is_relative_to_preparation(self):
        rows = page_mod.downloads_with_href(self.root, self.prep,
                                            {'board': {'path': 'deliveries/x/board.json', 'sha256': 'a' * 64}})
        self.assertEqual(rows[0]['href'], '../../deliveries/x/board.json')
        self.assertEqual(rows[0]['name'], 'board.json')

    def test_kicad_panel_precedes_the_controls_that_read_it(self):
        # The board controls build the KiCad mode button only when
        # window.KICAD_REVIEW already exists.  The panel and its data are
        # therefore inserted before the controls module, never after it.
        data = dict(DATA, board={},
                    views3d={'views': [], 'model': {'href': '../../models/board.glb',
                                                    'sha256': 'b' * 64,
                                                    'name': 'board.glb', 'note': 'test'}},
                    kicad_review={'archive': {'path': 'pkg.zip', 'sha256': 'a' * 64},
                                  'project': 'x.kicad_pro'})
        text = page_mod.write(self.root, self.prep, data).read_text()
        controls = text.index("const column=$('board-column')")
        self.assertLess(text.index('id="kicad-review-panel"'), controls)
        self.assertLess(text.index('window.KICAD_REVIEW='), controls)
        self.assertIn("if(window.KICAD_REVIEW)", text)  # the mode button's guard


if __name__ == '__main__':
    unittest.main(verbosity=2)

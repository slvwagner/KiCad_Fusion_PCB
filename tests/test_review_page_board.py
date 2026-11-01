"""DOM contract for the combined review page with a board view.

Asserted invariants (the sibling combined-page tests' intent, on our single
template): exactly one DATA blob and one FINDING_REVIEW blob, every element id
unique across the whole document (the gates/checklist section and the board
section share one DOM), no iframe, every whole-line marker substituted, and the
page with no bound findings roles still renders without the board section.
"""
import json, re, tempfile, unittest
from pathlib import Path

from tests.test_review_build import BuildTests
from tests.test_review_boarddata import BOARD


def ids_of(html):
    # Element ids live in markup only; inside <script> blocks `id="..."` also
    # matches JS template literals (e.g. tr[data-component-id="${CSS.escape(..)}"]),
    # which are selectors, not ids -- strip script bodies before scanning.
    markup = re.sub(r'<script\b.*?</script\s*>', '', html, flags=re.S | re.I)
    found = re.findall(r'id="([^"]+)"', markup)
    return found, [i for i in found if found.count(i) > 1]


class PageBoardTests(BuildTests):
    def build_page(self, findings=True, use_kicad_board=True):
        self.make_source()
        cfg = json.loads((self.root / 'review-source.json').read_bytes())
        if use_kicad_board:
            board = self.write('in/board.kicad_pcb', BOARD.encode())
            cfg['inputs']['board'] = board
            cfg['evidence_binding']['board_sha256'] = board['sha256']
        if findings:
            report = {'schema_version': 1, 'board_sha256': cfg['evidence_binding']['board_sha256'], 'findings': [
                {'id': 'open-1', 'title': 'U9 / C4', 'kind': 'routing_open', 'status': 'open',
                 'references': ['U9', 'C4'], 'side': 'top', 'severity': 'review', 'bounds': [15, 15, 75, 55]},
                {'id': 'open-2', 'title': 'A stub', 'kind': 'wire_stub', 'status': 'open',
                 'references': ['U9'], 'side': 'bottom', 'severity': 'review', 'bounds': [18, 28, 22, 32]},
            ]}
            from kicad_fusion.review.tasks import review_id
            report['review_id'] = review_id(report)
            cfg['inputs']['openness'] = self.write('in/openness.json', report)
            cfg['policy'] = json.loads((self.root / 'in/policy.json').read_bytes())
            cfg['policy']['findings_roles'] = ['openness']
            import hashlib
            pol = json.loads((self.root / 'in/policy.json').read_bytes())
            pol['findings_roles'] = ['openness']
            (self.root / 'in/policy.json').write_text(json.dumps(pol))
            cfg['policy'] = {'path': 'in/policy.json',
                             'sha256': hashlib.sha256((self.root / 'in/policy.json').read_bytes()).hexdigest()}
        (self.root / 'review-source.json').write_text(json.dumps(cfg))
        from kicad_fusion.review import build as build_mod
        result = build_mod.build(self.root, 'review-source.json')
        return (self.root / result['review_page']).read_text()

    def test_single_blobs_and_unique_ids(self):
        html = self.build_page()
        self.assertEqual(html.count('const DATA = '), 1)
        self.assertEqual(html.count('const FINDING_REVIEW = '), 1)
        found, dupes = ids_of(html)
        self.assertTrue(found)
        self.assertEqual(dupes, [], 'duplicate element ids: ' + ', '.join(sorted(set(dupes))))
        self.assertNotIn('<iframe', html.lower())

    def test_markers_all_substituted(self):
        html = self.build_page()
        for marker in ('/*__MODEL_LINE__*/', '/*__GUARD_LINE__*/', '/*__DOWNLOADS_LINE__*/',
                       '/*__BOARD_CSS_LINE__*/', '/*__BOARD_BLOBS_LINE__*/', '/*__BOARD_ASSETS_LINE__*/'):
            self.assertNotIn(marker, html, marker + ' survived')

    def test_board_section_present_with_findings_merged(self):
        html = self.build_page(findings=True)
        self.assertIn('const HAS_DATA=', html)
        self.assertIn("document.getElementById('board-view').hidden", html)
        data = re.search(r'const FINDING_REVIEW = (\{.*?\});\n', html, re.S).group(1)
        report = json.loads(data.replace('<\\/', '</'))
        self.assertEqual({f['id'] for f in report['findings']}, {'open-1', 'open-2'})
        self.assertEqual(len(report['findings']), 2)
        data_blob = re.search(r'const DATA = (\{.*?\});\n', html, re.S).group(1)
        board_view = json.loads(data_blob.replace('<\\/', '</'))
        self.assertIn('U9', {c['reference'] for c in board_view['components']})
        self.assertTrue(board_view['routes'])
        self.assertIn('data-face="top"', board_view['faces']['top'])

    def test_no_board_input_keeps_section_hidden_and_assets_absent(self):
        html = self.build_page(findings=False, use_kicad_board=False)
        self.assertNotIn('const DATA = ', html)
        self.assertNotIn('const FINDING_REVIEW = ', html)
        self.assertNotIn('finding-row', html.split('<script')[-1])

    def test_merged_report_rejects_duplicate_ids_across_roles(self):
        from kicad_fusion.review.page import merged_findings
        a = {'findings': [{'id': 'x', 'title': 't', 'kind': 'k', 'status': 'open'}]}
        b = {'findings': [{'id': 'x', 'title': 'u', 'kind': 'k', 'status': 'open'}]}
        with self.assertRaisesRegex(ValueError, 'unique'):
            merged_findings([a, b], 'b' * 64)


if __name__ == '__main__':
    unittest.main(verbosity=2)

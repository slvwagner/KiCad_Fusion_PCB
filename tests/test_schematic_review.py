"""Schematic review rejects stale nested evidence and active SVG content."""
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.review import schematic, page
from tests.test_review_page import DATA


class SchematicReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.sheet = self.root / 'child.kicad_sch'
        self.sheet.write_text('child schematic')
        self.svg = self.root / 'sheet.svg'
        self.svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 80"><path d="M 1 1 L 2 2"/></svg>')
        self.report = self.root / 'erc.json'
        self.report.write_text('{"sheets": []}')
        self.doc = {'schema_version': 1, 'schematic_sha256': schematic.sha(self.sheet),
                    'inputs': [schematic.record(self.root, self.sheet)],
                    'reports': [schematic.record(self.root, self.report)],
                    'sheets': [dict(schematic.record(self.root, self.svg), name='Circuit')],
                    'engine': 'test', 'parity': {'status': 'not_verified', 'finding': 'No source'},
                    'erc': {'status': 'passed', 'finding': 'No violations'},
                    'violations': [], 'capabilities': []}
        self.path = self.root / 'review.json'
        schematic.write_json(self.path, self.doc)

    def load(self):
        return schematic.load(self.root, self.path, self.doc['schematic_sha256'])

    def test_nested_inputs_and_artwork_are_checked(self):
        self.assertEqual(self.load()['sheets'][0]['name'], 'Circuit')
        for path in (self.sheet, self.svg, self.report):
            original = path.read_bytes()
            path.write_bytes(original + b' ')
            with self.assertRaisesRegex(ValueError, 'changed'):
                self.load()
            path.write_bytes(original)

    def test_different_root_refused(self):
        with self.assertRaisesRegex(ValueError, 'another schematic'):
            schematic.load(self.root, self.path, 'wrong')

    def test_sheet_title_survives_payload_loading(self):
        self.doc['sheets'][0]['title']='Power supply'
        schematic.write_json(self.path,self.doc)
        sheet=self.load()['sheets'][0]
        self.assertEqual(sheet['title'],'Power supply')
        self.assertEqual(sheet['name'],'Circuit')

    def test_unsafe_artwork_refused(self):
        for content in ('<script>alert(1)</script>', '<foreignObject/>',
                        '<path onclick="alert(1)"/>', '<image href="remote"/>',
                        '<path style="fill:url(remote)"/>'):
            with self.assertRaises(ValueError):
                schematic.safe_svg('<svg viewBox="0 0 1 1">'+content+'</svg>')

    def test_plot_defaults_change_only_missing_graphical_fields_on_copy(self):
        project = self.root / 'project'
        project.mkdir()
        original = {'board': {'rules': {'clearance': 0.8}},
                    'net_settings': {'classes': [{'name': 'Default', 'clearance': 0.8,
                                                  'wire_width': 8}]},
                    'schematic': {'drawing': {'default_line_thickness': 7}}}
        source = project / 'design.kicad_pro'
        schematic.write_json(source, original)
        template = self.root / 'template.json'
        schematic.write_json(template, {'schematic': {'drawing': {
            'default_wire_thickness': 6, 'default_bus_thickness': 12,
            'default_line_thickness': 6, 'junction_size_choice': 3}},
            'net_settings': {'classes': [{'name': 'Default', 'wire_width': 6, 'bus_width': 12}]}})
        out = self.root / 'plot'
        changes = schematic.plot_project(project, out, template)
        self.assertEqual(json.loads(source.read_bytes()), original)
        result = json.loads((out / source.name).read_bytes())
        self.assertEqual(result['board'], original['board'])
        self.assertEqual(result['net_settings']['classes'][0]['clearance'], 0.8)
        self.assertEqual(result['net_settings']['classes'][0]['wire_width'], 8)
        self.assertEqual(result['schematic']['drawing']['default_line_thickness'], 7)
        self.assertEqual(result['schematic']['drawing']['default_wire_thickness'], 6)
        self.assertEqual(len(changes), 4)

    def test_combined_page_preserves_existing_panels_and_escapes_data(self):
        doc = self.load()
        doc['sheets'][0]['name'] = '</script><script>oops</script>'
        prep = self.root / 'prep'
        prep.mkdir()
        path = page.write(self.root, prep, dict(DATA, schematic_review=doc))
        text = path.read_text(encoding='utf-8')
        self.assertLess(text.index('id="schematic-review"'), text.index('id="board-view"'))
        self.assertIn('id="finding-panel"', text)
        self.assertIn('id="release-checklist"', text)
        self.assertNotIn('</script><script>oops', text)
        self.assertIn('schematic-notes-v1:', text)

    def test_paired_layout_wraps_existing_renderers_only(self):
        prep=self.root/'paired';prep.mkdir()
        text=page.write(self.root,prep,dict(DATA,schematic_review=self.load(),board={'components':[]})).read_text()
        self.assertEqual(text.count('id="design-review"'),1)
        self.assertLess(text.index('id="design-review"'),text.index('id="schematic-review"'))
        self.assertIn('</main></div>',text)
        self.assertIn('@media screen and (min-width:1920px)',text)
        plain=self.root/'plain';plain.mkdir()
        self.assertNotIn('id="design-review"',page.write(self.root,plain,DATA).read_text())


if __name__ == '__main__':
    unittest.main()

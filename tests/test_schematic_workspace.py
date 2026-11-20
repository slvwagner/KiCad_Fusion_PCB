"""Schematic task locations must be backed by bound hierarchy and SVG identities."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.review import schematic, schematic_workspace as workspace
from kicad_fusion.review.tasks import TaskStore
from kicad_fusion.review.server import ReviewFiles
from tests.test_review_page import DATA


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root/'design.kicad_sch'
        self.source.write_text('(kicad_sch (sheet (property "Sheetname" "Circuit") (property "Sheetfile" "child.kicad_sch")))')
        self.child = self.root/'child.kicad_sch'
        self.child.write_text('(kicad_sch (symbol (lib_id "Device:R") (unit 1) (uuid "resistor") (at 12 25) (property "Reference" "R1") (property "Value" "10k")))')
        self.svg = self.root/'design-Circuit.svg'
        self.svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 80"><path d="M 1 1 L 2 2"/></svg>')
        self.doc = {'schema_version': 1, 'revision': 'b'*64, 'schematic_sha256': schematic.sha(self.source),
                    'inputs': [schematic.record(self.root,p) for p in (self.source,self.child)],
                    'sheets': [dict(schematic.record(self.root,self.svg),name='design-Circuit',svg=self.svg.read_text())],
                    'engine': 'test', 'parity': {'status': 'not_verified','finding': 'No source'},
                    'erc': {'status': 'findings','finding': 'One error'}, 'capabilities': [],
                    'violations': [{'sheet':'/Circuit/','type':'pin_not_connected','severity':'error','description':'Unconnected pin',
                                    'items':[{'description':'Symbol R1 [R] Pin 1','uuid':'pin','pos':{'x':999,'y':999}}]}]}

    def model(self):
        return workspace.model(self.root,self.doc,self.source,'a'*64)

    def test_locations_use_source_anchors_not_engine_report_positions(self):
        model=self.model();finding=model['report']['findings'][0]
        self.assertEqual(finding['locations'],[{'id':'resistor','reference':'R1','sheet':0,'x':12,'y':25}])
        self.assertEqual(finding['location_scope'],'component_anchor')
        TaskStore.validate(model['report'])

    def test_sheet_mismatch_is_explicit_and_duplicate_findings_keep_identity(self):
        self.doc['sheets'][0]['name']='unknown'
        self.doc['violations']*=2
        result=self.model()
        self.assertEqual(result['sheets'][0]['mapping'],'not_verified')
        self.assertEqual(result['components'],[])
        findings=result['report']['findings']
        self.assertNotEqual(findings[0]['id'],findings[1]['id'])
        self.assertTrue(all(f['location_scope']=='not_verified' and not f['locations'] for f in findings))

    def test_unbound_or_changed_child_refuses(self):
        self.child.write_text(self.child.read_text()+' ')
        with self.assertRaisesRegex(ValueError,'changed'): self.model()
        self.doc['inputs'].pop()
        with self.assertRaisesRegex(ValueError,'not a bound input'): self.model()

    def test_changed_evidence_has_separate_task_identity(self):
        before=self.model()['report']['review_id']
        self.doc['revision']='c'*64
        self.assertNotEqual(before,self.model()['report']['review_id'])

    def test_child_evidence_change_also_separates_component_selection(self):
        data={'checklist_context':{'inputs':{'board':{'sha256':'a'*64}}},'schematic_review':self.doc}
        before=workspace.selection_payload(data,self.model())
        self.doc['revision']='c'*64
        after=workspace.selection_payload(data,self.model())
        self.assertEqual(before['schematic_sha256'],after['schematic_sha256'])
        self.assertNotEqual(before['schematic_revision'],after['schematic_revision'])

    def test_linked_workspace_registers_erc_report_and_escapes_content(self):
        prep=self.root/'prep';prep.mkdir()
        self.doc['violations'][0]['description']='</script><script>unsafe</script>'
        data=copy.deepcopy(DATA)
        data.update(schematic_review=self.doc,checklist_context={'inputs':{'board':{'sha256':'a'*64}}})
        result=workspace.write(self.root,prep,data)
        (prep/'review.html').write_text('<a href="schematic-review.html">Schematic</a>')
        files=ReviewFiles(self.root,prep/'review.html')
        self.assertEqual(files.reviews[result['report']['review_id']],result['report'])
        self.assertNotIn('</script><script>unsafe',(prep/'schematic-review.html').read_text(encoding='utf-8'))
        skin=(Path(schematic.__file__).parent/'assets/review_theme.css').read_text()
        self.assertEqual((prep/'schematic-review.html').read_text(encoding='utf-8').count(skin),1)
        self.assertEqual(json.loads((prep/'schematic-workspace.json').read_text()),result)


if __name__=='__main__':
    unittest.main()

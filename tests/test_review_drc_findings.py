"""DRC detail must reach the rendered queue without dropping or inventing evidence."""
from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import zipfile
import unittest
from unittest.mock import patch

from kicad_fusion.review import drc_findings, checks, page, build, prepare
from kicad_fusion.review.server import ReviewFiles
from kicad_fusion.review.tasks import TaskStore, review_id
from tests.test_review_build import BuildTests


BOARD = '''(kicad_pcb (version 20241229)
 (gr_rect (start -20 -10) (end 40 30) (layer "Edge.Cuts"))
 (footprint "Connector" (layer "B.Cu") (at 5 6) (uuid "fp")
  (property "Reference" "J7")
  (pad "1" smd rect (at 1 0) (size 1.2 0.4) (layers "B.Cu" "B.Mask") (uuid "pad")))
 (segment (start 6 6) (end 9 6) (layer "B.Cu") (width 0.2) (uuid "track"))
 (zone (layer "F.Cu") (uuid "zone")))'''


def report():
    violation = {'type':'clearance','severity':'error','description':'Too close',
                 'items':[{'uuid':'pad','description':'localized pad text','pos':{'x':6,'y':6}},
                          {'uuid':'track','description':'localized track text','pos':{'x':8,'y':6}}]}
    return {'coordinate_units':'mm','kicad_version':'test','date':'execution time',
            'violations':[violation,copy.deepcopy(violation),
                          {'type':'future_type','severity':'warning','description':'Unknown type',
                           'items':[{'uuid':'zone','description':'Zone anchor','pos':{'x':0,'y':0}}]}],
            'unconnected_items':[], 'schematic_parity':[]}


class DrcFindingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.board=self.root/'board.kicad_pcb'
        self.board.write_text(BOARD);self.sha=hashlib.sha256(self.board.read_bytes()).hexdigest()

    def convert(self, doc=None):
        return drc_findings.from_report(doc or report(),self.board,self.sha,'check',{})

    def test_exact_multiset_of_engine_records_survives_including_duplicates(self):
        doc=report();doc['unconnected_items']=[copy.deepcopy(doc['violations'][0])]
        doc['schematic_parity']=[{'type':'missing_footprint','severity':'error','items':[]}]
        result=self.convert(doc);rows=result['findings']
        expected=Counter(json.dumps([key,row],sort_keys=True) for key in ('violations','unconnected_items','schematic_parity') for row in doc[key])
        actual=Counter(json.dumps([row['native_drc']['category'],row['native_drc']['record']],sort_keys=True) for row in rows)
        self.assertEqual(actual,expected);self.assertEqual(len({r['id'] for r in rows}),len(rows))
        self.assertEqual(result['counts']['native_drc_violations'],3)
        self.assertEqual(result['counts']['native_drc_items'],5)
        TaskStore.validate(result)

    def test_uuid_location_works_without_english_descriptions_and_avoids_zone_anchor(self):
        rows=self.convert()['findings'];self.assertEqual(rows[0]['references'],['J7'])
        self.assertEqual(rows[0]['side'],'bottom');self.assertEqual(rows[0]['bounds'],[5.5,5.5,8.5,6.5])
        self.assertNotIn('bounds',rows[-1]);self.assertEqual(rows[-1]['native_drc']['position_scope'],'not_verified')
        doc=report();doc['coordinate_units']='unsupported'
        self.assertTrue(all('bounds' not in r for r in self.convert(doc)['findings']))

    def test_cap_and_changed_board_are_not_silenced(self):
        doc=report();doc['violations']=[doc['violations'][0]]*499
        result=self.convert(doc)
        self.assertFalse(result['native_drc_coverage']['counts_reliable'])
        self.board.write_text(BOARD+' ')
        with self.assertRaisesRegex(ValueError,'match'):self.convert()

    def test_runner_preserves_report_and_distinguishes_violations_from_items(self):
        def native(board,out,**kwargs):
            Path(out).write_text(json.dumps(report()));return 5,'',''
        inputs={'board':{'path':str(self.board),'sha256':self.sha}}
        with patch('kicad_fusion.fab.gate.run_drc',side_effect=native):
            result=checks.kicad_runner(inputs,{'mode':'fresh_drc'})
        self.assertEqual(result['status'],'failed')
        self.assertIn('3 DRC violations (5 reported items)',result['finding'])
        self.assertNotIn('date',result['_native_drc']['report'])
        self.assertEqual(result['_native_drc']['report']['violations'],report()['violations'])

    def test_crash_with_report_is_tooling_failure(self):
        def native(board,out,**kwargs):
            Path(out).write_text(json.dumps(report()));return 2,'','tool failed'
        with patch('kicad_fusion.fab.gate.run_drc',side_effect=native):
            with self.assertRaisesRegex(ValueError,'could not be written'):
                checks.kicad_runner({'board':{'path':str(self.board),'sha256':self.sha}},{'mode':'fresh_drc'})

    def test_packaged_project_rules_and_schematic_travel_to_native_drc(self):
        package=self.root/'project.zip';project=b'{"board":{"design_settings":{"rules":{"min_clearance":0.31}}}}'
        content={'design.kicad_pcb':self.board.read_bytes(),'design.kicad_pro':project,'design.kicad_sch':b'schematic'}
        manifest={'files':{p:hashlib.sha256(v).hexdigest() for p,v in content.items()},'board':'design.kicad_pcb','project':'design.kicad_pro','schematic':'design.kicad_sch'}
        with zipfile.ZipFile(package,'w') as archive:
            for name,raw in content.items():archive.writestr('project/'+name,raw)
            archive.writestr('project/project-manifest.json',json.dumps(manifest))
        inputs={'board':{'path':str(self.board),'sha256':self.sha},'kicad_package':{'path':str(package),'sha256':hashlib.sha256(package.read_bytes()).hexdigest()}}
        def native(board,out,**options):
            self.assertEqual(Path(board).with_suffix('.kicad_pro').read_bytes(),project)
            self.assertEqual(Path(board).with_suffix('.kicad_sch').read_bytes(),b'schematic')
            self.assertTrue(options['schematic_parity'])
            Path(out).write_text(json.dumps(report()));return 5,'',''
        with patch('kicad_fusion.fab.gate.run_drc',side_effect=native):result=checks.kicad_runner(inputs,{'mode':'fresh_drc'})
        self.assertEqual(result['_native_drc']['report']['_review_project_context']['project_sha256'],hashlib.sha256(project).hexdigest())
        inputs['board']['sha256']='f'*64
        with self.assertRaisesRegex(ValueError,'board input changed'):checks.kicad_runner(inputs,{'mode':'fresh_drc'})

    def test_empty_bound_report_is_distinct_from_no_report(self):
        self.assertIsNone(page.merged_findings([],self.sha))
        self.assertIsNotNone(page.merged_findings([{'findings':[]}],self.sha))

    def test_component_queue_does_not_become_board_predecessor(self):
        component={'board_sha256':self.sha,'findings':[]};component['review_id']=review_id(component)
        entry=self.root/'review.html';entry.write_text('<script>const FINDING_REVIEW = null;</script><script>const COMPONENT_REVIEW = '+json.dumps(component)+';</script>')
        files=ReviewFiles(self.root,entry)
        self.assertIn(component['review_id'],files.reviews)
        self.assertIsNone(files.primary_review)
        self.assertIsNone(build.page_merged_review(self.root,self.root))


class DrcBuildTests(BuildTests):
    def test_native_report_is_manifest_bound_download_and_located_finding(self):
        self.make_source(extra_checks=[{'id':'native','gate':'G2','mode':'fresh_drc'}])
        source=self.root/'review-source.json';cfg=json.loads(source.read_bytes())
        rec=self.write('in/board.kicad_pcb',BOARD.encode());cfg['inputs']['board']=rec;cfg['evidence_binding']['board_sha256']=rec['sha256']
        source.write_text(json.dumps(cfg))
        def runner(inputs,check):
            doc=report();doc.pop('date')
            return {'status':'failed','finding':'3 DRC violations (5 reported items)',
                    '_native_drc':{'board_sha256':rec['sha256'],'report':doc}}
        result=build.build(self.root,'review-source.json',prepare=lambda *a,**kw:prepare.build_preparation(*a,**kw,runner=runner))
        folder=self.root/result['preparation'];model=build.page_merged_review(self.root,folder)
        self.assertEqual(len(model['findings']),3)
        row=model['findings'][0];self.assertEqual(row['bounds'],[25.5,15.5,28.5,16.5])
        self.assertEqual(row['location']['markers'][0]['x'],26)
        self.assertEqual(row['location']['markers'][0]['y'],16)
        files=ReviewFiles(self.root,folder/'review.html')
        raw=next(p for p in folder.glob('native-drc-*.json') if not p.name.endswith('-findings.json'))
        self.assertIn(raw.relative_to(self.root).as_posix(),files.downloads)
        raw.write_bytes(raw.read_bytes()+b' ')
        with self.assertRaises(ValueError):build.verify_delivery(self.root,result)


if __name__=='__main__':unittest.main()

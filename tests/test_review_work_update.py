"""Work outcomes are source-bound presentation, never gate approval."""
import copy
import unittest
from kicad_fusion.review import work_update

class WorkUpdateTests(unittest.TestCase):
    def data(self):
        return dict(schema_version=1,kind='review_work_update',source_id='trial',
                    board_sha256='b',schematic_sha256='s',manufacturing_approved=False,
                    work_state='completed',cad_changed_this_session=False,
                    recorded_at='2026-11-03T00:00:00+00:00',summary='<not approval>',
                    items=[dict(id='one',title='Review',status='not_completed',
                                result='Open',remaining='Checks',next_step='Inspect',
                                owner='Unassigned',references=[],finding_ids=['f'])])
    def validate(self,data):
        return work_update.validate(data,'trial',dict(board_sha256='b',schematic_sha256='s'))
    def test_outcomes_render_escaped_without_overriding_gate(self):
        data=self.validate(self.data())
        html=work_update.render(data)
        self.assertIn('&lt;not approval&gt;',html)
        self.assertIn('id="work-outcomes"',html)
        self.assertIn('data-work-finding="f"',html)
        self.assertIn('do not approve a release',html)
    def test_mismatched_identity_and_approval_rejected(self):
        for key,value in [('source_id','other'),('board_sha256','wrong'),('schematic_sha256','wrong'),('manufacturing_approved',True)]:
            data=self.data();data[key]=value
            with self.assertRaises(ValueError):self.validate(data)
    def test_missing_outcome_and_unknown_finding_rejected(self):
        data=self.data();data['items'][0]['next_step']=''
        with self.assertRaises(ValueError):self.validate(data)
        with self.assertRaises(ValueError):work_update.validate_findings(self.data(),{'findings':[]})
    def test_malformed_time_budget_is_rejected(self):
        data=self.data();data['finding_work']={'limit_seconds':3600}
        with self.assertRaises(ValueError):self.validate(data)

class ComponentDecisionTests(unittest.TestCase):
    def fixture(self):
        from kicad_fusion.review import component_decisions as c
        row=dict(reference='X1',value='V',package='P',side='top',nets='N')
        data={'items':[dict(id='d',references=['X1'],result='Pending',remaining='Evidence',next_step='Measure',owner='Unassigned',
            component_decision=dict(value='V',package='P',candidate='Candidate',selection_status='candidate',
            checks=[dict(category=k,status='missing_information',missing='Data',why='Qualification',close_when='Measured') for k in c.CATEGORIES]))]}
        return c,row,data
    def test_decision_groups_link_to_shared_component_surface(self):
        c,row,data=self.fixture();html=c.render(data,[row])
        self.assertIn('review-components-focus',html)
        self.assertIn('0 confirmed problems',html)
        self.assertIn('Candidate only',html)
    def test_verified_without_evidence_and_missing_component_rejected(self):
        c,row,data=self.fixture()
        with self.assertRaises(ValueError):c.render(data,[])
        data['items'][0]['component_decision']['checks'][0]['status']='verified'
        with self.assertRaises(ValueError):c.render(data,[row])

class FindingWorkReportTests(unittest.TestCase):
    def report(self,limit=120):
        return dict(schema_version=1,limit_seconds=limit,allocated_effort_seconds=30,
                    intervals=[dict(ended='2026-11-03T00:01:00Z')],
                    findings=[dict(finding='f',seconds=60,allocated=30,
                                   remaining_seconds=max(0,limit-60),status='pending',
                                   reason='<measured>',next_step='Inspect',evidence=['measurement'])])
    def test_configurable_budget_and_escaped_render(self):
        from kicad_fusion.review import work_report as w
        for limit in (30,120,3600):
            report=self.report(limit);w.validate(report);page=w.render(report)
            self.assertIn(w.duration(limit)+' maximum each',page)
            self.assertIn('&lt;measured&gt;',page)
            self.assertNotIn('one-hour',page)
    def test_invalid_budget_and_unclosed_intervals(self):
        from kicad_fusion.review import work_report as w
        for limit in (0,-1,True,float('nan'),float('inf'),'3600'):
            report=self.report();report['limit_seconds']=limit
            with self.assertRaises(ValueError):w.validate(report)
        report=self.report();report['intervals'][0]['ended']=None
        with self.assertRaises(ValueError):w.validate(report)
        report=self.report();report['findings'][0]['remaining_seconds']=999
        with self.assertRaises(ValueError):w.validate(report)
    def test_outcome_integration(self):
        data=WorkUpdateTests().data();data['finding_work']=self.report()
        WorkUpdateTests().validate(data)
        self.assertIn('id="finding-work-times"',work_update.render(data))

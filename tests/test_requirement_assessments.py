"""Requirement verdicts need current independent evidence and atomic rebinding."""
import json
from kicad_fusion.review import workbench, build
from tests.test_review_workbench_inputs import Inputs

class AssessmentEvidence(Inputs):
    def setUp(self):
        super().setUp()
        self.prepare()
        self.bind_all()

    def assessment(self, role='holes_check'):
        cfg=json.loads((self.root/'review-source.json').read_bytes())
        return {'schema_version':1,'board_sha256':self.board_sha(),
                'specification_sha256':build.sha(self.root/'spec/spec.yaml'),
                'rows':{'REQ-001':{'verdict':'fail','summary':'Scoped measured result',
                                   'evidence_role':role,'evidence_sha256':cfg['inputs'][role]['sha256']}}}

    def write_assessment(self, record):
        (self.root/'spec/verification.json').write_text(json.dumps(record),encoding='utf-8')

    def bind_assessment(self, record):
        self.write_assessment(record)
        return workbench.bind(self.root,verification='spec/verification.json')

    def test_specification_and_planning_documents_cannot_verify_requirements(self):
        for role in (workbench.SPECIFICATION_ROLE, workbench.DECISION_RECORD_ROLE):
            record=self.assessment(role);record['rows']['REQ-001']['verdict']='pass'
            before=self.files()
            with self.subTest(role=role), self.assertRaises(ValueError):self.bind_assessment(record)
            self.assertEqual(self.files(),before)

    def test_other_board_report_is_not_accepted_by_repinning_it(self):
        path=self.root/'spec/holes.json';report=json.loads(path.read_bytes())
        report['board_sha256']='0'*64;path.write_text(json.dumps(report))
        record=self.assessment();record['rows']['REQ-001']['evidence_sha256']=build.sha(path)
        self.write_assessment(record);before=self.files()
        with self.assertRaises(ValueError):
            workbench.bind(self.root,holes_check='spec/holes.json',verification='spec/verification.json')
        self.assertEqual(self.files(),before)

    def test_retained_assessment_blocks_a_mismatched_spec_before_commit(self):
        self.bind_assessment(self.assessment())
        path=self.root/'spec/spec.yaml';path.write_text(path.read_text().replace('revision: 2','revision: 3'))
        before=self.files()
        with self.assertRaisesRegex(ValueError,'board or specification hash mismatch'):
            workbench.bind(self.root,specification='spec/spec.yaml')
        self.assertEqual(self.files(),before)

    def test_explicit_clear_allows_changed_spec_and_returns_rows_to_unverified(self):
        self.bind_assessment(self.assessment())
        path=self.root/'spec/spec.yaml';path.write_text(path.read_text().replace('revision: 2','revision: 3'))
        result=workbench.bind(self.root,specification='spec/spec.yaml',clear_verification=True)
        self.assertIsNotNone(result['cleared_verification'])
        blob,_=self.blob()
        self.assertEqual(blob['specification']['counts']['verdict'],[{'name':'not_verified','count':2}])
        self.assertTrue(all('assessment' not in r for r in blob['specification']['rows']))

    def test_matching_replacement_can_be_bound_with_new_spec(self):
        self.bind_assessment(self.assessment())
        path=self.root/'spec/spec.yaml';path.write_text(path.read_text().replace('revision: 2','revision: 3'))
        self.write_assessment(self.assessment())
        workbench.bind(self.root,specification='spec/spec.yaml',verification='spec/verification.json')
        blob,_=self.blob();self.assertEqual(blob['specification']['rows'][0]['verdict'],'fail')

    def test_stale_retained_assessment_bytes_refuse_unrelated_bind(self):
        self.bind_assessment(self.assessment());path=self.root/'spec/verification.json'
        path.write_text(path.read_text()+' ');before=self.files()
        with self.assertRaisesRegex(ValueError,'no longer matches its pin'):
            workbench.bind(self.root,sheet='spec/sheet.md')
        self.assertEqual(self.files(),before)

    def test_retained_evidence_bytes_are_rechecked_before_rebinding(self):
        self.bind_assessment(self.assessment());path=self.root/'spec/holes.json'
        path.write_text(path.read_text()+' ');before=self.files()
        with self.assertRaisesRegex(ValueError,'no longer matches its pin'):
            workbench.bind(self.root,sheet='spec/sheet.md')
        self.assertEqual(self.files(),before)

    def test_binding_and_clearing_are_mutually_exclusive(self):
        before=self.files()
        with self.assertRaisesRegex(ValueError,'not both'):
            workbench.bind(self.root,verification='spec/verification.json',clear_verification=True)
        self.assertEqual(self.files(),before)

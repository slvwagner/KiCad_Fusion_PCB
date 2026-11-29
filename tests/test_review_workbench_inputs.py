"""The second slice of the workbench page (shown as EPDP), on synthetic projects.

The decision record, the owner statements, the model map and the model check
result are ordinary hash-bound inputs like the specification; the links between
them are built at build time; a revision switch is reported by the bind command;
a bind writes both of its files or neither; the page says EPDP and still states
every empty state in words.  No KiCad, no browser.
"""
import contextlib, io, json, unittest
from pathlib import Path
from unittest import mock

from kicad_fusion.review import build as build_mod
from kicad_fusion.review import page as page_mod
from kicad_fusion.review import workbench
from kicad_fusion.verify import fiducials, holes
from tests.test_review_workbench import Project, blob_of

SPEC = '''schema_version: 1
kind: project_specification
project: demo
title: "Demo board"
revision: 2
draft: true
references:
  - {id: REF-DD, what: "Decisions", path: "spec/record.md"}
  - {id: REF-ADD, what: "Later statements", path: "spec/later.md"}
requirements:
  - id: REQ-001
    statement: "U9 shall be decoupled by C4."
    rationale: "Owner (addendum 2): decouple it."
    source: {origin: stated-by-owner, ref: [DD-001, REF-ADD], decided: owner}
    status: proposed
  - id: REQ-002
    statement: "The supply shall be chosen."
    source: {origin: proposed-by-agent, ref: REF-DD}
    status: superseded
    superseded_by: REQ-003
    superseded_reason: "DD-002 closed it (addendum 1)"
    r1_status: tbd
  - id: REQ-003
    statement: "The supply shall be 10 V."
    source: {origin: stated-by-owner, ref: [DD-002, DD-001], decided: owner-on-recommendation}
    status: proposed
'''

SHEET = '''# Sheet

## A. First questions

| # | Question | Why it matters | Unblocks |
|---|---|---|---|
| 1 | Which supply? | It sets the regulator. | REQ-002 |

### Answered since the last sheet

| earlier question | Your answer | Row it produced |
|---|---|---|
| 4: one layout? | Yes | REQ-003 |
'''

RECORD = '''# Decisions

## DD-001 Decoupling

**Decided: Owner.**

Every part gets a capacitor </script> (see DD-002).

## DD-002 Supply

**Decided: Owner, on recommendation.**

| Item | Decision |
|---|---|
| Supply | 10 V |

## DD-003 Unused

**Decided: Owner.**

## Not decided

| Item | State |
|---|---|
| Filter | Agent proposal |
'''

LATER = '''# Later statements

| # | Statement (owner) | Replaces or adds |
|---|---|---|
| 1 | The supply is 10 V. | Power |
| 2 | Decouple every part. | Layout |
| 3 | Nothing cites this one. | None |
'''

MAP = {'schema_version': 1, 'note': 'Models from the supplied assembly.', 'missing_models': ['C4'],
       'models': {'@U9': {'path': 'models/u9.step', 'sha256': 'a' * 12, 'footprint': 'QFN'}}}


def check_result(board_sha, map_sha):
    return {'schema_version': 1, 'tool': 'the.fit.tool', 'board': {'sha256': board_sha},
            'model_map': {'sha256': map_sha}, 'board_checks': {},
            'parts': [{'reference': 'U9', 'side': 'top', 'footprint': 'QFN', 'status': 'mismatch',
                       'source': 'model map entry @U9', 'model': {'declared_path': 'models/u9.step'},
                       'checks': {'file': {'status': 'pass'},
                                  'seat': {'status': 'mismatch', 'seat_mm': -0.71,
                                           'detail': 'sunk 0.71 mm into the board'},
                                  'height': {'status': 'not checked: no height limit supplied'}}}],
            'unmodelled': [{'reference': 'C4', 'side': 'top', 'footprint': 'CAP',
                            'status': 'declared without a model (missing_models)'}],
            'summary': {'exit_code': 5, 'scope': 'fit screen only',
                        'mismatches': [{'reference': 'U9', 'check': 'seat'}]}}


class Inputs(Project):

    def prepare(self):
        self.build_page(findings=True, use_kicad_board=True)
        (self.root / 'spec').mkdir(exist_ok=True)
        for name, text in (('spec.yaml', SPEC), ('sheet.md', SHEET), ('record.md', RECORD),
                           ('later.md', LATER)):
            (self.root / 'spec' / name).write_text(text, encoding='utf-8')
        (self.root / 'spec/map.json').write_text(json.dumps(MAP), encoding='utf-8')
        self.write_check()
        self.write_board_checks()

    def board_path(self):
        contract = json.loads((self.root / 'review-source.json').read_bytes())
        return self.root / contract['inputs']['board']['path']

    def write_board_checks(self):
        """The two board checks, run by their own tools on the fixture board."""
        for name, report in (('fiducials.json', fiducials.check(self.board_path())[1]),
                             ('holes.json', holes.check(self.board_path())[1])):
            (self.root / 'spec' / name).write_text(json.dumps(report), encoding='utf-8')

    def board_sha(self):
        return json.loads((self.root / 'review-source.json').read_bytes())['inputs']['board']['sha256']

    def write_check(self, board_sha=None):
        (self.root / 'spec/check.json').write_text(json.dumps(check_result(
            board_sha or self.board_sha(), build_mod.sha(self.root / 'spec/map.json'))), encoding='utf-8')

    def bind_all(self, **options):
        return workbench.bind(self.root, 'spec/spec.yaml', 'spec/sheet.md', decisions='spec/record.md',
                              statements='spec/later.md', model_map='spec/map.json',
                              model_check='spec/check.json',
                              fiducial_check='spec/fiducials.json',
                              holes_check='spec/holes.json', **options)

    def build(self):
        result = build_mod.build(self.root, 'review-source.json')
        return self.root / result['preparation']

    def blob(self):
        prep = self.build()
        return blob_of((prep / workbench.PAGE_NAME).read_text(encoding='utf-8')), prep

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = workbench.main(['bind', '--root', str(self.root)] + list(argv))
        return code, out.getvalue(), err.getvalue()

    def files(self):
        return ((self.root / 'review-source.json').read_bytes(),
                (self.root / 'in/policy.json').read_bytes())


class BoundInputsTests(Inputs):

    def test_every_role_is_a_declared_hash_bound_input_and_reports_its_binding(self):
        self.prepare()
        assessment = {
            'schema_version': 1,
            'board_sha256': self.board_sha(),
            'specification_sha256': build_mod.sha(self.root / 'spec/spec.yaml'),
            'rows': {'REQ-001': {
                'verdict': 'fail', 'summary': 'The measured feature differs.',
                'evidence_role': 'holes_check',
                'evidence_sha256': build_mod.sha(self.root / 'spec/holes.json'),
            }},
        }
        path = self.root / 'spec/verification.json'
        path.write_text(json.dumps(assessment), encoding='utf-8')
        report = self.bind_all(verification='spec/verification.json')['bound']
        contract = json.loads((self.root / 'review-source.json').read_bytes())
        policy = self.policy()
        for name, (key, role) in workbench.ROLES.items():
            self.assertEqual(policy['page'][key], role)
            self.assertEqual(contract['inputs'][role]['sha256'],
                             build_mod.sha(self.root / contract['inputs'][role]['path']))
            self.assertEqual((report[name]['role'], report[name]['previous'], report[name]['changed']),
                             (role, None, True))
        self.assertEqual(report['decisions']['decisions'], ['DD-001', 'DD-002', 'DD-003'])
        self.assertEqual(report['decisions']['not_decided'], 1)
        self.assertEqual(report['statements']['statements'], 3)
        self.assertEqual(report['decision_sheet']['answered'], 1)
        self.assertEqual((report['model_check']['parts'], report['model_check']['mismatches']), (1, 1))
        self.assertEqual(report['specification']['superseded_rows'], 1)
        blob, prep = self.blob()
        spec = blob['specification']
        self.assertEqual(spec['headline']['not_verified'], 1)
        self.assertEqual(spec['counts']['verdict'], [{'name':'fail','count':1}, {'name':'not_verified','count':1}])
        self.assertEqual(spec['rows'][0]['assessment']['summary'], 'The measured feature differs.')
        assessment['board_sha256'] = '0' * 64
        path.write_text(json.dumps(assessment), encoding='utf-8')
        before = self.files()
        with self.assertRaisesRegex(ValueError, 'board or specification hash mismatch'):
            self.bind_all(verification='spec/verification.json')
        self.assertEqual(self.files(), before)
        for key, role in (('decision_record', workbench.DECISION_RECORD_ROLE),
                          ('owner_statements', workbench.OWNER_STATEMENTS_ROLE),
                          ('model_map', workbench.MODEL_MAP_ROLE),
                          ('model_check', workbench.MODEL_CHECK_ROLE)):
            self.assertEqual(blob['hashes'][key], contract['inputs'][role]['sha256'])
        context = json.loads((prep / 'review-context.json').read_bytes())
        self.assertIn('deliveries/', context['inputs'][workbench.DECISION_RECORD_ROLE]['path'])

    def test_decisions_and_requirements_link_both_ways_through_source_ref(self):
        self.prepare()
        self.bind_all()
        blob, _ = self.blob()
        rows = {row['id']: row for row in blob['specification']['rows']}
        self.assertEqual(rows['REQ-001']['decisions'], ['DD-001'])
        self.assertEqual(rows['REQ-003']['decisions'], ['DD-002', 'DD-001'])
        self.assertEqual(rows['REQ-002']['decisions'], [])       # it cites the record, not a decision
        decisions = {item['id']: item for item in blob['decisions']['decisions']}
        self.assertEqual(decisions['DD-001']['rows'], ['REQ-001', 'REQ-003'])
        self.assertEqual(decisions['DD-002']['rows'], ['REQ-003'])
        self.assertEqual(decisions['DD-003']['rows'], [])
        self.assertEqual((decisions['DD-001']['mark_text'], decisions['DD-002']['mark_text']),
                         ('your decision', 'your decision on recommendation'))
        self.assertEqual(blob['decisions']['reference_ids'], ['REF-DD'])
        self.assertEqual(blob['decisions']['record_rows'], ['REQ-002'])
        self.assertEqual([r['item'] for r in blob['decisions']['not_decided']['rows']], ['Filter'])
        self.assertNotIn('Filter', [item['title'] for item in blob['decisions']['decisions']])

    def test_statements_link_to_the_rows_that_name_them(self):
        self.prepare()
        self.bind_all()
        blob, _ = self.blob()
        statements = {item['number']: item['rows'] for item in blob['statements']['rows']}
        self.assertEqual(statements, {'1': ['REQ-002'], '2': ['REQ-001'], '3': []})
        rows = {row['id']: row['statements'] for row in blob['specification']['rows']}
        self.assertEqual(rows, {'REQ-001': ['2'], 'REQ-002': ['1'], 'REQ-003': []})
        self.assertEqual(blob['statements']['reference_ids'], ['REF-ADD'])
        self.assertEqual(blob['statements']['record_rows'], ['REQ-001'])
        self.assertIn('not an approved trace', blob['statements']['link_basis'])

    def test_superseded_rows_are_shown_but_not_counted(self):
        self.prepare()
        self.bind_all()
        blob, _ = self.blob()
        spec = blob['specification']
        self.assertEqual(spec['headline'], {'not_verified': 2, 'total': 2, 'superseded': 1})
        row = spec['rows'][1]
        self.assertEqual((row['status'], row['superseded']['by'], row['superseded']['known'],
                          row['superseded']['previous_status']), ('superseded', 'REQ-003', True, 'tbd'))
        self.assertEqual(blob['questions']['answered'],
                         {'title': 'Answered since the last sheet',
                          'rows': [{'question': '4: one layout?', 'answer': 'Yes', 'rows': 'REQ-003'}]})

    def test_model_status_per_reference_is_the_reports_own(self):
        self.prepare()
        self.bind_all()
        blob, _ = self.blob()
        models = blob['models']
        self.assertEqual((models['map']['note'], models['map']['missing']),
                         ('Models from the supplied assembly.', ['C4']))
        part = models['parts']['U9']
        self.assertEqual((part['source']['state'], part['source']['text'], part['check']['state']),
                         ('modelled', 'model map entry @U9', 'mismatch'))
        self.assertEqual([(c['name'], c['state']) for c in part['check']['checks']],
                         [('file', 'pass'), ('seat', 'mismatch'), ('height', 'not_checked')])
        missing = models['parts']['C4']
        self.assertEqual((missing['source']['state'], missing['check'], missing['unmodelled']['status']),
                         ('no_model', None, 'declared without a model (missing_models)'))
        other = models['parts']['R7']          # on the board, in neither file
        self.assertEqual((other['source']['state'], other['check'], other['unmodelled']),
                         ('unknown', None, None))
        self.assertEqual(models['check']['mismatches'],
                         [{'reference': 'U9', 'scope': 'part', 'check': 'seat',
                           'detail': 'sunk 0.71 mm into the board', 'side': 'top'}])
        self.assertEqual(models['check']['scope'], 'fit screen only')

    def test_without_the_new_inputs_each_is_absent_and_said_so(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml')
        prep = self.build()
        html = (prep / workbench.PAGE_NAME).read_text(encoding='utf-8')
        blob = blob_of(html)
        self.assertIsNone(blob['decisions'])
        self.assertIsNone(blob['statements'])
        self.assertEqual((blob['models']['map'], blob['models']['check']), (None, None))
        self.assertEqual(blob['models']['parts']['U9'], {'source': None, 'check': None, 'unmodelled': None})
        self.assertEqual([row['decisions'] for row in blob['specification']['rows']], [[], [], []])
        for sentence in ('No decision record is bound.', 'No owner statements are bound.',
                         'not checked: no model map and no model check result are bound to this review',
                         'No dates yet. You set them.', 'No cost workbook yet.',
                         'Claude (not connected)',
                         'read-only: decisions are recorded in the next step'):
            self.assertIn(sentence, html)
        self.assertIn('not checked', blob['models']['no_check'])

    def test_a_check_made_with_another_map_cancels_the_build(self):
        self.prepare()
        self.bind_all()
        changed = dict(MAP, note='edited after the check ran')
        (self.root / 'spec/map.json').write_text(json.dumps(changed), encoding='utf-8')
        workbench.bind(self.root, model_map='spec/map.json')
        with self.assertRaisesRegex(ValueError, 'made with another model map'):
            self.build()

    def test_the_record_text_cannot_leave_its_script_element(self):
        self.prepare()
        self.bind_all()
        html = (self.build() / workbench.PAGE_NAME).read_text(encoding='utf-8')
        self.assertNotIn('capacitor </script>', html)
        self.assertIn('capacitor <\\/script>', html)


class PageNameTests(Inputs):

    def test_the_page_is_called_epdp_and_the_review_page_links_it_by_that_name(self):
        self.prepare()
        self.bind_all()
        prep = self.build()
        html = (prep / workbench.PAGE_NAME).read_text(encoding='utf-8')
        self.assertIn('<title>EPDP</title>', html)
        self.assertIn('<strong title="Electronic Product Development Process">EPDP</strong>', html)
        self.assertIn("document.title='EPDP · '+data.title", html)
        self.assertNotIn('Product workbench', html.split('<script', 1)[0])
        review = (prep / 'review.html').read_text(encoding='utf-8')
        self.assertEqual(review.count(
            '<a href="workbench.html" title="Electronic Product Development Process">EPDP</a>'), 1)

    def test_the_3d_pane_fit_is_asked_for_by_this_page_only(self):
        self.prepare()
        self.bind_all()
        prep = self.build()
        option = "window.BOARD3D_OPTIONS={fit:'pane'}"
        self.assertEqual(page_mod._load('workbench.html').count(option), 1)
        self.assertIn(option, (prep / workbench.PAGE_NAME).read_text(encoding='utf-8'))
        self.assertNotIn(option, (prep / 'review.html').read_text(encoding='utf-8'))
        viewer = page_mod._load('viewer3d/viewer3d.js')
        # without the option the preset distance is the one it always was
        self.assertIn("const fitPane=window.BOARD3D_OPTIONS?.fit==='pane';", viewer)
        self.assertIn('):radius*2.2;', viewer)

    def test_a_project_that_did_not_opt_in_gets_no_epdp_link_and_no_page(self):
        self.prepare()
        prep = self.build()
        review = (prep / 'review.html').read_text(encoding='utf-8')
        self.assertFalse((prep / workbench.PAGE_NAME).exists())
        self.assertNotIn('EPDP', review)
        self.assertNotIn('workbench.html', review)


class BindCommandTests(Inputs):

    def test_binding_the_next_revision_reports_the_previous_binding(self):
        self.prepare()
        first = workbench.bind(self.root, 'spec/spec.yaml')['bound']['specification']
        self.assertEqual((first['previous'], first['changed'], first['revision']), (None, True, '2'))
        self.assertNotIn('previous_revision', first)
        (self.root / 'spec/spec-next.yaml').write_text(SPEC.replace('revision: 2', 'revision: 3'),
                                                       encoding='utf-8')
        code, out, _ = self.run_main('--specification', 'spec/spec-next.yaml')
        self.assertEqual(code, 0)
        second = json.loads(out)['bound']['specification']
        self.assertEqual(second['previous'], {'path': 'spec/spec.yaml',
                                              'sha256': build_mod.sha(self.root / 'spec/spec.yaml')})
        self.assertEqual((second['changed'], second['switched_file'], second['revision'],
                          second['previous_revision'], second['path']),
                         (True, True, '3', '2', 'spec/spec-next.yaml'))
        contract = json.loads((self.root / 'review-source.json').read_bytes())
        self.assertEqual(contract['inputs'][workbench.SPECIFICATION_ROLE]['path'], 'spec/spec-next.yaml')
        blob, _ = self.blob()
        self.assertEqual(blob['specification']['revision'], '3')

    def test_binding_the_same_bytes_again_changes_nothing_and_says_so(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml')
        again = workbench.bind(self.root, 'spec/spec.yaml')['bound']['specification']
        self.assertEqual(again['changed'], False)
        self.assertEqual(again['previous'], {'path': again['path'], 'sha256': again['sha256']})

    def test_roles_that_are_not_named_keep_their_binding(self):
        self.prepare()
        self.bind_all()
        before = json.loads((self.root / 'review-source.json').read_bytes())['inputs']
        code, out, _ = self.run_main('--statements', 'spec/later.md')
        self.assertEqual(code, 0)
        self.assertEqual(list(json.loads(out)['bound']), ['statements'])
        after = json.loads((self.root / 'review-source.json').read_bytes())['inputs']
        self.assertEqual(after, before)

    def test_refusals_exit_2_and_write_nothing(self):
        self.prepare()
        before = self.files()
        (self.root / 'spec/other-board.json').write_text(
            json.dumps(check_result('0' * 12, build_mod.sha(self.root / 'spec/map.json'))), encoding='utf-8')
        (self.root / 'spec/bad-record.md').write_text('## DD-001 a\n\n## DD-001 b\n', encoding='utf-8')
        (self.root / 'spec/bad-map.json').write_text('{"schema_version": 1}', encoding='utf-8')
        for argv, message in (((), 'Nothing to bind'),
                              (('--decisions', 'spec/record.md'), 'No project specification is bound yet'),
                              (('--specification', 'spec/spec.yaml', '--decisions', 'spec/bad-record.md'),
                               'duplicate decision id'),
                              (('--specification', 'spec/spec.yaml', '--model-map', 'spec/bad-map.json'),
                               'no models mapping'),
                              (('--specification', 'spec/spec.yaml', '--model-check', 'spec/other-board.json'),
                               'made for another board'),
                              (('--specification', 'spec/spec.yaml', '--statements', 'spec/missing.md'), ''),
                              (('--specification', 'spec/spec.yaml', '--model-check', '../check.json'), '')):
            code, out, err = self.run_main(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn(message, json.loads(err)['error'])
            self.assertEqual(self.files(), before, argv)

    def test_a_check_is_read_against_the_map_it_is_bound_with(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml', model_map='spec/map.json')
        (self.root / 'spec/map.json').write_text(json.dumps(dict(MAP, note='moved')), encoding='utf-8')
        before = self.files()
        code, _, err = self.run_main('--model-map', 'spec/map.json', '--model-check', 'spec/check.json')
        self.assertEqual(code, 2)
        self.assertIn('made with another model map', err)
        self.assertEqual(self.files(), before)

    def test_a_write_that_fails_leaves_both_files_as_they_were(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml')
        before = self.files()
        real = Path.write_bytes

        def full_disk(path, data):
            if path.name == 'review-source.json.binding':
                real(path, b'')                      # what a full volume leaves behind
                raise OSError(28, 'No space left on device')
            return real(path, data)

        with mock.patch.object(Path, 'write_bytes', full_disk):
            code, _, err = self.run_main('--decisions', 'spec/record.md')
        self.assertEqual(code, 2)
        self.assertIn('No space left on device', err)
        self.assertEqual(self.files(), before)
        self.assertEqual(sorted(p.name for p in self.root.rglob('*.binding')), [])
        # and the next bind works
        self.assertEqual(self.run_main('--decisions', 'spec/record.md')[0], 0)
        build_mod.load_policy(self.root, build_mod.load_source(self.root, self.root / 'review-source.json'))


if __name__ == '__main__':
    unittest.main()

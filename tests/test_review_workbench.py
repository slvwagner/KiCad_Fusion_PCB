"""The product workbench page (``review/workbench.py``, shown as EPDP), on synthetic projects.

What is asserted is the contract the page depends on, not its looks: the
specification and the decision sheet are ordinary hash-bound inputs (a moved
file cancels the build), the page is assembled from the review page's own
fragments (one identity, one board blob shape, the same DOM), every whole-line
marker is substituted exactly once, a project that did not opt in is untouched,
and each empty state is said in words.  No KiCad, no browser.
"""
import contextlib, io, json, re, tempfile, unittest
from pathlib import Path

from kicad_fusion.review import build as build_mod
from kicad_fusion.review import page as page_mod
from kicad_fusion.review import workbench
from kicad_fusion.review.server import ReviewFiles
from tests import test_review_page_board as board_fixture

ids_of = board_fixture.ids_of

SPEC = '''schema_version: 1
kind: project_specification
project: demo
title: "Demo board"
revision: 3
draft: true
profiles:
  discipline: [electronics]
  firmware: {state: not_applicable, ruling: {reason: "none", authorized_by: owner}}
  mechanics: TBD
requirements:
  - {id: REQ-001, kind: requirement, statement: "U9 shall be decoupled by C4.",
     source: {origin: stated-by-owner}, priority: MUST, status: proposed,
     verification: [{method: I, stage: review, criterion: "R7 is fitted"}]}
  - {id: REQ-002, kind: constraint, statement: "Supply voltage </script> and U90.",
     value: {min: 8, max: 36, unit: V},
     source: {origin: proposed-by-agent}, priority: MUST, status: tbd, verification: []}
'''

SHEET = '''# Sheet

## A. First questions

| # | Question | Why it matters | Unblocks |
|---|---|---|---|
| 1 | Which supply? | It sets the regulator. | REQ-002 |
'''

EMPTY_STATES = ('No project specification', 'No dates yet. You set them.',
                'No cost workbook yet.', 'Claude (not connected)',
                'read-only: decisions are recorded in the next step')


def blob_of(html):
    text = re.search(r'<script type="application/json" id="workbench-data">(.*?)</script>',
                     html, re.S).group(1)
    return json.loads(text.replace('<\\/', '</'))


class Project(unittest.TestCase):
    """A synthetic review project, built by the board-page fixture.

    Composition, not inheritance: the fixture's own tests are not run again.
    """

    def setUp(self):
        self.fixture = board_fixture.PageBoardTests('build_page')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.root = self.fixture.root

    def build_page(self, **options):
        return self.fixture.build_page(**options)

    def make_source(self):
        return self.fixture.make_source()

    def policy(self):
        return self.fixture.policy()


class WorkbenchBuildTests(Project):
    """The whole build, with a synthetic board, a specification and a sheet."""

    def prepare(self, findings=True, use_kicad_board=True):
        # The fixture builds once to put a board and findings into the contract.
        self.build_page(findings=findings, use_kicad_board=use_kicad_board)
        (self.root / 'spec').mkdir(exist_ok=True)
        (self.root / 'spec/spec.yaml').write_text(SPEC, encoding='utf-8')
        (self.root / 'spec/sheet.md').write_text(SHEET, encoding='utf-8')

    def build(self):
        result = build_mod.build(self.root, 'review-source.json')
        prep = self.root / result['preparation']
        return result, prep

    def test_no_opt_in_writes_no_workbench_and_no_link(self):
        self.prepare()
        result, prep = self.build()
        self.assertFalse((prep / workbench.PAGE_NAME).exists())
        self.assertNotIn('workbench.html', (prep / 'review.html').read_text(encoding='utf-8'))
        self.assertNotIn('workbench.html', json.loads((prep / 'manifest.json').read_bytes())['files'])

    def test_bound_build_writes_a_manifest_listed_page_with_the_bound_hashes(self):
        self.prepare()
        bound = workbench.bind(self.root, 'spec/spec.yaml', 'spec/sheet.md')
        self.assertEqual(bound['requirements'], 2)
        self.assertEqual(bound['first_questions'], 1)
        result, prep = self.build()
        html = (prep / workbench.PAGE_NAME).read_text(encoding='utf-8')
        manifest = json.loads((prep / 'manifest.json').read_bytes())
        self.assertEqual(manifest['files']['workbench.html'], build_mod.sha(prep / 'workbench.html'))
        blob = blob_of(html)
        contract = json.loads((self.root / 'review-source.json').read_bytes())
        self.assertEqual(blob['hashes']['specification'],
                         contract['inputs'][workbench.SPECIFICATION_ROLE]['sha256'])
        self.assertEqual(blob['hashes']['specification'], build_mod.sha(self.root / 'spec/spec.yaml'))
        self.assertEqual(blob['hashes']['decision_sheet'], build_mod.sha(self.root / 'spec/sheet.md'))
        self.assertEqual(blob['hashes']['board'], contract['inputs']['board']['sha256'])
        self.assertEqual(blob['review']['fingerprint'],
                         json.loads((prep / 'review-context.json').read_bytes())['review_fingerprint'])
        # the page read the delivered, immutable copy, not the working file
        context = json.loads((prep / 'review-context.json').read_bytes())
        self.assertIn('deliveries/', context['inputs'][workbench.SPECIFICATION_ROLE]['path'])

    def test_rows_links_and_headline_come_from_the_build(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml', 'spec/sheet.md')
        blob = blob_of((self.build()[1] / workbench.PAGE_NAME).read_text(encoding='utf-8'))
        spec = blob['specification']
        self.assertEqual([r['id'] for r in spec['rows']], ['REQ-001', 'REQ-002'])
        self.assertEqual(spec['headline'], {'not_verified': 2, 'total': 2, 'superseded': 0})
        self.assertEqual({r['verdict'] for r in spec['rows']}, {'not_verified'})
        named = {r['id']: [(n['reference'], n['fields']) for n in r['named']] for r in spec['rows']}
        self.assertEqual(sorted(named['REQ-001']),
                         [('C4', ['statement']), ('R7', ['criterion']), ('U9', ['statement'])])
        self.assertEqual(named['REQ-002'], [])           # U90 is not U9
        self.assertEqual(spec['reverse'], {'U9': ['REQ-001'], 'C4': ['REQ-001'], 'R7': ['REQ-001']})
        self.assertEqual(spec['named_rows'], 1)
        self.assertIn('not an approved allocation', spec['link_basis'])
        self.assertEqual([p['name'] for p in spec['profiles']], ['discipline', 'firmware', 'mechanics'])
        self.assertEqual(blob['questions']['rows'],
                         [{'number': '1', 'question': 'Which supply?',
                           'why': 'It sets the regulator.', 'unblocks': 'REQ-002'}])

    def test_page_is_assembled_from_the_review_fragments(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml', 'spec/sheet.md')
        result, prep = self.build()
        html = (prep / workbench.PAGE_NAME).read_text(encoding='utf-8')
        review = (prep / 'review.html').read_text(encoding='utf-8')
        for marker in workbench.MARKERS:
            self.assertNotIn(marker, html, marker + ' survived')
        self.assertNotIn('/*__', html.split('<script', 1)[0])
        self.assertNotIn('<iframe', html.lower())
        self.assertEqual(html.count('const DATA = '), 1)
        self.assertEqual(html.count('const FINDING_REVIEW = '), 1)
        # the same board and findings statements as the review page, byte for byte
        statement = re.search(r'const DATA = .*?;\nconst FINDING_REVIEW = .*?;\n', review, re.S).group(0)
        self.assertIn(statement, html)
        # the same board DOM as the review page
        fragment = page_mod.board_fragment()
        self.assertIn(fragment, html)
        self.assertIn(fragment.replace('<main id="board-view">', '<main id="board-view" hidden>', 1), review)
        self.assertEqual(html.count('<main'), 1)
        found, dupes = ids_of(html)
        self.assertEqual(dupes, [], 'duplicate element ids: ' + ', '.join(sorted(set(dupes))))
        for needed in ('review-navigation', 'theme-toggle', 'board-view', 'finding-panel',
                       'component-inspector', 'wb-rows', 'wb-inspector', 'wb-status',
                       'wb-scope', 'wb-profiles', 'wb-profiles-all'):
            self.assertIn(needed, found)
        # the board pane states the review page's own scope note, once
        title, note = page_mod.scope_note()
        self.assertEqual(html.count('<p class="wb-scope-note">' + note + '</p>'), 1)
        self.assertEqual(html.count('<strong>' + title + '</strong>'), 1)
        # the hostile statement text cannot leave its script element
        self.assertNotIn('</script> and U90', html)
        self.assertIn('<\\/script> and U90', html)
        # without schematic evidence the board still takes a selection
        self.assertEqual(html.count('window.COMPONENT_SELECTION_DATA='), 1)
        self.assertIn('No schematic evidence is bound', html)
        for sentence in EMPTY_STATES:
            self.assertIn(sentence, html)
        self.assertIn('id="wb-chat-send" type="submit" disabled',html)
        self.assertIn('id="wb-chat-provider"',html)

    def test_page_uses_no_absolute_or_external_resource(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml', 'spec/sheet.md')
        html = (self.build()[1] / workbench.PAGE_NAME).read_text(encoding='utf-8')
        markup = re.sub(r'<script\b.*?</script\s*>', '', html, flags=re.S | re.I)
        targets = re.findall(r'\b(?:href|src)="([^"]*)"', markup)
        self.assertTrue(targets)
        for target in targets:
            self.assertFalse(re.match(r'[a-z][a-z0-9+.-]*:|/', target, re.I), target)

    def test_server_serves_both_pages_under_one_review_identity(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml', 'spec/sheet.md')
        result, prep = self.build()
        files = ReviewFiles(self.root, prep / 'review.html')
        key = (prep / 'workbench.html').relative_to(self.root).as_posix()
        self.assertIn(key, files.health['review_pages'])
        self.assertEqual(files.health['page_hashes'][key], build_mod.sha(prep / 'workbench.html'))
        findings_id = files.primary_review['review_id']
        self.assertIn(findings_id, files.reviews)
        # opened directly, the workbench registers the same findings identity
        direct = ReviewFiles(self.root, prep / 'workbench.html')
        self.assertEqual(direct.primary_review['review_id'], findings_id)
        self.assertLessEqual(set(direct.reviews), set(files.reviews))

    def test_review_page_differs_by_one_anchor_and_the_chat_panel(self):
        self.prepare()
        _, plain = self.build()
        before = (plain / 'review.html').read_text(encoding='utf-8')
        workbench.bind(self.root, 'spec/spec.yaml')
        _, bound = self.build()
        after = (bound / 'review.html').read_text(encoding='utf-8')
        anchor = '<a href="workbench.html" title="Electronic Product Development Process">EPDP</a>'
        self.assertEqual(after.count(anchor), 1)
        self.assertNotEqual(plain, bound)
        # an EPDP project's review page also carries the shared agent chat (owner, 2026-11-28)
        from kicad_fusion.review import page as review_page
        chat = review_page._with_chat('</body>')[:-len('</body>')]
        self.assertEqual(after.count(chat), 1)
        self.assertEqual(self.without_identity(after.replace(anchor, '').replace(chat, '')), self.without_identity(before))

    def without_identity(self, text):
        """The page text minus what a new input legitimately changes: the review
        fingerprint, the folders named after it, and the check that counts and
        lists the declared inputs."""
        text = re.sub(r'\b[0-9a-f]{64}\b', '<hash>', text)
        text = re.sub(r'(PREP-|trial-01-)[0-9a-f]{12}', r'\1<id>', text)
        text = re.sub(r'\d+ declared input\(s\) hash-bound', '<n> declared input(s) hash-bound', text)
        return re.sub(r',?"project_specification":\{"path":"[^"]*","sha256":"<hash>"\}', '', text)

    def test_changed_specification_cancels_the_build_until_bound_again(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml')
        self.build()
        (self.root / 'spec/spec.yaml').write_text(SPEC.replace('revision: 3', 'revision: 4'),
                                                  encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            self.build()
        workbench.bind(self.root, 'spec/spec.yaml')
        blob = blob_of((self.build()[1] / workbench.PAGE_NAME).read_text(encoding='utf-8'))
        self.assertEqual(blob['specification']['revision'], '4')

    def test_opt_in_without_a_specification_says_so(self):
        self.prepare()
        policy_path = self.root / 'in/policy.json'
        policy = json.loads(policy_path.read_bytes())
        policy['page']['workbench'] = True
        policy_path.write_text(json.dumps(policy))
        contract = json.loads((self.root / 'review-source.json').read_bytes())
        contract['policy'] = build_mod.record(self.root, policy_path)
        (self.root / 'review-source.json').write_text(json.dumps(contract))
        html = (self.build()[1] / workbench.PAGE_NAME).read_text(encoding='utf-8')
        blob = blob_of(html)
        self.assertIsNone(blob['specification'])
        self.assertIsNone(blob['questions'])
        self.assertEqual(blob['hashes']['specification'], '')
        self.assertIn('No project specification', html)
        self.assertEqual(html.count('const DATA = '), 1)

    def test_no_board_still_writes_a_page(self):
        self.prepare(findings=False, use_kicad_board=False)
        workbench.bind(self.root, 'spec/spec.yaml')
        html = (self.build()[1] / workbench.PAGE_NAME).read_text(encoding='utf-8')
        blob = blob_of(html)
        self.assertFalse(blob['has_board'])
        self.assertIn('No board is bound to this review.', html)
        self.assertNotIn('const DATA = ', html)
        self.assertNotIn('<main', html)
        # no board, so no board view scope note
        self.assertNotIn('id="wb-scope"', html)
        self.assertNotIn(page_mod.scope_note()[1], html)
        self.assertEqual(len(blob['specification']['rows']), 2)
        self.assertEqual([r['named'] for r in blob['specification']['rows']], [[], []])

    def test_a_declared_role_that_is_not_an_input_is_refused(self):
        self.prepare()
        workbench.bind(self.root, 'spec/spec.yaml')
        contract = json.loads((self.root / 'review-source.json').read_bytes())
        del contract['inputs'][workbench.SPECIFICATION_ROLE]
        (self.root / 'review-source.json').write_text(json.dumps(contract))
        with self.assertRaisesRegex(ValueError, 'not a declared input'):
            self.build()


class BindTests(Project):
    def setUp(self):
        super().setUp()
        self.make_source()
        (self.root / 'spec.yaml').write_text(SPEC, encoding='utf-8')
        (self.root / 'sheet.md').write_text(SHEET, encoding='utf-8')

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = workbench.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_bind_pins_both_files_and_re_pins_the_policy(self):
        code, out, _ = self.run_main('bind', '--root', str(self.root), '--specification', 'spec.yaml',
                                     '--decision-sheet', 'sheet.md')
        self.assertEqual(code, 0)
        contract = json.loads((self.root / 'review-source.json').read_bytes())
        policy = self.policy()
        self.assertEqual(contract['inputs'][workbench.SPECIFICATION_ROLE],
                         {'path': 'spec.yaml', 'sha256': build_mod.sha(self.root / 'spec.yaml')})
        self.assertEqual(contract['inputs'][workbench.DECISION_SHEET_ROLE]['sha256'],
                         build_mod.sha(self.root / 'sheet.md'))
        self.assertEqual(contract['policy']['sha256'], build_mod.sha(self.root / 'in/policy.json'))
        self.assertTrue(policy['page']['workbench'])
        self.assertEqual(policy['page']['specification_role'], workbench.SPECIFICATION_ROLE)
        self.assertEqual(policy['page']['decision_sheet_role'], workbench.DECISION_SHEET_ROLE)
        self.assertEqual(policy['page']['layout'], 'combined')      # nothing else moved
        self.assertEqual(json.loads(out)['requirements'], 2)
        build_mod.load_policy(self.root, build_mod.load_source(self.root, self.root / 'review-source.json'))

    def test_bind_again_after_an_edit_moves_the_pin(self):
        self.run_main('bind', '--root', str(self.root), '--specification', 'spec.yaml')
        first = json.loads((self.root / 'review-source.json').read_bytes())
        self.assertNotIn(workbench.DECISION_SHEET_ROLE, first['inputs'])
        (self.root / 'spec.yaml').write_text(SPEC + '# a comment\n', encoding='utf-8')
        self.assertEqual(self.run_main('bind', '--root', str(self.root), '--specification', 'spec.yaml')[0], 0)
        second = json.loads((self.root / 'review-source.json').read_bytes())
        self.assertNotEqual(first['inputs'][workbench.SPECIFICATION_ROLE]['sha256'],
                            second['inputs'][workbench.SPECIFICATION_ROLE]['sha256'])

    def test_refusals_exit_2_and_write_nothing(self):
        before = ((self.root / 'review-source.json').read_bytes(),
                  (self.root / 'in/policy.json').read_bytes())
        outside = Path(tempfile.gettempdir()) / 'outside-spec.yaml'
        (self.root / 'bad.yaml').write_text('kind: something_else\nschema_version: 1\n', encoding='utf-8')
        (self.root / 'bad.md').write_text('## A. x\n\n| # | Question |\n|---|---|\n| 1 | q |\n',
                                          encoding='utf-8')
        for argv in (('--specification', 'missing.yaml'),
                     ('--specification', str(outside)),
                     ('--specification', '../spec.yaml'),
                     ('--specification', 'bad.yaml'),
                     ('--specification', 'spec.yaml', '--decision-sheet', 'bad.md')):
            code, out, err = self.run_main('bind', '--root', str(self.root), *argv)
            self.assertEqual(code, 2, argv)
            self.assertIn('error', json.loads(err))
            self.assertEqual(((self.root / 'review-source.json').read_bytes(),
                              (self.root / 'in/policy.json').read_bytes()), before, argv)

    def test_a_policy_that_moved_since_its_pin_is_refused(self):
        policy_path = self.root / 'in/policy.json'
        policy_path.write_bytes(policy_path.read_bytes() + b'\n')
        code, _, err = self.run_main('bind', '--root', str(self.root), '--specification', 'spec.yaml')
        self.assertEqual(code, 2)
        self.assertIn('hash mismatch', err)


class FragmentTests(unittest.TestCase):
    def test_board_fragment_is_one_main_through_the_ignore_dialog(self):
        fragment = page_mod.board_fragment()
        self.assertTrue(fragment.startswith('<main id="board-view">'))
        self.assertTrue(fragment.endswith('</form></dialog>'))
        self.assertEqual(fragment.count('<main'), 1)
        self.assertEqual(fragment.count('</main>'), 1)
        for needed in ('id="board"', 'id="finding-panel"', 'id="component-inspector"',
                       'id="ignore-dialog"', 'class="stage"'):
            self.assertEqual(fragment.count(needed), 1, needed)

    def test_scope_note_is_the_review_templates_own_wording(self):
        title, note = page_mod.scope_note()
        template = page_mod._load('release_review.html')
        self.assertIn('<summary>' + title + '</summary>', template)
        collapsed = ' '.join(template.split())
        self.assertEqual(collapsed.count('<p class="note">' + note + '</p>'), 1)
        self.assertGreater(len(note), 100)
        for text in (title, note):
            self.assertNotRegex(text, r'[<>&]')
        popover = workbench.scope_html()
        self.assertEqual(popover.count(note), 1)
        self.assertTrue(popover.startswith('<details class="wb-menu wb-scope" id="wb-scope">'))
        self.assertTrue(popover.endswith('</details>'))

    def test_kicad_menu_link_is_shown_only_for_a_bound_kicad_package(self):
        template = page_mod._load('workbench.html')
        self.assertRegex(template, r'<a href="review\.html#board-view" id="wb-menu-kicad"[^>]* hidden>')
        self.assertIn("by('wb-menu-kicad').hidden=!data.has_kicad", page_mod._load('workbench.js'))
        data = {'checklist_context': {'inputs': {}}, 'source': {}}
        self.assertFalse(workbench.model({}, {}, data)['has_kicad'])
        self.assertTrue(workbench.model({}, {}, dict(data, kicad_review={'archive': {}}))['has_kicad'])

    def test_profiles_button_is_hidden_until_the_script_has_profiles_to_count(self):
        template = page_mod._load('workbench.html')
        self.assertEqual(template.count('id="wb-profiles-all" hidden'), 1)
        script = page_mod._load('workbench.js')
        # the label is the total of the build's list, never a count of drawn chips
        self.assertIn("all.textContent='Profiles '+spec.profiles.length", script)

    def test_blob_lines_are_empty_without_a_board(self):
        self.assertEqual(page_mod.board_blob_lines({}), '')
        lines = page_mod.board_blob_lines({'board': {'t': '</x>'}, 'findings_review': None})
        self.assertEqual(lines, 'const DATA = {"t":"<\\/x>"};\nconst FINDING_REVIEW = null;')

    def test_shell_ids_and_classes_do_not_collide_with_the_hosted_modules(self):
        template = page_mod._load('workbench.html')
        allowed = {'review-navigation', 'theme-toggle'}
        for ident in re.findall(r'\bid="([^"]+)"', template):
            self.assertTrue(ident.startswith('wb-') or ident in allowed, ident)
        for names in re.findall(r'\bclass="([^"]+)"', template):
            for name in names.split():
                self.assertTrue(name.startswith('wb-'), name)
        self.assertNotIn('<main', template)


if __name__ == '__main__':
    unittest.main(verbosity=2)

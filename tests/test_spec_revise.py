"""Declared specification edits apply exactly where named and nowhere else."""
import unittest

from kicad_fusion.ir.spec import parse_document

from kicad_fusion.review.spec_revise import revise

SPEC = '''# header kept
schema_version: 1
kind: project_specification
revision: 3
interfaces:
  - id: IF-X
    pins:
      - {pin: 1, signal: OLD_A}
      - {pin: 2, signal: OLD_B}
references:
  - {id: REF-1, path: a}
requirements:
  - id: REQ-A-001
    statement: "Value 2.8 kOhm."
    status: proposed
  - id: REQ-B-001
    statement: "Untouched."
    status: proposed
'''


class SpecReviseTest(unittest.TestCase):
    def test_edits_apply_and_untouched_parts_stay(self):
        edits = [dict(op='replace', scope='interfaces', find='OLD_A', replace='NEW_A'),
                 dict(op='supersede', rows=['REQ-A-001'], reason='example', superseded_by='REQ-A-002'),
                 dict(op='add_after', scope='REQ-A-001', text='  - id: REQ-A-002\n    statement: "Value 5.6 kOhm."\n    status: proposed\n'),
                 dict(op='append', scope='references', text='  - {id: REF-2, path: b}\n')]
        out, report = revise(SPEC, edits, 'example')
        doc = parse_document(out, flow=True)
        self.assertEqual(doc['revision'], 4)
        self.assertEqual(doc['interfaces'][0]['pins'][0]['signal'], 'NEW_A')
        self.assertEqual([r['id'] for r in doc['references']], ['REF-1', 'REF-2'])
        ids = [r['id'] for r in doc['requirements']]
        self.assertEqual(ids, ['REQ-A-001', 'REQ-A-002', 'REQ-B-001'])
        self.assertEqual(doc['requirements'][0]['status'], 'superseded')
        self.assertIn('# header kept', out)

    def test_a_find_that_does_not_match_exactly_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'occurs 0 times'):
            revise(SPEC, [dict(op='replace', scope='interfaces', find='MISSING', replace='x')], 'n')
        with self.assertRaisesRegex(ValueError, 'ids already used'):
            revise(SPEC, [dict(op='add_after', scope='REQ-A-001', text='  - id: REQ-B-001\n    status: proposed\n')], 'n')


if __name__ == '__main__':
    unittest.main()

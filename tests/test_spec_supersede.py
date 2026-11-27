"""Superseding rows keeps every comment and every other row byte-for-byte."""
import unittest

from kicad_fusion.ir.spec import parse_document

from kicad_fusion.review.spec_supersede import supersede

SPEC = '''# a header comment that must survive
schema_version: 1
kind: project_specification
revision: 2
requirements:
  - id: REQ-A-001
    statement: "The board shall do A."
    status: proposed
  - id: REQ-B-001
    statement: "The board shall do B."
    # a row comment
    status: tbd
  - id: REQ-C-001
    statement: "Old."
    status: superseded
    superseded_by: REQ-A-001
'''


class SpecSupersedeTest(unittest.TestCase):
    def test_named_row_is_superseded_and_nothing_else_moves(self):
        out, report = supersede(SPEC, ['REQ-B-001'], 'example reason', note='example')
        self.assertEqual(report, {'revision': 3, 'superseded': ['REQ-B-001']})
        doc = parse_document(out, flow=True)
        b = [r for r in doc['requirements'] if r['id'] == 'REQ-B-001'][0]
        self.assertEqual((b['status'], b['previous_status'], b['superseded_reason'], b['superseded_by']),
                         ('superseded', 'tbd', 'example reason', None))
        self.assertIn('# a header comment that must survive', out)
        self.assertIn('    # a row comment', out)
        self.assertIn('  - id: REQ-A-001\n    statement: "The board shall do A."\n    status: proposed\n', out)

    def test_unknown_or_already_superseded_rows_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'not rows'):
            supersede(SPEC, ['REQ-X-001'], 'r')
        with self.assertRaisesRegex(ValueError, 'already superseded'):
            supersede(SPEC, ['REQ-C-001'], 'r')


if __name__ == '__main__':
    unittest.main()

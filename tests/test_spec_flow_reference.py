"""The opt-in flow reading against a strict reference load of the same data.

A synthetic specification written with every construct a revised project
specification uses -- comment header, block mappings of flow mappings, a list
of one-line flow mappings, block list items whose values are flow mappings and
flow lists, a flow mapping continued over lines, quoted strings that contain
colons, commas, brackets, apostrophes and hashes, a reference that is one word
in one row and a list in the next, the keys of a superseded row -- is read by
``ir.spec.parse_document(flow=True)`` and compared, value for value and key
order included, with the same data written as JSON and loaded by the standard
library's strict JSON parser.  Where PyYAML happens to be installed the same
text is also compared with ``yaml.safe_load``; PyYAML is not a dependency of
the package and the test is skipped without it.
"""
import importlib.util
import json
import unittest

from kicad_fusion.ir import spec as spec_module
from kicad_fusion.review import project_spec

YAML_TEXT = '''# synthetic-spec-r2.yaml
# DRAFT. Nothing here is approved: a comment with a colon: and {braces}, [brackets].
#   source.decided: owner = stated or chosen by the owner.
schema_version: 1
kind: project_specification
project: demo
title: "Demo board (moving board) - proposed specification, revision 2: revision 1 with decisions folded in"
revision: 2
draft: true
drafted: {by: authoring agent, date: "2026-01-02", edited_after_lint: "2026-01-02"}
supersedes_draft: {path: "spec/drafts/spec-r1.yaml", note: "revision 1 was never accepted"}

profiles:
  product_name: {value: Demo, origin: stated-by-owner, ref: DD-007}
  discipline: [electronics]
  firmware: {state: not_applicable, ruling: {reason: "Owner: 'no firmware'; 'only a fixture'.", authorized_by: owner, date: "2026-01-02"}, note: "quoted from the owner (DD-007)"}
  mechanics: TBD
  market: CE

# References. A comment between blocks.
references:
  - {id: REF-OWNER, what: "Owner statements in conversation", date: "2026-01-02"}
  - {id: REF-DD, what: "Decisions DD-001 to DD-007", path: "spec/decisions/decisions-r1.md", sha256: "to be computed when saved"}
  - {id: REF-ADD, what: "Statements made later (3 statements)", path: "spec/drafts/statements-r1.md"}
  - {id: REF-PART, what: "Vendor datasheet ABC123A (Oct 2022)", url: "https://example.invalid/ds/part.pdf", confidence: low}

sections:
  - {n: 1,  name: purpose, state: open, note: "quoted; non-goals not stated", open_items: [EMB-07, EMB-12]}
  - {n: 17, name: firmware_contract, state: not_applicable,
     ruling: {reason: "Owner: 'no firmware'.", authorized_by: owner, date: "2026-01-02"},
     note: "The agent did not rule this; it quotes the owner (DD-007)."}

system_context:
  chain: "sensor (x2) -> THIS BOARD -> 50 mm cable -> fixed board"
  decisions:
    source: REF-DD
    items:
      - id: DD-001
        what: "Signal chain: 10 V excitation; gain 100 with 60.4 Ohm; card input +/-1 V"
        decided: owner-on-recommendation
        rows: [REQ-PWR-012, REQ-PWR-004]
        supersedes: [REQ-PWR-002]
        reopens_when: ["the measured value is far from the estimate (one resistor changes, nothing else)", "the supply turns out symmetric"]

requirements:

  # ---- 1 Purpose ----
  - id: REQ-SYS-001
    kind: requirement
    statement: "The board shall connect two sensors to the chain that ends at the card."
    rationale: "Owner: force-controlled placement; two sensors connect to this board."
    source: {origin: stated-by-owner, by: owner, date: "2026-01-02", ref: REF-OWNER}
    parents: []
    priority: MUST
    verification:
      - {method: T, stage: bench test, bound: {review_item: RI-SYS-001-t}, criterion: "with both sensors connected, a 50 g weight changes the reading by more than the reading at rest, and the other input by less"}
    status: proposed
  - id: REQ-SYS-002
    kind: constraint
    statement: "The board shall operate without firmware."
    rationale: "Owner: 'no firmware'; 'only a fixture'."
    source: {origin: stated-by-owner, by: owner, date: "2026-01-02", ref: [REF-OWNER, DD-007], decided: owner}
    parents: []
    priority: MUST
    verification:
      - {method: R, stage: RS2b, bound: {review_item: RI-SYS-002-r}, criterion: "the parts list contains no programmable device"}
    status: proposed
  - id: REQ-PWR-002
    kind: requirement
    statement: "The excitation shall be taken from the stated output of the card."
    rationale: "Gap row written by the agent. Owner: has 'not decided yet'. One answer is offered as REQ-PWR-012."
    source: {origin: proposed-by-agent, by: agent, date: "2026-01-02", ref: [REF-OWNER, REF-PART]}
    parents: [REQ-SYS-001]
    priority: MUST
    verification:
      - {method: R, stage: RS1, bound: {not_verified: "source not decided"}, criterion: "system wiring names the card pins that feed J2.7 and J2.8"}
    status: superseded
    superseded_by: REQ-PWR-012
    superseded_reason: "DD-001: the excitation is taken from the bridge supply; the open choice is closed"
    r1_status: tbd
  - id: REQ-PWR-012
    kind: requirement
    statement: "The board shall pass an excitation of 10 V from J2 pins 7 and 8 to the sensor connectors."
    value: {nominal: 10, unit: "V"}
    conditions: {source: "the bridge supply (REQ-PWR-012)", tolerance: "not stated (EMB-09)", polarity: "not stated"}
    rationale: "DD-001 (the agent recommended it, the owner accepted): 10 V. Statement of the owner (addendum 2): 'I only need 0.4 N to 40 N.'"
    source: {origin: stated-by-owner, by: owner, date: "2026-01-02", ref: [DD-001, REF-ADD], decided: owner-on-recommendation, wording: agent}
    parents: [REQ-PWR-002]
    priority: MUST
    verification:
      - {method: T, stage: bench test, bound: {not_verified: "tolerance not stated (EMB-09)"}, criterion: "voltage between J4 pins 2 and 3 equals 10 V within the stated tolerance"}
    status: proposed
  - id: REQ-MEC-002
    kind: constraint
    statement: "The board shall be 1.0 mm thick."
    value: {nominal: 1.0, min: 0.9, max: 1.1, unit: "mm"}
    flag: AGENT-VALUE
    scope: system
    source: {origin: derived, by: "agent, from the owner's statement and the design", date: "2026-01-02", ref: DD-005}
    parents: []
    priority: MUST
    verification: []
    status: tbd

open_items:
  - {id: EMB-06, status: tbd, inside: [REQ-SYS-001, acceptance_criteria], what: "bench sheet (REF-BENCH)", closes: "sheet written and accepted by the owner"}
assumptions: []
'''

JSON_TEXT = r'''{
 "schema_version": 1,
 "kind": "project_specification",
 "project": "demo",
 "title": "Demo board (moving board) - proposed specification, revision 2: revision 1 with decisions folded in",
 "revision": 2,
 "draft": true,
 "drafted": {"by": "authoring agent", "date": "2026-01-02", "edited_after_lint": "2026-01-02"},
 "supersedes_draft": {"path": "spec/drafts/spec-r1.yaml", "note": "revision 1 was never accepted"},
 "profiles": {
  "product_name": {"value": "Demo", "origin": "stated-by-owner", "ref": "DD-007"},
  "discipline": ["electronics"],
  "firmware": {"state": "not_applicable", "ruling": {"reason": "Owner: 'no firmware'; 'only a fixture'.", "authorized_by": "owner", "date": "2026-01-02"}, "note": "quoted from the owner (DD-007)"},
  "mechanics": "TBD",
  "market": "CE"
 },
 "references": [
  {"id": "REF-OWNER", "what": "Owner statements in conversation", "date": "2026-01-02"},
  {"id": "REF-DD", "what": "Decisions DD-001 to DD-007", "path": "spec/decisions/decisions-r1.md", "sha256": "to be computed when saved"},
  {"id": "REF-ADD", "what": "Statements made later (3 statements)", "path": "spec/drafts/statements-r1.md"},
  {"id": "REF-PART", "what": "Vendor datasheet ABC123A (Oct 2022)", "url": "https://example.invalid/ds/part.pdf", "confidence": "low"}
 ],
 "sections": [
  {"n": 1, "name": "purpose", "state": "open", "note": "quoted; non-goals not stated", "open_items": ["EMB-07", "EMB-12"]},
  {"n": 17, "name": "firmware_contract", "state": "not_applicable",
   "ruling": {"reason": "Owner: 'no firmware'.", "authorized_by": "owner", "date": "2026-01-02"},
   "note": "The agent did not rule this; it quotes the owner (DD-007)."}
 ],
 "system_context": {
  "chain": "sensor (x2) -> THIS BOARD -> 50 mm cable -> fixed board",
  "decisions": {
   "source": "REF-DD",
   "items": [
    {"id": "DD-001",
     "what": "Signal chain: 10 V excitation; gain 100 with 60.4 Ohm; card input +/-1 V",
     "decided": "owner-on-recommendation",
     "rows": ["REQ-PWR-012", "REQ-PWR-004"],
     "supersedes": ["REQ-PWR-002"],
     "reopens_when": ["the measured value is far from the estimate (one resistor changes, nothing else)", "the supply turns out symmetric"]}
   ]
  }
 },
 "requirements": [
  {"id": "REQ-SYS-001", "kind": "requirement",
   "statement": "The board shall connect two sensors to the chain that ends at the card.",
   "rationale": "Owner: force-controlled placement; two sensors connect to this board.",
   "source": {"origin": "stated-by-owner", "by": "owner", "date": "2026-01-02", "ref": "REF-OWNER"},
   "parents": [], "priority": "MUST",
   "verification": [{"method": "T", "stage": "bench test", "bound": {"review_item": "RI-SYS-001-t"}, "criterion": "with both sensors connected, a 50 g weight changes the reading by more than the reading at rest, and the other input by less"}],
   "status": "proposed"},
  {"id": "REQ-SYS-002", "kind": "constraint",
   "statement": "The board shall operate without firmware.",
   "rationale": "Owner: 'no firmware'; 'only a fixture'.",
   "source": {"origin": "stated-by-owner", "by": "owner", "date": "2026-01-02", "ref": ["REF-OWNER", "DD-007"], "decided": "owner"},
   "parents": [], "priority": "MUST",
   "verification": [{"method": "R", "stage": "RS2b", "bound": {"review_item": "RI-SYS-002-r"}, "criterion": "the parts list contains no programmable device"}],
   "status": "proposed"},
  {"id": "REQ-PWR-002", "kind": "requirement",
   "statement": "The excitation shall be taken from the stated output of the card.",
   "rationale": "Gap row written by the agent. Owner: has 'not decided yet'. One answer is offered as REQ-PWR-012.",
   "source": {"origin": "proposed-by-agent", "by": "agent", "date": "2026-01-02", "ref": ["REF-OWNER", "REF-PART"]},
   "parents": ["REQ-SYS-001"], "priority": "MUST",
   "verification": [{"method": "R", "stage": "RS1", "bound": {"not_verified": "source not decided"}, "criterion": "system wiring names the card pins that feed J2.7 and J2.8"}],
   "status": "superseded", "superseded_by": "REQ-PWR-012",
   "superseded_reason": "DD-001: the excitation is taken from the bridge supply; the open choice is closed",
   "r1_status": "tbd"},
  {"id": "REQ-PWR-012", "kind": "requirement",
   "statement": "The board shall pass an excitation of 10 V from J2 pins 7 and 8 to the sensor connectors.",
   "value": {"nominal": 10, "unit": "V"},
   "conditions": {"source": "the bridge supply (REQ-PWR-012)", "tolerance": "not stated (EMB-09)", "polarity": "not stated"},
   "rationale": "DD-001 (the agent recommended it, the owner accepted): 10 V. Statement of the owner (addendum 2): 'I only need 0.4 N to 40 N.'",
   "source": {"origin": "stated-by-owner", "by": "owner", "date": "2026-01-02", "ref": ["DD-001", "REF-ADD"], "decided": "owner-on-recommendation", "wording": "agent"},
   "parents": ["REQ-PWR-002"], "priority": "MUST",
   "verification": [{"method": "T", "stage": "bench test", "bound": {"not_verified": "tolerance not stated (EMB-09)"}, "criterion": "voltage between J4 pins 2 and 3 equals 10 V within the stated tolerance"}],
   "status": "proposed"},
  {"id": "REQ-MEC-002", "kind": "constraint",
   "statement": "The board shall be 1.0 mm thick.",
   "value": {"nominal": 1.0, "min": 0.9, "max": 1.1, "unit": "mm"},
   "flag": "AGENT-VALUE", "scope": "system",
   "source": {"origin": "derived", "by": "agent, from the owner's statement and the design", "date": "2026-01-02", "ref": "DD-005"},
   "parents": [], "priority": "MUST", "verification": [], "status": "tbd"}
 ],
 "open_items": [
  {"id": "EMB-06", "status": "tbd", "inside": ["REQ-SYS-001", "acceptance_criteria"], "what": "bench sheet (REF-BENCH)", "closes": "sheet written and accepted by the owner"}
 ],
 "assumptions": []
}'''


def same(test, mine, reference, path='document'):
    """Equal value, equal type and equal key order, all the way down."""
    test.assertIs(type(mine), type(reference), path)
    if isinstance(reference, dict):
        test.assertEqual(list(mine), list(reference), path + ': keys and their order')
        for key in reference:
            same(test, mine[key], reference[key], path + '/' + str(key))
    elif isinstance(reference, list):
        test.assertEqual(len(mine), len(reference), path + ': length')
        for index, item in enumerate(reference):
            same(test, mine[index], item, path + '/' + str(index))
    else:
        test.assertEqual(mine, reference, path)


class StrictReferenceTest(unittest.TestCase):

    def setUp(self):
        self.notes = []
        self.mine = spec_module.parse_document(YAML_TEXT, source='synthetic.yaml', flow=True,
                                               notes=self.notes)

    def test_the_reader_agrees_with_the_strict_json_load_of_the_same_data(self):
        reference = json.loads(JSON_TEXT)
        self.assertEqual(len(self.mine['requirements']), len(reference['requirements']))
        same(self, self.mine, reference)

    def test_a_file_that_is_valid_yaml_gets_no_reader_note(self):
        self.assertEqual(self.notes, [])
        self.assertEqual(project_spec.read(YAML_TEXT, source='synthetic.yaml')['notes'], [])

    @unittest.skipUnless(importlib.util.find_spec('yaml'), 'PyYAML is not installed (not a dependency)')
    def test_the_reader_agrees_with_pyyaml_when_it_is_installed(self):
        import yaml
        same(self, self.mine, yaml.safe_load(YAML_TEXT))

    def test_the_display_rows_carry_the_same_field_values(self):
        model = project_spec.read(YAML_TEXT, source='synthetic.yaml')
        reference = json.loads(JSON_TEXT)['requirements']
        self.assertEqual(len(model['rows']), len(reference))
        for row, item in zip(model['rows'], reference):
            self.assertEqual(row['id'], item['id'])
            self.assertEqual(row['statement'], item['statement'])
            self.assertEqual(row['status'], item['status'])
            self.assertEqual(row['origin'], item['source']['origin'])
            refs = item['source']['ref']
            self.assertEqual(row['refs'], refs if isinstance(refs, list) else [refs])
            self.assertEqual(row['decided'], item['source'].get('decided', ''))
            self.assertEqual(row['wording'], item['source'].get('wording', ''))
            self.assertEqual([c['criterion'] for c in row['criteria']],
                             [v['criterion'] for v in item['verification']])


if __name__ == '__main__':
    unittest.main()

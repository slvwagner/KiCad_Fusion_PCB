"""Schematic revisions preserve exact terminal intent and refuse stale drawing cuts."""
from collections import Counter
import hashlib
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from kicad_fusion.ir.sexpr import parse, dumps, children, child, value
from kicad_fusion.review.schematic_revision import edit_objects, expected_terminals, pin_map, draw, terminal_multiset, replace_power_labels, audit_power_symbols


class SchematicRevisionTests(unittest.TestCase):
    def test_same_net_with_bar_and_arrow_fails_presentation_audit(self):
        tree=parse('''(kicad_sch (lib_symbols
          (symbol "bar" (symbol "bar_0_1" (polyline (pts (xy -1 0) (xy 1 0)))))
          (symbol "arrow" (symbol "arrow_0_1" (polyline (pts (xy -1 0) (xy 0 1) (xy 1 0))))))
          (symbol (lib_id "bar") (at 0 0 0) (property "Reference" "P1") (property "Value" "+5V"))
          (symbol (lib_id "arrow") (at 10 0 0) (property "Reference" "P2") (property "Value" "+5V")))''')
        recipe={'power_symbols':{'+5V':{'symbol':'power:+5V'}}}
        with self.assertRaisesRegex(ValueError,'Inconsistent'):audit_power_symbols(tree,recipe)
        # Matching net names are insufficient; matching geometry passes even
        # when two local library IDs differ for preserved pin identities.
        child(children(tree,'symbol')[1],'lib_id')[1]='bar'
        self.assertEqual(audit_power_symbols(tree,recipe)['+5V']['graphical_variants'],1)
        child(children(tree,'symbol')[1],'at')[1]='0'
        with self.assertRaisesRegex(ValueError,'duplicate'):audit_power_symbols(tree,recipe)

    def test_existing_supply_glyph_is_promoted_without_a_duplicate(self):
        tree=parse('''(kicad_sch (lib_symbols (symbol "Old:GND"
          (symbol "GND_1_1" (pin passive line (at 0 0 270)
          (length 0) (name "GND") (number "GND")))))
          (symbol (lib_id "Old:GND") (at 10 10 0) (unit 1)
          (property "Reference" "SUPPLY1") (property "Value" "GND")
          (instances (project "fixture" (path "/sheet"))))
          (wire (pts (xy 10 10) (xy 10 12)))
          (label "GND" (at 10 12 0) (uuid "label")))''')
        definition=SimpleNamespace(power=True, library='power',
            pins=[SimpleNamespace(at=(0,0,270),number='1')])
        template=parse('''(symbol "power:GND" (power)
          (symbol "GND_1_1" (pin power_in line (at 0 0 270)
          (length 0) (name "GND") (number "1"))))''')
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp); source=folder/'power.kicad_sym';source.write_text('fixture')
            (folder/'RevisionParts.kicad_sym').write_text('(kicad_symbol_lib)')
            index=SimpleNamespace(get=lambda name:definition,library_names=lambda:{'power':source})
            with patch('kicad_fusion.review.schematic_revision.kicad_sch.sheet_symbol',return_value=template):
                replace_power_labels(tree,dict(id='test',power_symbols={'GND':{'symbol':'power:GND'}}),folder,index)
        self.assertEqual(len(children(tree,'symbol')),1)
        self.assertEqual(children(tree,'label'),[])
        placed=children(tree,'symbol')[0]
        self.assertTrue(str(value(placed,'lib_id')).startswith('RevisionParts:Supply_'))
        upgraded=next(s for s in children(child(tree,'lib_symbols'),'symbol') if s[1]==value(placed,'lib_id'))
        self.assertIsNotNone(child(upgraded,'power'))
        self.assertEqual(value(children(children(upgraded,'symbol')[0],'pin')[0],'number'),'GND')

    def test_power_scope_rename_preserves_every_terminal(self):
        before = Counter({('/Sheet/GND', 'U1', '1'): 1,
                          ('SIGNAL', 'J1', '1'): 1})
        recipe = dict(terminal_moves=[], parts=[], net_prefix='/Sheet/',
                      net_renames={'/Sheet/GND': 'GND'})
        self.assertEqual(expected_terminals(before, recipe),
                         Counter({('GND', 'U1', '1'): 1,
                                  ('SIGNAL', 'J1', '1'): 1}))
        self.assertIn(('/Sheet/GND', 'U1', '1'), before)

    def test_same_terminal_count_cannot_hide_wrong_net_move(self):
        before = Counter({('EXC', 'U1', '1'): 1, ('EXC', 'J1', '1'): 1})
        recipe = dict(terminal_moves=[dict(reference='U1', pin='1', **{'from': 'EXC', 'to': 'POWER'})], parts=[], net_prefix='')
        expected = expected_terminals(before, recipe)
        self.assertEqual(expected, Counter({('POWER', 'U1', '1'): 1, ('EXC', 'J1', '1'): 1}))
        self.assertEqual(before[('EXC', 'U1', '1')], 1)
        recipe['terminal_moves'][0]['from'] = 'WRONG'
        with self.assertRaisesRegex(ValueError, 'baseline'): expected_terminals(before, recipe)

    def test_object_cut_checks_uuid_and_full_preimage(self):
        tree = parse('(kicad_sch (wire (pts (xy 0 0) (xy 10 0)) (uuid "w")) (label "EXC" (at 0 0 0) (uuid "l")))')
        wire = children(tree, 'wire')[0]
        operation = dict(uuid='w', sha256=hashlib.sha256(dumps(wire).encode()).hexdigest(), action='remove')
        child(wire, 'pts')[2][1] = '11'
        with self.assertRaisesRegex(ValueError, 'preimage'): edit_objects(tree, {'objects': [operation]})
        child(wire, 'pts')[2][1] = '10'
        edit_objects(tree, {'objects': [operation]})
        self.assertEqual(children(tree, 'wire'), [])
        self.assertEqual(children(tree, 'label')[0][1], 'EXC')

    def test_note_text_is_rewritten_only_on_a_pinned_note(self):
        tree = parse('(kicad_sch (text "Old note" (at 0 0 0) (uuid "t")) (label "EXC" (at 0 0 0) (uuid "l")))')
        note, label = children(tree, 'text')[0], children(tree, 'label')[0]
        pin = lambda n: hashlib.sha256(dumps(n).encode()).hexdigest()
        before = pin(note)
        edit_objects(tree, {'objects': [dict(uuid='t', sha256=before, action='text', value='Updated note')]})
        self.assertEqual(children(tree, 'text')[0][1], 'Updated note')
        with self.assertRaisesRegex(ValueError, 'notes'):
            edit_objects(tree, {'objects': [dict(uuid='l', sha256=pin(label), action='text', value='x')]})
        # a stale pin (made against the old text) must not apply a second time
        with self.assertRaisesRegex(ValueError, 'preimage'):
            edit_objects(tree, {'objects': [dict(uuid='t', sha256=before, action='text', value='again')]})

    def test_rotated_pin_landings_and_label_stubs(self):
        tree = parse('''(kicad_sch (lib_symbols (symbol "Parts:R" (symbol "R_1_1"
        (pin passive line (at 0 3.81 270) (length 2.54) (name "A") (number "1"))
        (pin passive line (at 0 -3.81 90) (length 2.54) (name "B") (number "2")))))
        (symbol (lib_id "Parts:R") (at 30 40 90) (unit 1) (property "Reference" "R1")))''')
        pins = pin_map(tree)
        self.assertEqual(pins['R1.1']['at'], (26.19, 40.0))
        self.assertEqual(pins['R1.1']['out'], (-1, 0))
        draw(tree, dict(id='fixture', parts=[], pin_connections={'R1.1': 'A', 'R1.2': 'B'}))
        labels = {str(n[1]): list(map(float, child(n, 'at')[1:3])) for n in children(tree, 'label')}
        self.assertEqual(labels, {'A': [21.11, 40.0], 'B': [38.89, 40.0]})
        self.assertEqual(children(tree, 'global_label'), [])

    def test_open_terminal_names_normalize_without_losing_pin_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'n.xml'
            path.write_text('''<export><components><comp ref="U1"><value>Part</value></comp></components><nets>
            <net code="1" name="unconnected-(U1-NC-Pad8)"><node ref="U1" pin="8"/></net>
            <net code="2" name="SUPPLY"><node ref="U1" pin="7"/></net></nets></export>''')
            self.assertEqual(terminal_multiset(path), Counter({(None, 'U1', '8'): 1, ('SUPPLY', 'U1', '7'): 1}))


if __name__ == '__main__': unittest.main()

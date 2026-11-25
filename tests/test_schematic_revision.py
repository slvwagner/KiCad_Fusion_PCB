"""Schematic revisions preserve exact terminal intent and refuse stale drawing cuts."""
from collections import Counter
import hashlib
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from kicad_fusion.ir.sexpr import parse, dumps, children, child, value
from kicad_fusion.review.schematic_revision import remove_parts, add_symbol_pin, merge_revision_library, edit_objects, expected_terminals, pin_map, draw, terminal_multiset, replace_power_labels, audit_power_symbols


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

    def test_stacked_revision_extends_the_library_and_refuses_a_changed_symbol(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'RevisionParts.kicad_sym'
            first = parse('(symbol "Lib_A" (pin passive line (at 0 0 0) (length 1) (name "1") (number "1")))')
            self.assertEqual(merge_revision_library(path, {'Lib_A': first}), ['Lib_A'])
            second = parse('(symbol "Lib_B" (pin passive line (at 0 0 0) (length 1) (name "1") (number "1")))')
            self.assertEqual(merge_revision_library(path, {'Lib_A': parse(dumps(first)), 'Lib_B': second}), ['Lib_A', 'Lib_B'])
            changed = parse('(symbol "Lib_A" (pin passive line (at 0 0 0) (length 2) (name "1") (number "1")))')
            with self.assertRaisesRegex(ValueError, 'different symbol'):
                merge_revision_library(path, {'Lib_A': changed})
            self.assertEqual([str(n[1]) for n in children(parse(path.read_text()), 'symbol')], ['Lib_A', 'Lib_B'])

    def test_symbol_pin_is_added_once_against_a_pinned_symbol(self):
        tree = parse('''(kicad_sch (lib_symbols (symbol "Lib:Amp" (symbol "Amp_1_1"
          (pin passive line (at 0 -5.08 90) (length 2.54) (name "VS-") (number "7")))))
          (symbol (lib_id "Lib:Amp") (at 10 10 0) (unit 1) (property "Reference" "U9")))''')
        lib = children(child(tree, 'lib_symbols'), 'symbol')[0]
        op = dict(action='symbol_pin', lib_id='Lib:Amp', body='Amp_1_1',
                  sha256=hashlib.sha256(dumps(lib).encode()).hexdigest(),
                  pin=dict(number='17', name='EP', at=[2.54, -5.08, 90], length=2.54))
        edit_objects(tree, {'objects': [op]})
        self.assertEqual(pin_map(tree)['U9.17']['at'], (12.54, 15.08))
        with self.assertRaisesRegex(ValueError, 'preimage'):
            edit_objects(tree, {'objects': [op]})
        op['sha256'] = hashlib.sha256(dumps(children(child(tree, 'lib_symbols'), 'symbol')[0]).encode()).hexdigest()
        with self.assertRaisesRegex(ValueError, 'already exists'):
            add_symbol_pin(tree, op)

    def test_new_terminal_is_declared_and_may_not_exist_before(self):
        before = Counter({('VS-', 'U9', '7'): 1})
        recipe = dict(terminal_moves=[dict(reference='U9', pin='17', to='VS-', new=True)], parts=[], net_prefix='')
        self.assertEqual(expected_terminals(before, recipe), Counter({('VS-', 'U9', '7'): 1, ('VS-', 'U9', '17'): 1}))
        recipe['terminal_moves'][0]['pin'] = '7'
        with self.assertRaisesRegex(ValueError, 'exists in baseline'):
            expected_terminals(before, recipe)

    def test_removed_part_takes_its_stubs_and_leaves_shared_wiring(self):
        tree = parse('''(kicad_sch (lib_symbols (symbol "Lib:R" (symbol "R_1_1"
          (pin passive line (at -2.54 0 0) (length 1) (name "1") (number "1"))
          (pin passive line (at 2.54 0 180) (length 1) (name "2") (number "2")))))
          (symbol (lib_id "Lib:R") (at 10 0 0) (unit 1) (property "Reference" "R9") (uuid "r9"))
          (symbol (lib_id "Lib:R") (at 30 0 0) (unit 1) (property "Reference" "R5") (uuid "r5"))
          (wire (pts (xy 12.54 0) (xy 20 0)) (uuid "a"))
          (wire (pts (xy 20 0) (xy 27.46 0)) (uuid "b"))
          (wire (pts (xy 20 0) (xy 20 10)) (uuid "c"))
          (label "KEEP" (at 20 10 0) (uuid "lk"))
          (wire (pts (xy 7.46 0) (xy 2 0)) (uuid "d"))
          (label "GONE" (at 2 0 0) (uuid "lg"))
          (junction (at 20 0) (uuid "j")))''')
        r9 = [s for s in children(tree, 'symbol') if value(s, 'uuid') == 'r9'][0]
        recipe = dict(terminal_moves=[], parts=[], net_prefix='', removed_parts=['R9'], removed_symbols=[dict(uuid='r9', sha256=hashlib.sha256(dumps(r9).encode()).hexdigest())])
        pruned = remove_parts(tree, recipe)
        self.assertEqual(sorted(value(w, 'uuid') for w in children(tree, 'wire')), ['b', 'c'])
        self.assertEqual([str(l[1]) for l in children(tree, 'label')], ['KEEP'])
        self.assertEqual(children(tree, 'junction'), [])
        self.assertEqual(pruned, {'wire': 2, 'label': 1, 'junction': 1})
        self.assertEqual(expected_terminals(Counter({('N', 'R9', '1'): 1, ('KEEP', 'R5', '1'): 1}), recipe),
                         Counter({('KEEP', 'R5', '1'): 1}))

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

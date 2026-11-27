"""Tests for the EAGLE compatibility normalizations and the annotation placement.

The normalizations are pure functions over XML and are tested directly. The
placement helper is tested against a real KiCad-shaped fragment; the import
itself needs KiCad 10 and lives in the integration tier.
"""
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from kicad_fusion.emit.kicad_pcb import (
    ANNOTATION_LAYER, BoardImportError, _place_unmapped_annotations,
)
from kicad_fusion.ir.eagle_compat import (
    EagleCompatError, LAYER_RENAMES, MAX_STANDARD_LAYER, normalize_for_kicad,
)

# A six-copper-layer board as Fusion writes it: the inner signal layers carry
# extended IDs (62, 63, 64) while the layer table names them 302, 303, 304.
EXTENDED_STACK = b'''<?xml version="1.0" encoding="utf-8"?>
<eagle version="9.7.0">
 <drawing>
  <layers>
   <layer number="1" name="Top" coloredcolor="0xcc111111" active="yes"/>
   <layer number="2" name="GND" coloredcolor="0xcc222222" active="yes"/>
   <layer number="3" name="Power" coloredcolor="0xcc333333" active="yes"/>
   <layer number="302" name="Signal 1" coloredcolor="0xcc444444" active="yes"/>
   <layer number="303" name="Signal 2" coloredcolor="0xcc555555" active="yes"/>
   <layer number="304" name="Bottom" coloredcolor="0xcc666666" active="yes"/>
   <layer number="21" name="SilkscreenTop" coloredcolor="0xcc777777" active="yes"/>
  </layers>
  <board>
   <designrules>
    <param name="layerSetup" value="(1+2*3+62*63+64)"/>
   </designrules>
   <plain>
    <wire x1="0" y1="0" x2="1" y2="1" layer="303" width="0.15"/>
   </plain>
  </board>
 </drawing>
</eagle>'''

# A layer with the four themed colours and no plain `color`, as Fusion writes it.
FUSION_LAYERS = b'''<?xml version="1.0" encoding="utf-8"?>
<eagle version="9.7.0">
 <drawing>
  <layers>
   <layer number="1" name="Top" blackcolor="0xc8d6524b" whitecolor="0xccc90d0c" coloredcolor="0xccc90d0c" active="yes"/>
   <layer number="97" name="Info" blackcolor="0xc8000000" whitecolor="0xcc808080" coloredcolor="0xcc123456" active="yes"/>
  </layers>
  <board>
   <plain>
    <text x="25" y="6" layer="97" size="1.27">M3 M2.5</text>
    <wire x1="0" y1="0" x2="1" y2="1" layer="20" width="0.1"/>
   </plain>
  </board>
 </drawing>
</eagle>'''


class NormalizeTest(unittest.TestCase):

    def _root(self, data=FUSION_LAYERS):
        return ET.fromstring(normalize_for_kicad(data)[0])

    def test_supplies_the_missing_color_attribute(self):
        layers = {l.get('number'): l for l in self._root().findall('drawing/layers/layer')}
        self.assertEqual(layers['1'].get('color'), '0xC90D0C')
        self.assertEqual(layers['97'].get('color'), '0x123456')

    def test_drops_the_alpha_byte_rather_than_keeping_it(self):
        # Fusion writes 0xAARRGGBB; EAGLE's color is a bare 0xRRGGBB.
        for layer in self._root().findall('drawing/layers/layer'):
            self.assertNotIn('cc', layer.get('color').lower())

    def test_leaves_an_existing_color_alone(self):
        data = FUSION_LAYERS.replace(b'name="Top" ', b'name="Top" color="0xABCDEF" ')
        layers = {l.get('number'): l for l in self._root(data).findall('drawing/layers/layer')}
        self.assertEqual(layers['1'].get('color'), '0xABCDEF')

    def test_renames_the_info_layer_on_items_but_not_the_declaration(self):
        root = self._root()
        text = root.find('drawing/board/plain/text')
        self.assertEqual(text.get('layer'), LAYER_RENAMES['97'])
        # The declaration is identified by number+name, so it must be untouched.
        declaration = {l.get('number'): l for l in root.findall('drawing/layers/layer')}['97']
        self.assertEqual(declaration.get('name'), 'Info')

    def test_reports_what_it_changed(self):
        _, colors, renamed, _stack = normalize_for_kicad(FUSION_LAYERS)
        self.assertEqual(colors, 2)
        self.assertEqual(renamed['97'], [LAYER_RENAMES['97'], 1])

    def test_does_not_touch_other_layers(self):
        wire = self._root().find('drawing/board/plain/wire')
        self.assertEqual(wire.get('layer'), '20')

    def test_rejects_a_document_that_is_not_eagle(self):
        with self.assertRaises(EagleCompatError):
            normalize_for_kicad(b'<?xml version="1.0"?><kicad_pcb/>')

    def test_rejects_unparseable_input(self):
        with self.assertRaises(EagleCompatError):
            normalize_for_kicad(b'<eagle><drawing>')

    def test_output_is_parseable_and_keeps_the_eagle_root(self):
        out, _, _, _ = normalize_for_kicad(FUSION_LAYERS)
        self.assertEqual(ET.fromstring(out).tag, 'eagle')


BOARD_WITH_UNDEFINED = '''(kicad_pcb
	(version 20260206)
	(layers
		(0 "F.Cu" signal)
		(44 "Edge.Cuts" user)
	)
	(gr_line (start 0 0) (end 1 0)
		(layer "Edge.Cuts")
	)
	(gr_text "M3 M2.5"
		(at 25 -6 0)
		(layer "UNDEFINED")
	)
	(gr_text "M1 M2.5"
		(at 33 -93 0)
		(layer "UNDEFINED")
	)
)
'''


class AnnotationPlacementTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.board = Path(self._tmp.name) / 'b.kicad_pcb'
        self.board.write_text(BOARD_WITH_UNDEFINED, encoding='utf-8')

    def test_moves_items_off_the_undefined_layer(self):
        self.assertEqual(_place_unmapped_annotations(self.board), 2)
        text = self.board.read_text(encoding='utf-8')
        self.assertNotIn('UNDEFINED', text)
        self.assertEqual(text.count(f'(layer "{ANNOTATION_LAYER}")'), 2)

    def test_leaves_other_layers_untouched(self):
        _place_unmapped_annotations(self.board)
        self.assertIn('(layer "Edge.Cuts")', self.board.read_text(encoding='utf-8'))

    def test_is_a_no_op_on_a_board_with_none(self):
        clean = Path(self._tmp.name) / 'clean.kicad_pcb'
        clean.write_text(BOARD_WITH_UNDEFINED.replace('UNDEFINED', 'Dwgs.User'), encoding='utf-8')
        before = clean.read_bytes()
        self.assertEqual(_place_unmapped_annotations(clean), 0)
        self.assertEqual(clean.read_bytes(), before)

    def test_raises_if_a_reference_survives(self):
        # A partial edit must not pass silently.
        partial = Path(self._tmp.name) / 'partial.kicad_pcb'
        partial.write_text(BOARD_WITH_UNDEFINED + '\t(net "UNDEFINED")\n', encoding='utf-8')
        with self.assertRaises(BoardImportError):
            _place_unmapped_annotations(partial)


if __name__ == '__main__':
    unittest.main()


class ExtendedStackTest(unittest.TestCase):
    """Fusion's extended copper IDs must land on KiCad's standard 1..16 stack.

    Unmapped, KiCad's importer keeps the layers it recognises and silently drops
    the rest: a real six-layer board arrives as four, and it is unroutable.
    """

    def _normalized(self):
        out, _, _, stack = normalize_for_kicad(EXTENDED_STACK)
        return ET.fromstring(out), stack

    def test_maps_six_layers_onto_the_standard_stack(self):
        _, stack = self._normalized()
        # Both numberings of the same layers must move: the table's 302/303/304 and
        # layerSetup's 62/63/64.
        self.assertEqual(stack, {302: 4, 303: 5, 304: 16, 62: 4, 63: 5, 64: 16})
        self.assertEqual(stack[64], MAX_STANDARD_LAYER)

    def test_rewrites_the_layer_setup(self):
        root, _ = self._normalized()
        param = [p for p in root.findall('drawing/board/designrules/param')
                 if p.get('name') == 'layerSetup'][0]
        self.assertEqual(param.get('value'), '(1+2*3+4*5+16)')

    def test_rewrites_the_layer_table_numbers(self):
        root, _ = self._normalized()
        numbers = [l.get('number') for l in root.findall('drawing/layers/layer')]
        self.assertIn('4', numbers)
        self.assertIn('5', numbers)
        self.assertIn('16', numbers)
        self.assertNotIn('302', numbers)
        self.assertNotIn('303', numbers)

    def test_rewrites_layer_references_in_geometry(self):
        root, _ = self._normalized()
        wire = root.find('drawing/board/plain/wire')
        self.assertEqual(wire.get('layer'), '5')

    def test_leaves_non_copper_layers_alone(self):
        root, _ = self._normalized()
        numbers = [l.get('number') for l in root.findall('drawing/layers/layer')]
        self.assertIn('21', numbers)

    def test_a_standard_stack_is_left_untouched(self):
        standard = EXTENDED_STACK.replace(b'(1+2*3+62*63+64)', b'(1+2*16)')
        _, _, _, stack = normalize_for_kicad(standard)
        self.assertEqual(stack, {})

    def test_a_board_with_no_layer_setup_is_left_untouched(self):
        _, _, _, stack = normalize_for_kicad(FUSION_LAYERS)
        self.assertEqual(stack, {})


class DeepStackTest(unittest.TestCase):
    """A stack deeper than the importer's 16 copper layers is refused, never folded."""

    def test_eighteen_copper_layers_are_refused_with_the_reason(self):
        setup = '(1+' + '*'.join(str(n) for n in range(62, 78)) + '+16)'   # 18 layers
        deep = EXTENDED_STACK.replace(b'(1+2*3+62*63+64)', setup.encode())
        self.assertNotEqual(deep, EXTENDED_STACK)
        with self.assertRaisesRegex(Exception, '18 copper layers.*at most 16'):
            normalize_for_kicad(deep)

    def test_sixteen_layers_still_pass_the_check(self):
        setup = '(1+' + '*'.join(str(n) for n in range(2, 16)) + '+16)'     # 16 layers
        normalize_for_kicad(EXTENDED_STACK.replace(b'(1+2*3+62*63+64)', setup.encode()))


# A 2-layer stack whose table still marks two inner signal layers active, as a Fusion
# 2-layer document can: the stackup's Signal layerdefs name the physical copper.
TWO_LAYER_WITH_ACTIVE_INNER = b'''<?xml version="1.0" encoding="utf-8"?>
<eagle version="9.7.0">
 <drawing>
  <layers>
   <layer number="1" name="Top" coloredcolor="0xcc111111" active="yes"/>
   <layer number="2" name="Inner A" coloredcolor="0xcc222222" active="yes"/>
   <layer number="16" name="Spare" coloredcolor="0xcc333333" active="no"/>
   <layer number="303" name="Inner B" coloredcolor="0xcc444444" active="yes"/>
   <layer number="304" name="Bottom" coloredcolor="0xcc555555" active="yes"/>
  </layers>
  <board>
   <designrules>
    <param name="layerSetup" value="(1*64)"/>
    <layerstackup name="2 Layer Stack">
     <layerdef type="Signal" layer="1" name="Top"/>
     <layerdef type="Core" layer="1" name="Dielectric-1"/>
     <layerdef type="Signal" layer="304" name="Bottom"/>
    </layerstackup>
   </designrules>
   <signals>
    <signal name="N1">
     <wire x1="0" y1="0" x2="1" y2="1" layer="304" width="0.15"/>
     <via x="1" y="1" extent="1-64" drill="0.35"/>
    </signal>
   </signals>
  </board>
 </drawing>
</eagle>'''


class StackupDecidesTest(unittest.TestCase):
    """Without the stackup the counts disagree and nothing is remapped: every via is lost."""

    def test_two_layer_stack_with_active_inner_layers_keeps_its_vias(self):
        out, _, _, stack = normalize_for_kicad(TWO_LAYER_WITH_ACTIVE_INNER)
        root = ET.fromstring(out)
        self.assertEqual(stack, {304: 16, 64: 16})
        self.assertEqual(root.find('.//via').get('extent'), '1-16')
        self.assertEqual(root.find('.//signal/wire').get('layer'), '16')

    def test_without_a_matching_stackup_nothing_is_guessed_and_the_board_is_refused(self):
        # neither guessed nor imported with layers missing: the importer would drop their copper
        bare = TWO_LAYER_WITH_ACTIVE_INNER.replace(b'type="Signal" layer="304"', b'type="Core" layer="304"')
        with self.assertRaisesRegex(EagleCompatError, 'cannot be mapped without losing copper'):
            normalize_for_kicad(bare)

    def test_a_blind_via_stack_is_counted_by_its_layers_not_its_depth_numbers(self):
        from kicad_fusion.ir.eagle_compat import _copper_stack, through_extent
        import xml.etree.ElementTree as ET
        self.assertEqual(_copper_stack('[2:1+2*63+64:63]'), [1, 2, 63, 64])
        doc = ET.fromstring('<eagle><drawing><board><designrules><param name="layerSetup" value="[2:1+2*63+64:63]"/>'
                            '</designrules></board></drawing></eagle>')
        self.assertEqual(through_extent(doc), '1-64')
        self.assertIsNone(through_extent(ET.fromstring('<eagle/>')))

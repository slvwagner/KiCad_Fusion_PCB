"""One library catalog supplies editable KiCad and native Fusion definitions."""
import copy
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
from kicad_fusion.ir import design_truth as truth
from kicad_fusion.ir.sexpr import parse,children,child,value,dumps
from kicad_fusion.emit import fusion_schematic,fusion_library


class LibraryTruthTests(unittest.TestCase):
    def test_footprint_instance_properties_do_not_fork_library_geometry(self):
        a=parse('(footprint "A" (property "Reference" "R1" (at 1 2 0)) (property "Value" "10k") (pad "1" smd rect (at 0 0) (size 1 2) (uuid "one")))')
        b=parse('(footprint "B" (property "Reference" "R2" (at 4 5 90)) (property "Value" "20k") (pad "1" smd rect (at 0 0) (size 1 2) (uuid "two")))')
        self.assertEqual(dumps(truth.footprint_definition(a,'Shared')),dumps(truth.footprint_definition(b,'Shared')))
        child(children(b,'pad')[0],'size')[1]='3'
        self.assertNotEqual(dumps(truth.footprint_definition(a,'Shared')),dumps(truth.footprint_definition(b,'Shared')))

    def test_kicad_library_is_generated_from_embedded_definition(self):
        definition=parse('(symbol "Local:Power" (power) (symbol "Power_1_1" (pin power_in line (at 0 0 90) (length 0) (name "VCC") (number "1"))))')
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);catalog=truth.materialize_symbols(root,{'Local:Power':definition})
            actual=parse((root/'Local.kicad_sym').read_text())
            self.assertEqual(children(actual,'symbol')[0][1],'Power')
            self.assertEqual(catalog['Local:Power']['pins'][0]['electrical_type'],'power_in')
            self.assertIn('${KIPRJMOD}/Local.kicad_sym',(root/'sym-lib-table').read_text())


class NativePowerDevicesTests(unittest.TestCase):
    def build(self,root):
        definitions='''(symbol "L:R" (symbol "R_1_1"
          (pin passive line (at -2 0 0) (length 1) (name "~") (number "1"))
          (pin passive line (at 2 0 180) (length 1) (name "~") (number "2"))))'''
        for name,kind in [('GND','power_in'),('VCC','power_in'),('FLAG','power_out')]:
            definitions+=f'''(symbol "L:{name}" (power) (symbol "{name}_1_1"
              (polyline (pts (xy -1 -1) (xy 0 0) (xy 1 -1)) (stroke (width .15)))
              (pin {kind} line (at 0 0 90) (length 0) (name "{name}") (number "1"))))'''
        instances=''
        for ref,lib,val,x,y in [('R1','R','1k',10,10),('#PWR1','GND','GND',14,10),('#PWR2','GND','GND',20,10),('#PWR3','VCC','VCC',6,10),('#FLG1','FLAG','PWR_FLAG',8,10)]:
            instances+=f'''(symbol (lib_id "L:{lib}") (at {x} {y} 0) (unit 1)
              (property "Reference" "{ref}" (at {x} {y-2} 0) (effects (hide yes)))
              (property "Value" "{val}" (at {x} {y+3} 0) (effects (font (size 1 1)))))'''
        path=root/'design.kicad_sch';path.write_text('(kicad_sch (lib_symbols '+definitions+') '+instances+
            '(wire (pts (xy 6 10) (xy 8 10))) (wire (pts (xy 12 10) (xy 14 10))))')
        template=ET.fromstring('<eagle version="9.7.0"><drawing><schematic><libraries/><parts/><sheets/></schematic></drawing></eagle>')
        package=ET.fromstring('<package name="R1"><smd name="1"/><smd name="2"/></package>')
        nets=ET.fromstring('<export><nets><net name="VCC"><node ref="R1" pin="1"/></net><net name="GND"><node ref="R1" pin="2"/></net></nets></export>')
        native,report=fusion_schematic.build(template,path,{'R1':package},nets,{'VCC':'VCC','GND':'GND'})
        board=ET.fromstring('<eagle><drawing><board><libraries><library><packages/></library></libraries></board></drawing></eagle>')
        board.find('.//packages').append(copy.deepcopy(package))
        return native,board,report

    def test_supplies_are_shared_library_devices_with_connected_pins(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);native,board,report=self.build(root)
            self.assertEqual(report['power_devices'],['GND','PWR_FLAG','VCC'])
            lib=native.find('.//libraries/library')
            self.assertEqual(len(lib.findall("symbols/symbol[@name='GND']")),1)
            self.assertEqual(lib.find("symbols/symbol[@name='GND']/pin").get('direction'),'sup')
            self.assertEqual(lib.find("symbols/symbol[@name='PWR_FLAG']/pin").get('direction'),'out')
            self.assertIsNone(lib.find("devicesets/deviceset[@name='GND']/devices/device").get('package'))
            self.assertEqual(len(native.findall(".//pinref[@part='PWR1']")),1)
            self.assertEqual(len(native.findall(".//pinref[@part='PWR2']")),1)
            report=fusion_library.build(native,board,root/'shared.lbr')
            self.assertEqual(report['devices'],4);self.assertEqual(report['packages'],1)
            self.assertEqual(len(ET.parse(root/'shared.lbr').findall('.//symbol')),4)

    def test_library_validation_rejects_pin_to_pad_drift(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);native,board,_=self.build(root)
            native.find('.//connect').set('pad','absent')
            with self.assertRaisesRegex(ValueError,'absent pad'):
                fusion_library.build(native,board,root/'shared.lbr')


if __name__=='__main__':unittest.main()

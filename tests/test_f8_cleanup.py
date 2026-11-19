"""F8 repair declares NC additions and never hides unmapped electrical pads."""
import tempfile
import unittest
from pathlib import Path
from kicad_fusion.ir.sexpr import parse,children,child,value
from kicad_fusion.review.f8_cleanup import add_nc_pins,warning_audit


class F8CleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        definition='''(symbol "Part" (symbol "Part_1_1"
            (pin passive line (at 0 0 0) (length 1) (name "IN") (number "1"))))'''
        (self.root/'Local.kicad_sym').write_text('(kicad_symbol_lib '+definition+')')
        (self.root/'sym-lib-table').write_text('(sym_lib_table (lib (name "Local") (type "KiCad") (uri "${KIPRJMOD}/Local.kicad_sym")))')
        placed=''.join(f'(symbol (lib_id "Local:Part") (at {x} 20 0) (unit 1) (uuid "{ref}") (property "Reference" "{ref}"))' for ref,x in [('U1',10),('U2',20)])
        (self.root/'sheet.kicad_sch').write_text('(kicad_sch (lib_symbols '+definition.replace('"Part"','"Local:Part"',1)+')'+placed+')')
        self.spec=dict(library='Local',symbol='Part',number='8',at=[-2,0,0],length=1,references=['U1','U2'])

    def test_nc_pin_is_present_in_library_cache_and_both_instances(self):
        result=add_nc_pins(self.root,[self.spec]);self.assertEqual(len(result),2)
        sch=parse((self.root/'sheet.kicad_sch').read_text())
        self.assertEqual(len(children(sch,'no_connect')),2)
        for instance in children(sch,'symbol'):
            self.assertEqual([str(p[1]) for p in children(instance,'pin')],['8'])
        definition=children(parse((self.root/'Local.kicad_sym').read_text()),'symbol')[0]
        pin=next(p for b in children(definition,'symbol') for p in children(b,'pin') if value(p,'number')=='8')
        self.assertEqual(pin[1],'no_connect')

    def test_undeclared_instance_is_not_silently_modified(self):
        self.spec['references']=['U1'];before=(self.root/'sheet.kicad_sch').read_bytes()
        with self.assertRaisesRegex(ValueError,'undeclared'):add_nc_pins(self.root,[self.spec])
        self.assertEqual(before,(self.root/'sheet.kicad_sch').read_bytes())

    def test_audit_keeps_numbered_unmapped_pad_visible(self):
        (self.root/'Parts.pretty').mkdir();(self.root/'Parts.pretty/Part.kicad_mod').write_text('(footprint "Part")')
        (self.root/'fp-lib-table').write_text('(fp_lib_table (lib (name "Parts") (type "KiCad") (uri "${KIPRJMOD}/Parts.pretty")))')
        board=self.root/'board.kicad_pcb';board.write_text('''(kicad_pcb (footprint "Parts:Part" (property "Reference" "U1")
          (pad "1" smd rect) (pad "P$1" smd rect) (pad "" smd rect)))''')
        net=self.root/'net.xml';net.write_text('''<export><components><comp ref="U1"><footprint>Parts:Part</footprint><libsource lib="Local" part="Part"/></comp></components>
          <libparts><libpart lib="Local" part="Part"><pins><pin num="1"/></pins></libpart></libparts></export>''')
        self.assertEqual(warning_audit(board,net,self.root),[dict(reference='U1',pad='P$1',kind='pad_absent_from_symbol')])


if __name__=='__main__':unittest.main()

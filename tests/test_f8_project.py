import tempfile,unittest,xml.etree.ElementTree as ET
from pathlib import Path
from kicad_fusion.review.f8_project import repair
from kicad_fusion.ir.sexpr import parse,child,children,value
from kicad_fusion.roundtrip.readback import compare_board

class F8ProjectTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  (self.root/'Local.pretty').mkdir()
  self.pad='(pad "P$1" smd rect (at 2 3) (size 1 2) (layers "F.Cu") (uuid "pad"))'
  fp='(footprint "Local:One" (property "Reference" "J1") (property "Value" "Conn") '+self.pad+')'
  (self.root/'board.kicad_pcb').write_text('(kicad_pcb '+fp+')');(self.root/'Local.pretty/One.kicad_mod').write_text(fp)
  (self.root/'root.kicad_sch').write_text('(kicad_sch (uuid "sheet") (symbol (uuid "symbol") (unit 1) (property "Reference" "J1")))')
  self.net=self.root/'net.xml';self.net.write_text('<export><components><comp ref="J1"><libsource lib="L" part="P"/><sheetpath names="/" tstamps="/sheet/"/></comp></components><libparts><libpart lib="L" part="P"><pins><pin num="1" name="SIG" type="passive"/></pins></libpart></libparts></export>')
  self.native={'brd':ET.fromstring('<eagle><drawing><board><signals/></board></drawing></eagle>'),'sch':ET.fromstring('<eagle><drawing><schematic><parts><part name="J1" library="L" deviceset="D" device=""/></parts><libraries><library name="L"><devicesets><deviceset name="D"><devices><device name=""><connects><connect pad="1"/></connects></device></devices></deviceset></devicesets></library></libraries></schematic></drawing></eagle>')}
 def test_support_land_and_library_unnumbered_with_reverse_identity(self):
  result=repair(self.root,self.native,self.net);self.assertEqual(result['pads'][0]['native_pad'],'P$1')
  fp=children(parse((self.root/'board.kicad_pcb').read_text()),'footprint')[0]
  self.assertEqual(children(fp,'pad')[0][1],'');self.assertEqual(value(fp,'sheetfile'),'root.kicad_sch')
  self.assertEqual(children(parse((self.root/'Local.pretty/One.kicad_mod').read_text()),'pad')[0][1],'')
  self.assertEqual(repair(self.root,self.native,self.net)['pads'],result['pads'])
 def test_connected_or_mapped_pad_is_never_unnumbered(self):
  self.native['sch'].find('.//connect').set('pad','P$1')
  with self.assertRaisesRegex(ValueError,'electrical'):repair(self.root,self.native,self.net)
 def test_missing_library_identity_refuses(self):
  (self.root/'Local.pretty/One.kicad_mod').write_text('(footprint "One")')
  with self.assertRaisesRegex(ValueError,'differ'):repair(self.root,self.native,self.net)

class NestedKeepoutTests(unittest.TestCase):
 def board(self,shift=0,localpad=2,zone_extra=0):
  return f'(kicad_pcb (footprint "X" (uuid "fp") (at {10+shift} {10+shift}) (property "Reference" "J1") (pad "1" smd rect (at {localpad} 3)) (zone (polygon (pts (xy {10+shift+zone_extra} {20+shift}) (xy {11+shift} {21+shift})))))(gr_rect (uuid "edge") (layer "Edge.Cuts") (start {shift} {shift}) (end {30+shift} {30+shift}))(gr_line (uuid "edge2") (layer "Edge.Cuts") (start {shift} {shift}) (end {shift} {30+shift})))'
 def test_global_keepout_shift_is_projection_but_pad_and_zone_edits_remain(self):
  self.assertEqual([x['kind'] for x in compare_board(self.board(),self.board(20),'b')],['coordinate_frame'])
  for moved in (self.board(20,localpad=4),self.board(20,zone_extra=1)):
   self.assertIn('board_footprint',[x['kind'] for x in compare_board(self.board(),moved,'b')])

"""Added-pad repairs retain prior nets and refuse unproven attachment points."""
import copy
from collections import Counter
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from kicad_fusion.review import pad_connection as repair
from kicad_fusion.ir.sexpr import parse,children,child
from kicad_fusion.verify.parity import Node as Terminal


def native_fixture():
    return {'sch':ET.fromstring('''<eagle><drawing><schematic><libraries><library name="Parts"><symbols><symbol name="S"><pin name="VNEG" x="0" y="0"/></symbol></symbols><devicesets><deviceset name="D"><gates><gate name="G" symbol="S"/></gates><devices><device name=""><connects><connect gate="G" pin="VNEG" pad="7"/></connects></device></devices></deviceset></devicesets></library></libraries><parts><part name="U1" library="Parts" deviceset="D" device=""/></parts><sheets><sheet><instances><instance part="U1" gate="G" x="30" y="40"/></instances><nets><net name="VNEG"><segment><pinref part="U1" gate="G" pin="VNEG"/><wire x1="30" y1="40" x2="20" y2="40" width="0.15" layer="91"/></segment></net></nets></sheet></sheets></schematic></drawing></eagle>'''),
            'brd':ET.fromstring('<eagle><drawing><board><signals><signal name="VNEG"><contactref element="U1" pad="7"/></signal></signals></board></drawing></eagle>')}


def plan():
    return {'supply_pad':'7','pads':['17','H'],'pin':{'name':'EP','at':[-5,5],'length':'middle','angle':90},'instances':[{'reference':'U1','join_native':[25,40]}]}


class PadConnectionTests(unittest.TestCase):
    def test_native_pin_mappings_and_wire_split_keep_every_existing_terminal(self):
        docs=native_fixture();before=copy.deepcopy(docs);result=repair.extend_native(docs,plan(),{'U1':'VNEG'})
        self.assertEqual(result['U1']['native_landing'],[25,45])
        segment=docs['sch'].find('.//segment')
        self.assertEqual([(p.get('part'),p.get('pin')) for p in segment.findall('pinref')],[('U1','VNEG'),('U1','EP'),('U1','EP_H')])
        wires=[tuple(float(w.get(k)) for k in ('x1','y1','x2','y2')) for w in segment.findall('wire')]
        self.assertCountEqual(wires,[(30,40,25,40),(25,40,20,40),(25,45,25,40)])
        self.assertEqual([c.get('pad') for c in docs['brd'].findall('.//contactref')],['7','17','H'])
        self.assertEqual(len(before['sch'].findall('.//pin')),1)

    def test_unconnected_join_and_preassigned_pad_refuse(self):
        spec=plan();spec['instances'][0]['join_native']=[25,42]
        with self.assertRaisesRegex(ValueError,'not on'):repair.extend_native(native_fixture(),spec,{'U1':'VNEG'})
        docs=native_fixture();ET.SubElement(docs['brd'].find('.//signal'),'contactref',element='U1',pad='17')
        with self.assertRaisesRegex(ValueError,'already netted'):repair.extend_native(docs,plan(),{'U1':'VNEG'})

    def test_unselected_shared_device_and_rotated_instance_refuse(self):
        docs=native_fixture();ET.SubElement(docs['sch'].find('.//parts'),'part',name='U2',library='Parts',deviceset='D')
        with self.assertRaisesRegex(ValueError,'unselected'):repair.extend_native(docs,plan(),{'U1':'VNEG'})
        docs=native_fixture();docs['sch'].find('.//instance').set('rot','R90')
        with self.assertRaisesRegex(ValueError,'Rotated'):repair.extend_native(docs,plan(),{'U1':'VNEG'})

    def test_kicad_adds_visible_and_hidden_pins_and_preserves_supply_wire(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            symbol='(symbol "Parts:S" (symbol "S_1_1" (pin passive line (at 0 0 90) (length 5.08) (name "VNEG") (number "7"))))'
            text='(kicad_sch (lib_symbols '+symbol+') (symbol (lib_id "Parts:S") (at 30 60 0) (unit 1) (uuid "part") (property "Reference" "U1")) (wire (pts (xy 30 60) (xy 20 60)) (stroke (width .15) (type default)) (uuid "wire")) (label "VNEG" (at 20 60 0)))'
            (root/'sheet.kicad_sch').write_text(text);(root/'Parts.kicad_sym').write_text('(kicad_symbol_lib '+symbol.replace('"Parts:S"','"S"')+')')
            resolved=repair.extend_native(native_fixture(),plan(),{'U1':'VNEG'})
            repair.extend_kicad(root,plan(),resolved)
            tree=parse((root/'sheet.kicad_sch').read_text());library=children(child(tree,'lib_symbols'),'symbol')[0]
            pins=children(children(library,'symbol')[0],'pin')
            self.assertEqual([child(p,'number')[1] for p in pins],['7','17','H'])
            self.assertIsNone(child(pins[1],'hide'));self.assertIsNotNone(child(pins[2],'hide'))
            self.assertEqual(len(children(tree,'wire')),3);self.assertEqual(len(children(tree,'junction')),1)
            self.assertEqual(children(tree,'global_label'),[])
            self.assertEqual(children(tree,'label'),children(parse(text),'label'))

    def test_board_alignment_preserves_complete_partition_and_all_copper_assignments(self):
        with tempfile.TemporaryDirectory() as temp:
            board=Path(temp)/'b.kicad_pcb'
            original='(kicad_pcb (footprint "A" (property "Reference" "U1") (pad "7" smd rect (net "VNEG")) (pad "17" smd rect (net "VNEG"))) (segment (net "VNEG")) (via (net "VNEG")) (zone (net "VNEG") (net_name "VNEG")))'
            board.write_text(original)
            nodes=Counter({Terminal('/Sense/VNEG','U1','7'):1,Terminal('/Sense/VNEG','U1','17'):1})
            mapping={'VNEG':'/Sense/VNEG'}
            repair.align_board_net_names(board,mapping,nodes)
            self.assertEqual(board.read_text().count('"/Sense/VNEG"'),6)
            board.write_text(original)
            with self.assertRaisesRegex(ValueError,'partitions differ'):
                repair.align_board_net_names(board,mapping,Counter({Terminal('/Sense/VNEG','U1','7'):1}))
            self.assertEqual(board.read_text(),original)
            board.with_suffix('.kicad_pro').write_text(json.dumps({'net_settings':{'netclass_patterns':[{'pattern':'V*','netclass':'Power'}]}}))
            with self.assertRaisesRegex(ValueError,'netclasses'):repair.align_board_net_names(board,mapping,nodes)
            self.assertEqual(board.read_text(),original)

    def test_board_alignment_refuses_existing_destination_net(self):
        with tempfile.TemporaryDirectory() as temp:
            board=Path(temp)/'b.kicad_pcb';board.write_text('(kicad_pcb (net "VNEG") (net "/Sense/VNEG"))')
            with self.assertRaisesRegex(ValueError,'collide'):
                repair.align_board_net_names(board,{'VNEG':'/Sense/VNEG'},Counter())


if __name__=='__main__':unittest.main()

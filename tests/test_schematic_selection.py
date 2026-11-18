"""Selection envelopes checked against asymmetric native plots, including mirrors."""
import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from kicad_fusion import env
from kicad_fusion.emit import kicad_sch
from kicad_fusion.ir.sexpr import parse,child,children,dumps,Node
from kicad_fusion.review.schematic_workspace import symbol_bounds
from tests.test_emit_sch import definition,model


SHAPE='''(symbol "Box" (in_bom yes) (on_board yes)
 (property "Reference" "U" (at 0 0 0) (effects (font (size 1 1)) (hide yes)))
 (property "Value" "Box" (at 0 0 0) (effects (font (size 1 1)) (hide yes)))
 (symbol "Box_1_1" (rectangle (start 1 2) (end 4 6)
 (stroke (width .15) (type default)) (fill (type none)))))'''


def fixture():
    symbols=[]
    for m,mirror in enumerate((None,'x','y')):
        for a,angle in enumerate((0,90,180,270)):
            symbols.append(dict(model()['symbols'][0],ref=f'U{len(symbols)+1}',lib_id='Test:Box',
                                at=[30+a*40,30+m*40],angle=angle,mirror=None,pin_numbers=[]))
    tree=parse(kicad_sch.render_sheet(model(lib_symbols=[definition('Test:Box',SHAPE)],symbols=symbols,wires=[],labels=[])))
    # Native grammar stores mirror beside at; this tests the existing native
    # schematic input, independently of the generator's mirror representation.
    for n,symbol in enumerate(children(tree,'symbol')):
        mirror=(None,'x','y')[n//4]
        if mirror:symbol.append(Node(['mirror',mirror]))
    return dumps(tree)


class SelectionBoundsTests(unittest.TestCase):
    def test_body_unit_and_hidden_pins(self):
        tree=parse('(kicad_sch (lib_symbols (symbol "Test:S" (symbol "S_1_1" (rectangle (start 1 2) (end 4 6)) (pin passive line (at 20 20 0) (length 5) (hide yes))) (symbol "S_2_1" (rectangle (start -50 -50) (end 50 50))))) (symbol (lib_id "Test:S") (unit 1) (at 30 40 90)))')
        self.assertEqual(symbol_bounds(tree,child(tree,'symbol')),[23.65,35.65,28.35,39.35])

    def test_unknown_transform_has_no_guessed_envelope(self):
        tree=parse('(kicad_sch (lib_symbols (symbol "Test:S" (symbol "S_1_1" (circle (center 0 0) (radius 2))))) (symbol (lib_id "Test:S") (unit 1) (at 30 40 17)))')
        self.assertIsNone(symbol_bounds(tree,child(tree,'symbol')))

    @unittest.skipUnless(os.environ.get('KFR_KICAD_ROOT'),'native KiCad opt-in')
    def test_all_mirrors_and_right_angles_agree_with_engine_graphics(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);sch=root/'demo.kicad_sch';sch.write_text(fixture(),encoding='utf-8')
            result=env.run_hidden([str(env.kicad_cli()),'sch','export','svg','--output',str(root/'plots'),str(sch)],kicad_config_home=root/'profile',crash_dialogs_suppressed=True)
            self.assertEqual(result.returncode,0,result.stderr)
            svg=ET.fromstring(next((root/'plots').glob('*.svg')).read_bytes());envelopes=[]
            for item in svg.iter():
                if item.tag.endswith('}rect'):
                    x,y,w,h=(float(item.get(k,'0')) for k in ('x','y','width','height'));envelopes.append([x,y,x+w,y+h])
                if item.tag.endswith('}path'):
                    values=list(map(float,re.findall(r'-?\d+(?:\.\d+)?',item.get('d',''))))
                    if len(values) in (8,10):envelopes.append([min(values[::2]),min(values[1::2]),max(values[::2]),max(values[1::2])])
            tree=parse(sch.read_text())
            for symbol in children(tree,'symbol'):
                bounds=symbol_bounds(tree,symbol);expected=[bounds[i]+(.35 if i<2 else -.35) for i in range(4)]
                self.assertTrue(any(max(abs(a-b) for a,b in zip(expected,box))<.001 for box in envelopes),(child(symbol,'at'),child(symbol,'mirror'),expected,envelopes))


if __name__=='__main__':unittest.main()

"""Explicit models stay portable and cannot conceal wrong pin orientation."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from kicad_fusion.ir.sexpr import parse,children,dumps
from kicad_fusion.review.assembly_models import assign_models,check_contact_landings


class ModelAssignmentTests(unittest.TestCase):
    footprint='''(footprint "PKG" (layer "F.Cu")
      (property "Reference" "U1")
      (pad "1" smd rect (at -1 -1) (size .6 .4) (layers "F.Cu" "F.Mask"))
      (pad "2" smd rect (at 1 1) (size .6 .4) (layers "F.Cu" "F.Mask")))'''
    contacts={'1':[-1.1,.9,0,-.9,1.1,.2],'2':[.9,-1.1,0,1.1,-.9,.2]}

    def test_named_contacts_use_step_y_up(self):
        result=check_contact_landings(parse(self.footprint),self.contacts)
        self.assertEqual(result['1']['centre_local_board_mm'],[-1,-1])

    def test_swapped_contacts_refuse_even_when_geometry_counts_match(self):
        with self.assertRaisesRegex(ValueError,'numbered copper pad'):
            check_contact_landings(parse(self.footprint),{'1':self.contacts['2'],'2':self.contacts['1']})

    def test_portable_assignment_and_stale_source_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);project=root/'project';project.mkdir();lib=project/'Parts.pretty';lib.mkdir()
            (lib/'PKG.kicad_mod').write_text(self.footprint)
            (project/'fp-lib-table').write_text('(fp_lib_table (lib (name "Parts") (type "KiCad") (uri "${KIPRJMOD}/Parts.pretty")))')
            board=project/'board.kicad_pcb';board.write_text('(kicad_pcb '+self.footprint.replace('"PKG"','"Parts:PKG"',1)+')')
            original=parse(board.read_text());source=root/'vendor.step';source.write_bytes(b'fixture model')
            spec=dict(footprint='Parts:PKG',source={'path':source.name,'sha256':hashlib.sha256(source.read_bytes()).hexdigest()},
                source_url='https://example.com/package.step',bounds_mm=[-1,-1,0,1,1,.8],contact_bounds_mm=self.contacts)
            check=lambda p,b,c:dict(bounds_mm=b,contact_solids_mm=c)
            records=assign_models(root,board,{'U1':spec},geometry_check=check)
            model=project/records[0]['path'];self.assertEqual(model.read_bytes(),source.read_bytes())
            updated=parse(board.read_text());fp=children(updated,'footprint')[0]
            node=children(fp,'model')[0]
            self.assertEqual(children(parse((lib/'PKG.kicad_mod').read_text()),'model'),[node])
            fp.remove(node);self.assertEqual(dumps(updated),dumps(original),'electrical and footprint geometry unchanged')
            unchanged=board.read_bytes();source.write_bytes(b'changed source')
            with self.assertRaises(ValueError):assign_models(root,board,{'U1':spec},geometry_check=check)
            self.assertEqual(board.read_bytes(),unchanged)


if __name__=='__main__':unittest.main()

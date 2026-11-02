"""Adapted predecessor readback/transaction regressions; provenance recorded."""
import unittest,copy,json,xml.etree.ElementTree as ET
from kicad_fusion.roundtrip.readback import compare_board,compare_schematic,canonical,project_changes,runtime_file
from kicad_fusion.roundtrip.merge import frame,wire_from,wire_key,via_from,transform_attributes,sweep

BOARD='''(kicad_pcb (version 20260314) (layers (0 "F.Cu" signal) (2 "B.Cu" signal))
(footprint "P" (layer "F.Cu") (uuid "f1") (at 100 100) (property "Reference" "R1") (property "Value" "100k") (pad "1" smd rect (net "GND")))
(footprint "P" (layer "F.Cu") (uuid "f2") (at 110 100) (property "Reference" "R2") (property "Value" "100k") (pad "1" smd rect (net "GND")))
(segment (start 100 100) (end 110 100) (width 0.2) (layer "F.Cu") (net "GND") (uuid "t1"))
(gr_rect (start 90 90) (end 120 110) (layer "Edge.Cuts") (uuid "edge1"))
(gr_line (start 90 90) (end 120 90) (layer "Edge.Cuts") (uuid "edge2")))'''
NATIVE='''<eagle><drawing><layers><layer number="1" name="Top"/><layer number="16" name="Bottom"/></layers><board><designrules><param name="layerSetup" value="(1*16)"/></designrules><elements><element name="R1" x="0" y="0" rot="R0"/><element name="R2" x="10" y="0" rot="R0"/></elements><signals><signal name="GND"><contactref element="R1" pad="1"/><contactref element="R2" pad="1"/><wire x1="0" y1="0" x2="10" y2="0" width="0.2" layer="1"/></signal></signals></board></drawing></eagle>'''
POLICY = {'layers': {'F.Cu':'1', 'B.Cu':'16'}, 'through_via_extent':'1-16', 'min_via_drill_mm':0.2, 'min_annular_ring_mm':0.1}
class ReadbackTests(unittest.TestCase):
 def test_no_change(self):self.assertEqual(compare_board(BOARD,BOARD,'b'),[])
 def test_formatting_not_geometry(self):self.assertEqual(compare_board(BOARD,BOARD.replace('100 100','100.000 100.0'),'b'),[])
 def test_width_change_found(self):
  rows=compare_board(BOARD,BOARD.replace('width 0.2','width 0.4'),'b');self.assertEqual(len(rows),1);self.assertEqual(set(rows[0]['details']['fields']),{'width'})
 def test_new_track_id_is_not_reroute(self):
  rows=compare_board(BOARD,BOARD.replace('"t1"','"new"'),'b');self.assertEqual(rows[0]['kind'],'object_identity')
 def test_frame_shift_still_finds_real_edit(self):
  from kicad_fusion.roundtrip.readback import semantic_board,unshift_board,encoded
  # Serialize an explicitly translated copy, then change width inside it.
  from kicad_fusion.roundtrip.tokens import parse_sexpr
  t=unshift_board(semantic_board(BOARD),(-20,-30))['tree']
  def emit(x):return '('+' '.join(map(emit,x))+')' if isinstance(x,list) else x
  moved=emit(t);rows=compare_board(BOARD,moved,'b');self.assertEqual([r['kind'] for r in rows],['coordinate_frame'])
  rows=compare_board(BOARD,moved.replace('width 0.2','width 0.4'),'b');self.assertEqual({r['kind'] for r in rows},{'coordinate_frame','board_segment'})
 def test_outline_change_is_not_frame(self):
  rows=compare_board(BOARD,BOARD.replace('end 120 110','end 121 110'),'b');self.assertNotIn('coordinate_frame',[r['kind'] for r in rows])
 def test_native_alias_and_frame_verified(self):
  from kicad_fusion.roundtrip.readback import semantic_board
  context=frame(semantic_board(BOARD),ET.fromstring(NATIVE),POLICY);self.assertEqual((context['dx'],context['dy']),(100,100));node=next(v['node'] for v in semantic_board(BOARD)['items'].values() if v['summary']['kind']=='segment');name,attrs=wire_from(node,context);self.assertEqual(name,'GND');self.assertEqual(attrs['x2'],'10');self.assertEqual(attrs['y2'],'0')
 def test_native_baseline_drift_rejected(self):
  from kicad_fusion.roundtrip.readback import semantic_board
  with self.assertRaisesRegex(ValueError,'Placement baseline'):frame(semantic_board(BOARD),ET.fromstring(NATIVE.replace('x="10"','x="12"')),POLICY)
 def test_schematic_change_found(self):
  a='(kicad_sch (uuid "root") (symbol (lib_id "X") (uuid "s1") (property "Reference" "R1") (property "Value" "1k")))';rows=compare_schematic(a,a.replace('"1k"','"2k"'),'s');self.assertEqual(rows[0]['kind'],'schematic_symbol')
 def test_project_rule_change_not_ignored(self):self.assertTrue(project_changes({'board':{'rules':1}},{'board':{'rules':2}}))
 def test_runtime_history_not_design(self):self.assertTrue(runtime_file('.history/sheets/a.kicad_sch'));self.assertFalse(runtime_file('sheets/a.kicad_sch'))
 def test_attribute_rotation_and_side(self):
  e=ET.fromstring('<element><attribute x="2" y="0" layer="51" rot="R0"/></element>');transform_attributes(e,{'x':'0','y':'0','rot':'R0'},{'x':'10','y':'20','rot':'R90'});a=e.find('attribute');self.assertAlmostEqual(float(a.get('x')),10);self.assertAlmostEqual(float(a.get('y')),22);self.assertEqual(a.get('rot'),'R90')
 def test_conversion_tolerance_preserves_exact_source_vertex(self):
  from kicad_fusion.roundtrip.merge import to_native
  context={'dx':100,'dy':100,'anchors':{'N':[(37.38,47.89)]}}
  self.assertEqual(to_native((137.379999,52.11),context,'N'),(37.38,47.89))
 def test_nearby_distinct_vertices_are_not_guessed(self):
  from kicad_fusion.roundtrip.merge import to_native
  context={'dx':0,'dy':0,'anchors':{'N':[(1,1),(1.000002,1)]}}
  with self.assertRaisesRegex(ValueError,'Ambiguous'):to_native((1.000001,-1),context,'N')
 def test_arc_sweep(self):self.assertAlmostEqual(sweep((1,0),(2**-.5,2**-.5),(0,1)),90)
class TransactionTests(unittest.TestCase):
 def fixture(self,new):
  from kicad_fusion.roundtrip.merge import plan
  a=ET.fromstring(NATIVE);sch=ET.fromstring('<eagle><drawing><schematic><parts><part name="R1" value="100k"/><part name="R2" value="100k"/></parts></schematic></drawing></eagle>')
  for e in a.findall('drawing/board/elements/element'):e.set('value','100k')
  docs={'brd':a,'sch':sch};report={'readback_id':'test','findings':compare_board(BOARD,new,'b')};proposal=plan(report,{'b':BOARD.encode()},{'b':new.encode()},docs,{'board':'b'},POLICY)
  return docs,proposal
 def test_forward_copper_changed_width_rejected(self):
  from kicad_fusion.roundtrip.merge import verify_copper_projection
  with self.assertRaisesRegex(ValueError,'copper or via geometry'):verify_copper_projection(BOARD,BOARD.replace('width 0.2','width 0.4'),ET.fromstring(NATIVE),POLICY)
 def test_forward_copper_multiset_checked(self):
  from kicad_fusion.roundtrip.merge import verify_copper_projection
  self.assertEqual(verify_copper_projection(BOARD,BOARD,ET.fromstring(NATIVE),POLICY)['tracks_and_vias'],1)
 def test_full_route_replay(self):
  from kicad_fusion.roundtrip.merge import apply
  docs,proposal=self.fixture(BOARD.replace('width 0.2','width 0.4'));self.assertTrue(proposal['can_apply']);result=apply(docs,proposal);self.assertEqual(result['brd'].find('drawing/board/signals/signal/wire').get('width'),'0.4');self.assertEqual(docs['brd'].find('drawing/board/signals/signal/wire').get('width'),'0.2')
 def test_mixed_unsupported_is_atomic(self):
  from kicad_fusion.roundtrip.merge import apply
  docs,proposal=self.fixture(BOARD.replace('width 0.2','width 0.4').replace('end 120 110','end 121 110'));self.assertFalse(proposal['can_apply'])
  with self.assertRaisesRegex(ValueError,'no partial'):apply(docs,proposal)
 def test_concurrent_schematic_not_overwritten(self):
  from kicad_fusion.roundtrip.merge import apply
  docs,proposal=self.fixture(BOARD.replace('width 0.2','width 0.4'));docs['sch'].find('drawing/schematic/parts/part').set('value','user')
  with self.assertRaisesRegex(ValueError,'schematic baseline'):apply(docs,proposal)
 def test_values_updated_on_both_sides(self):
  from kicad_fusion.roundtrip.merge import apply
  docs,proposal=self.fixture(BOARD.replace('(property "Value" "100k")','(property "Value" "99k")',1));self.assertTrue(proposal['can_apply']);result=apply(docs,proposal);self.assertEqual(result['sch'].find('drawing/schematic/parts/part').get('value'),'99k');self.assertEqual(result['brd'].find('drawing/board/elements/element').get('value'),'99k')
 def test_small_new_via_rejected(self):
  from kicad_fusion.roundtrip.readback import semantic_board
  from kicad_fusion.roundtrip.tokens import parse_sexpr
  c=frame(semantic_board(BOARD),ET.fromstring(NATIVE),POLICY)
  with self.assertRaisesRegex(ValueError,'minimum'):via_from(parse_sexpr('(via (at 100 100) (size 0.4) (drill 0.1) (layers "F.Cu" "B.Cu") (net "GND"))'),c)
 def test_new_unknown_file_is_visible(self):
  import tempfile,zipfile,hashlib
  from pathlib import Path
  from kicad_fusion.roundtrip.readback import inspect
  with tempfile.TemporaryDirectory() as d:
   folder=Path(d)/'p';folder.mkdir();files={'b.kicad_pcb':BOARD.encode(),'p.kicad_pro':b'{}','s.kicad_sch':b'(kicad_sch (uuid "a"))'}
   manifest=dict(project='p.kicad_pro',board='b.kicad_pcb',schematic='s.kicad_sch',source_id='fixture',fusion_board_sha256='a',fusion_schematic_sha256='b',identity=dict(kicad10_live_update_paths=True,root_uuid_included=False),files={k:hashlib.sha256(v).hexdigest() for k,v in files.items()});files['project-manifest.json']=json.dumps(manifest).encode();archive=Path(d)/'p.zip'
   with zipfile.ZipFile(archive,'w') as z:
    for n,v in files.items():z.writestr('p/'+n,v);(folder/n).write_bytes(v)
   (folder/'custom.rules').write_text('new rule');r,*_=inspect(archive,folder);self.assertEqual(r['findings'][0]['kind'],'project_file');self.assertFalse(r['findings'][0]['supported'])

if __name__=='__main__':unittest.main()

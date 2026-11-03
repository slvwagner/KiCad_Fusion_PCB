import unittest,json
from tests import test_exchange_workflow as fixture
from kicad_fusion.roundtrip.routing_bundle import build,documents,verify_pad_projection
class RoutingBundleTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ExchangeTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def test_current_tracks_exported_and_original_preserved(self):
        old=self.f.source.read_bytes();self.f.edit(fixture.BOARD.replace('width 0.2','width 0.4'))
        output=self.f.root/'bundle.f3z';report=build(self.f.source,self.f.saved/'design.kicad_pcb',json.loads(self.f.policy.read_bytes()),output)
        self.assertEqual(documents(output)['brd'].find('drawing/board/signals/signal/wire').get('width'),'0.4')
        self.assertEqual(report['counts']['tracks'],1);self.assertEqual(old,self.f.source.read_bytes())
        self.assertFalse(report['manufacturing_approved'])
    def test_different_placement_refused(self):
        self.f.edit(fixture.BOARD.replace('(at 100 100)','(at 103 100)'))
        with self.assertRaises(ValueError):build(self.f.source,self.f.saved/'design.kicad_pcb',json.loads(self.f.policy.read_bytes()),self.f.root/'out.f3z')
    def test_pad_edit_rejected_by_forward_check(self):
        self.assertTrue(verify_pad_projection(fixture.BOARD,fixture.BOARD)['passed'])
        with self.assertRaises(ValueError):verify_pad_projection(fixture.BOARD,fixture.BOARD.replace('pad "1"','pad "2"'))

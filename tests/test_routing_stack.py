"""Layers and ground are read from the board; tournament settings from the profile."""

import tempfile
import unittest
from pathlib import Path

from kicad_fusion.autoroute import pns, stack, tournament
from kicad_fusion.review import snapshot

BOARD = '''(kicad_pcb (version 20240108)
\t(layers
\t\t(0 "F.Cu" signal)
\t\t(4 "In1.Cu" signal "GND plane")
\t\t(6 "In2.Cu" power)
\t\t(8 "In3.Cu" signal)
\t\t(2 "B.Cu" signal)
\t\t(9 "F.Adhes" user "F.Adhesive")
\t)
\t(setup)
\t(zone
\t\t(net "RET")
\t\t(layer "In1.Cu")
\t)
\t(zone
\t\t(net "RET")
\t\t(layer "B.Cu")
\t)
\t(zone
\t\t(net "VBUS")
\t\t(layer "In2.Cu")
\t)
\t(zone
\t\t(net "")
\t\t(layer "F.Cu")
\t\t(keepout (tracks not_allowed))
\t)
)
'''


class StackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.board = Path(tmp.name) / 'b.kicad_pcb'
        self.board.write_text(BOARD, encoding='utf-8')

    def test_copper_layers_come_from_the_board_in_stack_order(self):
        self.assertEqual(stack.copper_layers(self.board), ['F.Cu', 'In1.Cu', 'In2.Cu', 'In3.Cu', 'B.Cu'])

    def test_a_through_hole_pad_reaches_every_layer(self):
        layers = stack.copper_layers(self.board)
        self.assertEqual(stack.pad_layers(['*.Cu', '*.Mask'], layers), layers)
        self.assertEqual(stack.pad_layers(['B.Cu', 'B.Mask'], layers), ['B.Cu'])

    def test_ground_is_the_profile_or_the_most_poured_net_never_a_name(self):
        self.assertEqual(stack.poured_nets(self.board), ['RET', 'VBUS'])   # keepout ignored
        self.assertEqual(stack.ground_nets({}, self.board), ['RET', 'VBUS'])
        self.assertEqual(stack.ground_nets({'ground_nets': ['VBUS']}, self.board), ['VBUS'])

    def test_the_native_router_layer_order_follows_board_and_profile(self):
        try:
            self.assertEqual(pns._use_layers(self.board, {}),
                             ['F.Cu', 'In1.Cu', 'In2.Cu', 'In3.Cu', 'B.Cu'])
            self.assertEqual(pns._use_layers(self.board, {'layer_order': ['bottom', 'GND plane']})[:2],
                             ['B.Cu', 'In1.Cu'])
        finally:
            pns._CONTEXT['layers'] = ['B.Cu', 'F.Cu']

    def test_common_layer_names_are_top_bottom_and_the_boards_own(self):
        self.assertEqual(stack.layer_names(self.board),
                         {'F.Cu': 'top', 'In1.Cu': 'GND plane', 'In2.Cu': 'In2.Cu',
                          'In3.Cu': 'In3.Cu', 'B.Cu': 'bottom'})
        with self.assertRaises(ValueError):
            stack.resolve_layer('inner 1', self.board)      # no invented standard

    def test_snapshot_can_show_the_whole_stack_or_named_layers(self):
        self.assertEqual(snapshot._layer_list(self.board, 'all')[-1], 'Edge.Cuts')
        self.assertIn('In2.Cu', snapshot._layer_list(self.board, 'all'))
        self.assertEqual(snapshot._layer_list(self.board, 'In1.Cu'), ('In1.Cu', 'Edge.Cuts'))


class TournamentSettingsTests(unittest.TestCase):
    def test_directions_strategy_only_when_the_profile_names_directions(self):
        self.assertNotIn('chain-directions', tournament._strategies({}))
        self.assertIn('chain-directions', tournament._strategies(
            {'autoroute_settings': {'layers': {'bottom': 'horizontal'}}}))

    def test_budgets_come_from_the_profile(self):
        self.assertEqual(tournament._budget({}, 'max_variants'), tournament.WIDE['max_variants'])
        self.assertEqual(tournament._budget({'search': {'max_variants': 7}}, 'max_variants'), 7)

    def test_ranking_puts_completion_before_copper_quality(self):
        done = {'opens': 0, 'non_silk': 0, 'detours': 9, 'loops': 0, 'excess_mm': 500, 'vias': 30}
        pretty = {'opens': 2, 'non_silk': 0, 'detours': 0, 'loops': 0, 'excess_mm': 10, 'vias': 5}
        self.assertLess(tournament.rank_key(done), tournament.rank_key(pretty))


if __name__ == '__main__':
    unittest.main()

"""A router trial that never reached the board is a tooling failure, not a finding."""

import unittest

from kicad_fusion.autoroute import pns


class ToolingFailureTests(unittest.TestCase):
    def test_load_errors_are_tooling(self):
        for reason in ('Project load failed', 'Terminal not found', 'Matching project is required',
                       None):
            self.assertTrue(pns.tooling_failure({'exit': 2, 'failure': reason}), reason)

    def test_guard_refusals_are_routing_outcomes(self):
        for reason in ('PNS attempted to alter a protected net',
                       'PNS attempted to alter a locked item',
                       'Grouped-track edits are outside this prototype\'s scope'):
            self.assertFalse(pns.tooling_failure({'exit': 2, 'failure': reason}), reason)

    def test_router_results_are_never_tooling(self):
        self.assertFalse(pns.tooling_failure({'exit': 0}))
        self.assertFalse(pns.tooling_failure({'exit': 3, 'failure': 'Project load failed'}))


if __name__ == '__main__':
    unittest.main()

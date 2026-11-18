"""The native router's WSL precondition is checked and named (ledger RO-3)."""

import unittest
from unittest import mock

from kicad_fusion.autoroute import AutorouteError, pns


class WslPreconditionTests(unittest.TestCase):
    def setUp(self):
        pns._WSL_CHECKED.clear()
        self.addCleanup(pns._WSL_CHECKED.clear)

    def test_no_wsl_is_a_named_tooling_failure(self):
        with mock.patch.object(pns.shutil, 'which', return_value=None):
            with self.assertRaisesRegex(AutorouteError, 'needs WSL'):
                pns.require_wsl('Ubuntu-24.04')

    def test_a_missing_distribution_is_named(self):
        listing = mock.Mock(stdout='Debian\r\n'.encode('utf-16-le'))
        with mock.patch.object(pns.shutil, 'which', return_value='wsl.exe'), \
                mock.patch.object(pns.subprocess, 'run', return_value=listing):
            with self.assertRaisesRegex(AutorouteError, "'Ubuntu-24.04'.*Debian"):
                pns.require_wsl('Ubuntu-24.04')

    def test_an_installed_distribution_passes_once(self):
        listing = mock.Mock(stdout='Ubuntu-24.04\r\n'.encode('utf-16-le'))
        with mock.patch.object(pns.shutil, 'which', return_value='wsl.exe'), \
                mock.patch.object(pns.subprocess, 'run', return_value=listing) as run:
            pns.require_wsl('Ubuntu-24.04')
            pns.require_wsl('Ubuntu-24.04')
        self.assertEqual(run.call_count, 1)


if __name__ == '__main__':
    unittest.main()

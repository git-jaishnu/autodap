"""Unit tests for the simulated ARM ADIv5 Debug Port."""

from __future__ import annotations

import unittest

from simulator.access_port import MemoryAccessPort
from simulator.debug_port import (
    CDBGPWRUPACK,
    CDBGPWRUPREQ,
    CSYSPWRUPACK,
    CSYSPWRUPREQ,
    DP_ABORT,
    DP_CTRL_STAT,
    DP_DPIDR,
    DP_RDBUFF,
    DP_SELECT,
    STKERRCLR,
    STICKYERR,
    DebugPort,
)
from simulator.profiles import get_profile
from simulator.target import SimulatedTarget


class TestDebugPort(unittest.TestCase):
    def setUp(self) -> None:
        profile = get_profile("stm32f103")
        self.target = SimulatedTarget(profile)
        self.ap0 = MemoryAccessPort(self.target, idr=profile.ap_idr)
        self.dp = DebugPort(dpidr=profile.dpidr, ap0=self.ap0)

    def test_dpidr_read(self) -> None:
        self.assertEqual(self.dp.read_dp(DP_DPIDR), 0x1BA01477)

    def test_power_up_acknowledgement(self) -> None:
        self.dp.write_dp(DP_CTRL_STAT, CDBGPWRUPREQ | CSYSPWRUPREQ)
        ctrl = self.dp.read_dp(DP_CTRL_STAT)
        self.assertTrue(ctrl & CDBGPWRUPACK)
        self.assertTrue(ctrl & CSYSPWRUPACK)

    def test_ap_access_before_powerup_sets_stickyerr(self) -> None:
        self.dp.write_dp(DP_SELECT, 0x000000F0)  # AP0, bank 0xF
        val = self.dp.read_ap(0x0C)  # IDR
        self.assertEqual(val, 0)
        self.assertTrue(self.dp.read_dp(DP_CTRL_STAT) & STICKYERR)

        # Clear via ABORT
        self.dp.write_dp(DP_ABORT, STKERRCLR)
        self.assertFalse(self.dp.read_dp(DP_CTRL_STAT) & STICKYERR)

    def test_select_and_ap_idr_plus_rdbuff(self) -> None:
        self.dp.write_dp(DP_CTRL_STAT, CDBGPWRUPREQ | CSYSPWRUPREQ)
        self.dp.write_dp(DP_SELECT, 0x000000F0)  # AP0 bank 0xF
        idr = self.dp.read_ap(0x0C)
        self.assertEqual(idr, 0x14770011)
        self.assertEqual(self.dp.read_dp(DP_RDBUFF), 0x14770011)

        # Non-existent AP1 returns 0
        self.dp.write_dp(DP_SELECT, 0x010000F0)
        self.assertEqual(self.dp.read_ap(0x0C), 0x00000000)


if __name__ == "__main__":
    unittest.main()

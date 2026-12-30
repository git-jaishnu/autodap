"""Unit tests for the simulated ARM ADIv5 MEM-AP and Cortex-M target state."""

from __future__ import annotations

import unittest

from simulator.access_port import (
    AP_REG_BASE,
    AP_REG_CSW,
    AP_REG_DRW,
    AP_REG_IDR,
    AP_REG_TAR,
    CSW_ADDRINC_SINGLE,
    CSW_SIZE_16,
    CSW_SIZE_32,
    MemoryAccessPort,
)
from simulator.profiles import get_profile
from simulator.target import (
    ADDR_CPUID,
    ADDR_DCRDR,
    ADDR_DCRSR,
    ADDR_DHCSR,
    DCRSR_REGWNR,
    DHCSR_C_DEBUGEN,
    DHCSR_C_HALT,
    DHCSR_DBGKEY,
    DHCSR_S_HALT,
    SimulatedTarget,
)


class TestAccessPortAndTarget(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = get_profile("stm32f411")
        self.target = SimulatedTarget(self.profile)
        self.ap = MemoryAccessPort(self.target, idr=self.profile.ap_idr)

    def test_identification_registers(self) -> None:
        self.assertEqual(self.ap.read_reg(0xF, AP_REG_IDR), 0x24770011)
        self.assertEqual(self.ap.read_reg(0xF, AP_REG_BASE), 0xE00FF003)

    def test_tar_auto_increment_read_write_sram(self) -> None:
        self.ap.write_reg(0x0, AP_REG_CSW, 0x23000000 | CSW_ADDRINC_SINGLE | CSW_SIZE_32)
        self.ap.write_reg(0x0, AP_REG_TAR, 0x20000100)
        self.ap.write_reg(0x0, AP_REG_DRW, 0x11223344)
        self.ap.write_reg(0x0, AP_REG_DRW, 0x55667788)
        self.assertEqual(self.ap.read_reg(0x0, AP_REG_TAR), 0x20000108)

        self.ap.write_reg(0x0, AP_REG_TAR, 0x20000100)
        self.assertEqual(self.ap.read_reg(0x0, AP_REG_DRW), 0x11223344)
        self.assertEqual(self.ap.read_reg(0x0, AP_REG_DRW), 0x55667788)

    def test_16bit_flash_size_read(self) -> None:
        self.ap.write_reg(0x0, AP_REG_CSW, 0x23000000 | CSW_SIZE_16)
        self.ap.write_reg(0x0, AP_REG_TAR, self.profile.flash_size_addr)
        raw = self.ap.read_reg(0x0, AP_REG_DRW)
        shift = (self.profile.flash_size_addr & 0x02) * 8
        self.assertEqual((raw >> shift) & 0xFFFF, 512)

    def test_cpuid_and_dbgmcu_idcode(self) -> None:
        self.ap.write_reg(0x0, AP_REG_CSW, 0x23000000 | CSW_SIZE_32)
        self.ap.write_reg(0x0, AP_REG_TAR, ADDR_CPUID)
        self.assertEqual(self.ap.read_reg(0x0, AP_REG_DRW), 0x410FC241)

        self.ap.write_reg(0x0, AP_REG_TAR, 0xE0042000)
        self.assertEqual(self.ap.read_reg(0x0, AP_REG_DRW), 0x10006431)

    def test_halt_resume_and_core_registers(self) -> None:
        # Halt
        self.target.write_u32(ADDR_DHCSR, DHCSR_DBGKEY | DHCSR_C_DEBUGEN | DHCSR_C_HALT)
        self.assertTrue(self.target.read_u32(ADDR_DHCSR) & DHCSR_S_HALT)

        # Read PC (regsel 15)
        self.target.write_u32(ADDR_DCRSR, 15)
        self.assertEqual(self.target.read_u32(ADDR_DCRDR), 0x08000100)

        # Write R0 (regsel 0) and read back
        self.target.write_u32(ADDR_DCRDR, 0x13579BDF)
        self.target.write_u32(ADDR_DCRSR, DCRSR_REGWNR | 0)
        self.target.write_u32(ADDR_DCRDR, 0)
        self.target.write_u32(ADDR_DCRSR, 0)
        self.assertEqual(self.target.read_u32(ADDR_DCRDR), 0x13579BDF)

        # Resume
        self.target.write_u32(ADDR_DHCSR, DHCSR_DBGKEY | DHCSR_C_DEBUGEN)
        self.assertFalse(self.target.read_u32(ADDR_DHCSR) & DHCSR_S_HALT)


if __name__ == "__main__":
    unittest.main()

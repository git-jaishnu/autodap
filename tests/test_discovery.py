"""Unit tests for hardware fingerprint decoding and MCU candidate identification."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from autodap.discovery import AccessPortInfo, HardwareFingerprint
from autodap.identify import (
    HardwareDescription,
    decode_ap_idr,
    decode_cpuid,
    decode_dpidr,
    identify_hardware,
)


class TestIdentify(unittest.TestCase):
    def test_decode_dpidr_and_ap_idr(self) -> None:
        dp = decode_dpidr(0x1BA01477)
        self.assertEqual(dp["designer_name"], "ARM Ltd")
        self.assertEqual(dp["version"], "DPv1")
        self.assertEqual(dp["revision"], 1)

        self.assertIn("AHB3-AP", decode_ap_idr(0x14770011))
        self.assertIn("MEM-AP", decode_ap_idr(0x24770011))

    def test_distinguish_cortex_m3_and_m4f(self) -> None:
        m3 = decode_cpuid(0x411FC231, mvfr0=0)
        self.assertEqual(m3["core"], "Cortex-M3")
        self.assertEqual(m3["architecture"], "ARMv7-M")
        self.assertEqual(m3["revision"], "r1p1")
        self.assertFalse(m3["has_fpu"])

        m4 = decode_cpuid(0x410FC241, mvfr0=0x10110021)
        self.assertEqual(m4["core"], "Cortex-M4F")
        self.assertEqual(m4["architecture"], "ARMv7E-M")
        self.assertEqual(m4["revision"], "r0p1")
        self.assertTrue(m4["has_fpu"])

    def test_stm32f103_identification_reports_ambiguity(self) -> None:
        fp = HardwareFingerprint(
            target_name="unknown.cpu",
            dpidr=0x1BA01477,
            ap_idr=0x14770011,
            ap_base=0xE00FF003,
            cpuid=0x411FC231,
            dbgmcu_idcode=0x10036410,
            flash_size_addr=0x1FFFF7E0,
            flash_size_kb=64,
            access_ports=[AccessPortInfo(index=0, idr=0x14770011, base=0xE00FF003)],
        )
        desc = identify_hardware(fp)
        self.assertEqual(desc.core, "Cortex-M3")
        self.assertEqual(desc.vendor, "STMicroelectronics")
        self.assertEqual(desc.device_id_hex, "0x410")
        self.assertEqual(desc.flash_size_kb, 64)
        self.assertIn("STM32F103C8", desc.candidates)
        self.assertTrue(desc.ambiguous)
        self.assertEqual(desc.confidence, "MEDIUM-HIGH")
        self.assertEqual(desc.openocd_target_type, "cortex_m")

    def test_stm32f411_identification(self) -> None:
        fp = HardwareFingerprint(
            target_name="unknown.cpu",
            dpidr=0x2BA01477,
            ap_idr=0x24770011,
            ap_base=0xE00FF003,
            cpuid=0x410FC241,
            mvfr0=0x10110021,
            dbgmcu_idcode=0x10006431,
            flash_size_addr=0x1FFF7A22,
            flash_size_kb=512,
            access_ports=[AccessPortInfo(index=0, idr=0x24770011, base=0xE00FF003)],
        )
        desc = identify_hardware(fp)
        self.assertEqual(desc.core, "Cortex-M4F")
        self.assertEqual(desc.device_id_hex, "0x431")
        self.assertIn("STM32F411CE", desc.candidates)
        self.assertTrue(desc.ambiguous)
        self.assertEqual(desc.suggested_chip_name, "stm32f411x")

    def test_core_only_fallback_is_low_confidence(self) -> None:
        fp = HardwareFingerprint(
            target_name="unknown.cpu",
            dpidr=0x1BA01477,
            ap_idr=0x14770011,
            ap_base=0xE00FF003,
            cpuid=0x411FC231,
            dbgmcu_idcode=None,
        )
        desc = identify_hardware(fp)
        self.assertEqual(desc.confidence, "LOW")
        self.assertTrue(desc.ambiguous)
        self.assertEqual(desc.vendor, "Unknown")

    def test_json_yaml_roundtrip(self) -> None:
        fp = HardwareFingerprint(
            target_name="unknown.cpu",
            dpidr=0x1BA01477,
            ap_idr=0x14770011,
            ap_base=0xE00FF003,
            cpuid=0x411FC231,
        )
        desc = identify_hardware(fp)
        with tempfile.TemporaryDirectory() as tmp:
            jpath = Path(tmp) / "hw.json"
            ypath = Path(tmp) / "hw.yaml"
            desc.save(jpath)
            desc.save(ypath)
            self.assertEqual(json.loads(jpath.read_text())["core"], "Cortex-M3")
            self.assertEqual(HardwareDescription.load(jpath).core, "Cortex-M3")
            self.assertEqual(HardwareDescription.load(ypath).core, "Cortex-M3")


if __name__ == "__main__":
    unittest.main()

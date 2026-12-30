"""Unit tests for deterministic config generation, AI backend status, and validator."""

from __future__ import annotations

import unittest

from autodap.ai_backend import get_ai_backend
from autodap.discovery import HardwareFingerprint
from autodap.generator import render_openocd_config
from autodap.identify import identify_hardware
from autodap.validator import (
    validate_hardware_description,
    validate_openocd_config_text,
)


class TestGeneratorAndValidator(unittest.TestCase):
    def _sample_desc(self, dbgmcu: int = 0x10036410):
        fp = HardwareFingerprint(
            target_name="unknown.cpu",
            dpidr=0x1BA01477,
            ap_idr=0x14770011,
            ap_base=0xE00FF003,
            cpuid=0x411FC231,
            dbgmcu_idcode=dbgmcu,
            flash_size_addr=0x1FFFF7E0,
            flash_size_kb=64,
        )
        return identify_hardware(fp)

    def test_generated_config_is_valid_and_no_mcu_source(self) -> None:
        desc = self._sample_desc()
        desc_res = validate_hardware_description(desc)
        self.assertTrue(desc_res.ok, desc_res.errors)

        cfg = render_openocd_config(desc, dap_port=4441, gdb_port=3333, telnet_port=4444, tcl_port=6666)
        cfg_res = validate_openocd_config_text(cfg)
        self.assertTrue(cfg_res.ok, cfg_res.errors)
        non_comment = [
            line.strip()
            for line in cfg.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        self.assertFalse(any(line.startswith("source ") for line in non_comment))
        self.assertFalse(any(line.startswith("flash ") for line in non_comment))
        self.assertIn("bindto 127.0.0.1", cfg)
        self.assertIn("target create stm32f10x.cpu cortex_m -dap stm32f10x.dap", cfg)

    def test_validator_rejects_dangerous_tcl(self) -> None:
        bad_cfg = "\n".join(
            [
                "adapter driver cmsis-dap",
                "transport select swd",
                "target create bad.cpu cortex_m -dap bad.dap",
                "bindto 127.0.0.1",
                "source [find target/stm32f1x.cfg]",
            ]
        )
        res = validate_openocd_config_text(bad_cfg)
        self.assertFalse(res.ok)
        self.assertTrue(any("forbidden" in e for e in res.errors))

    def test_validator_rejects_non_localhost_bindto(self) -> None:
        bad_cfg = "\n".join(
            [
                "adapter driver cmsis-dap",
                "transport select swd",
                "target create ok.cpu cortex_m -dap ok.dap",
                "bindto 0.0.0.0",
            ]
        )
        res = validate_openocd_config_text(bad_cfg)
        self.assertFalse(res.ok)
        self.assertTrue(any("non-localhost" in e for e in res.errors))

    def test_validator_rejects_flash_erase_command(self) -> None:
        bad_cfg = "\n".join(
            [
                "adapter driver cmsis-dap",
                "transport select swd",
                "target create ok.cpu cortex_m -dap ok.dap",
                "bindto 127.0.0.1",
                "flash erase_sector 0 0 last",
            ]
        )
        res = validate_openocd_config_text(bad_cfg)
        self.assertFalse(res.ok)

    def test_generator_refuses_non_localhost_host(self) -> None:
        desc = self._sample_desc()
        with self.assertRaises(ValueError):
            render_openocd_config(desc, dap_host="0.0.0.0")

    def test_ai_backend_honestly_unavailable(self) -> None:
        backend = get_ai_backend()
        status = backend.status()
        self.assertFalse(status.available)
        self.assertFalse(status.tested)
        with self.assertRaises(RuntimeError):
            backend.propose_description(
                HardwareFingerprint(
                    target_name="unknown.cpu",
                    dpidr=0x1BA01477,
                    ap_idr=0x14770011,
                    ap_base=0xE00FF003,
                    cpuid=0x411FC231,
                )
            )


if __name__ == "__main__":
    unittest.main()

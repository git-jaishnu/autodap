"""End-to-end integration tests using the REAL OpenOCD executable and virtual probe."""

from __future__ import annotations

import socket
import tempfile
import unittest
from pathlib import Path

from autodap.discovery import discover_target
from autodap.generator import write_openocd_config
from autodap.identify import identify_hardware
from autodap.openocd import DEFAULT_OPENOCD_BIN, OpenOCDProcess
from autodap.rpc import OpenOCDRPCClient
from autodap.validator import validate_hardware_description, validate_openocd_config_file
from simulator.probe import VirtualCMSISProbe

BOOTSTRAP_CFG = Path("/home/jaishnu/autodap/configs/bootstrap.cfg")


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@unittest.skipUnless(DEFAULT_OPENOCD_BIN.exists(), "OpenOCD executable not installed")
class TestRealOpenOCDIntegration(unittest.TestCase):
    def _run_full_pipeline(
        self,
        sim_target: str,
        expected_dpidr: int,
        expected_cpuid: int,
        expected_core: str,
        expected_dev_id: str,
        expected_candidate: str,
        expected_flash_kb: int,
    ) -> None:
        dap_port = _find_free_port()
        gdb_port = _find_free_port()
        telnet_port = _find_free_port()
        tcl_port = _find_free_port()

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            generated_cfg = tmp_dir / f"{sim_target}.cfg"
            desc_json = tmp_dir / f"{sim_target}.json"

            with VirtualCMSISProbe(target_name=sim_target, port=dap_port) as probe:
                # Phase 1: generic bootstrap discovery
                with OpenOCDProcess(
                    BOOTSTRAP_CFG,
                    log_path=tmp_dir / "bootstrap.log",
                    dap_port=dap_port,
                    gdb_port=gdb_port,
                    telnet_port=telnet_port,
                    tcl_port=tcl_port,
                ):
                    with OpenOCDRPCClient(port=tcl_port, timeout=5.0) as rpc:
                        fp = discover_target(rpc)
                        self.assertEqual(fp.dpidr, expected_dpidr)
                        self.assertEqual(fp.cpuid, expected_cpuid)
                        self.assertEqual(fp.flash_size_kb, expected_flash_kb)
                        self.assertGreaterEqual(len(fp.access_ports), 1)

                        # Verify GDB server is initialized
                        with socket.create_connection(("127.0.0.1", gdb_port), timeout=1.0):
                            pass

                # Phase 2: identify, generate, validate
                desc = identify_hardware(fp, mode="simulation")
                self.assertEqual(desc.core, expected_core)
                self.assertEqual(desc.device_id_hex, expected_dev_id)
                self.assertIn(expected_candidate, desc.candidates)
                self.assertTrue(validate_hardware_description(desc).ok)

                desc.save(desc_json)
                write_openocd_config(
                    desc,
                    generated_cfg,
                    dap_port=dap_port,
                    gdb_port=gdb_port,
                    telnet_port=telnet_port,
                    tcl_port=tcl_port,
                )
                cfg_val = validate_openocd_config_file(generated_cfg)
                self.assertTrue(cfg_val.ok, cfg_val.errors)

                # Phase 3: restart real OpenOCD using the GENERATED config & validate debugging
                with OpenOCDProcess(
                    generated_cfg,
                    log_path=tmp_dir / "generated.log",
                    tcl_port=tcl_port,
                ):
                    with OpenOCDRPCClient(port=tcl_port, timeout=5.0) as rpc:
                        self.assertTrue(rpc.current_target().startswith(desc.suggested_chip_name))

                        # SRAM read
                        words = rpc.read_memory_words(0x20000000, 4)
                        self.assertEqual(words, [0xDEADBEEF, 0x12345678, 0xCAFEBABE, 0xA5A55A5A])

                        # CPU halt
                        rpc.halt()
                        self.assertEqual(rpc.target_state(), "halted")

                        # Core register read
                        self.assertEqual(rpc.read_reg("pc"), 0x08000100)
                        self.assertEqual(rpc.read_reg("r0"), 0x00000001)

                        # CPU resume
                        rpc.resume()
                        self.assertEqual(rpc.target_state(), "running")

                        # GDB server active
                        with socket.create_connection(("127.0.0.1", gdb_port), timeout=1.0):
                            pass

                self.assertGreater(probe.packet_count, 50)

    def test_stm32f103_end_to_end(self) -> None:
        self._run_full_pipeline(
            sim_target="stm32f103",
            expected_dpidr=0x1BA01477,
            expected_cpuid=0x411FC231,
            expected_core="Cortex-M3",
            expected_dev_id="0x410",
            expected_candidate="STM32F103C8",
            expected_flash_kb=64,
        )

    def test_stm32f411_end_to_end(self) -> None:
        self._run_full_pipeline(
            sim_target="stm32f411",
            expected_dpidr=0x2BA01477,
            expected_cpuid=0x410FC241,
            expected_core="Cortex-M4F",
            expected_dev_id="0x431",
            expected_candidate="STM32F411CE",
            expected_flash_kb=512,
        )


if __name__ == "__main__":
    unittest.main()

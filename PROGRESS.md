# AutoDAP — Progress Log

## Final Status Summary (POC v0.1.0)

| Milestone | Status | Verification |
|---|---|---|
| 1. Environment Verification & Source Inspection | DONE | Verified WSL2, `.venv`, OpenOCD `0.12.0+dev` (`BUILD_CMSIS_DAP_TCP=1`), `cmsis_dap_tcp.c`, `cmsis_dap.c`, `tcl_server.c` |
| 2. Virtual CMSIS-DAP Probe (`simulator/protocol.py`, `probe.py`) | DONE | Matches `"DAP\0"` 8-byte TCP header; partial reads, timeouts, packet logging, localhost-only, no target metadata leakage |
| 3. Simulated ARM ADIv5 Hardware (`debug_port.py`, `access_port.py`, `target.py`, `profiles/`) | DONE | DP, MEM-AP, CoreSight ROM table, SCB/CoreDebug, DWT/FPB, halt/resume/step, core regs; `stm32f103` (M3) & `stm32f411` (M4F) profiles |
| 4. Real OpenOCD Integration (`configs/bootstrap.cfg`) | DONE | Zero warnings/errors; real OpenOCD examines Cortex-M3 r1p1 & Cortex-M4 r0p1, reads SRAM, halts/resumes, reads regs, starts GDB server |
| 5. OpenOCD Tcl RPC Client & Process Manager (`rpc.py`, `openocd.py`) | DONE | `0x1A` framing, timeout/error handling, owns & cleanly stops only spawned PID |
| 6. Automatic Discovery & Identification (`discovery.py`, `identify.py`) | DONE | Decodes DPIDR, AP IDR, CPUID, MVFR0, DBGMCU_IDCODE, F_SIZE; confidence + ambiguity reported; JSON/YAML export |
| 7. Config Generator, AI Interface & Validator (`generator.py`, `ai_backend.py`, `validator.py`) | DONE | Deterministic renderer, allowlist/safety validator, honest `unavailable` AI backend interface |
| 8. Rich CLI, Demo & Documentation (`main.py`, `README.md`, `docs/*`) | DONE | Both `demo` targets + `validate` verified; zero orphan OpenOCD processes; full GitHub + X docs |

## Key Technical Findings & Decisions

1. **CMSIS-DAP TCP header** (`src/jtag/drivers/cmsis_dap_tcp.c`):
   - Little-endian `<IHBB`: `signature=0x00504144 ("DAP\0")`, `length`, `packet_type (0x01=REQ, 0x02=RESP)`, `reserved=0`.
   - Previous experiment bytes `44 41 50 00 02 00 01 00 00 f0` = `CMD_DAP_INFO(INFO_ID_CAPS)`.
2. **Posted AP reads** (`src/jtag/drivers/cmsis_dap.c`):
   - OpenOCD's `cmsis_dap_swd_read_process()` shifts AP and `DP_RDBUFF` reads through a static `last_read` variable. Virtual probe therefore returns **unposted (actual)** AP read values, matching real CMSIS-DAP probe firmware.
3. **Modern OpenOCD syntax**:
   - Updated `configs/bootstrap.cfg` and `generator.py` to use `-tap`, `gdb port`, `telnet port`, `tcl port`, eliminating all 4 deprecation warnings.
4. **No target shortcut leakage**:
   - `simulator/probe.py` returns empty strings for `TD_VEND`, `TD_NAME`, `TB_VEND`, `TB_NAME`.
   - `autodap/` has zero imports from `simulator/`.
5. **DPIDR query command**:
   - Verified via live OpenOCD that the DAP subcommand is `<dap> dpreg 0x00` (not `<dap> dpidr`).
6. **AI backend honesty**:
   - `autodap/ai_backend.py` exposes `HardwareDescriptionAIBackend` for future LLM-assisted structured description generation and explicitly reports `unavailable` in POC v0.1.0. No fake AI responses and no raw AI-generated Tcl.

## Test Results (Actual)

Command:
```bash
/home/jaishnu/autodap/.venv/bin/python -m unittest discover -s tests -v
```
Result: **Ran 32 tests in 2.902s — OK** (0 failures, 0 errors).

Test modules:
- `tests/test_protocol.py` (9 tests)
- `tests/test_debug_port.py` (4 tests)
- `tests/test_access_port.py` (5 tests)
- `tests/test_discovery.py` (6 tests)
- `tests/test_generator.py` (6 tests)
- `tests/test_integration.py` (2 full end-to-end real OpenOCD tests: `stm32f103`, `stm32f411`)

## Live Demo Results (Actual)

- `python main.py demo --target stm32f103`: **PASS** (160 CMSIS-DAP packets exchanged; `Cortex-M3 r1p1`, `DEV_ID=0x410`, `64 KB`, `MEDIUM-HIGH` ambiguous; all 6 debug checks PASS)
- `python main.py demo --target stm32f411`: **PASS** (162 CMSIS-DAP packets exchanged; `Cortex-M4F r0p1`, `DEV_ID=0x431`, `512 KB`, `MEDIUM-HIGH` ambiguous; all 6 debug checks PASS)
- `python main.py validate --config generated/stm32f103.cfg --description generated/stm32f103.json`: **PASS**
- Orphan process check (`pgrep -a openocd`): **No orphan openocd processes**

## Continuation Guide for Future Agents

1. Next recommended milestone: test `python main.py discover --tcl-port 6666` against a **real physical CMSIS-DAP probe** connected to an STM32F103 or STM32F411 board (see `docs/hardware-testing.md`).
2. Add more documented vendor IDs (e.g., RP2040, nRF52, STM32F407) to `STM32_DEVICE_DB` / generalize into YAML DB files.
3. Implement a real opt-in provider adapter inside `autodap/ai_backend.py` that returns structured JSON validated through `validate_hardware_description()`.
4. Explore read-only CoreSight ROM table component enumeration (DWT, FPB, ITM, TPIU, ETM).

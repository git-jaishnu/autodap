# AutoDAP — Architecture & Implementation Plan

## Vision

Reduce dependence on manually maintained MCU-specific OpenOCD configuration files by interrogating an unknown target through standardized debug protocols (CMSIS-DAP → SWD → ARM ADIv5 → CoreSight/MCU ID registers), generating a structured hardware description, rendering and validating a target OpenOCD configuration, and confirming a working debug session.

## POC Architecture

```
AutoDAP Python CLI (Rich)
        │
Discovery / Identification / Generation / Validation
        │
OpenOCD Tcl RPC Client (TCP 127.0.0.1:6666, 0x1A-terminated)
        │
Real OpenOCD Executable (/home/jaishnu/openocd/src/openocd)
        │
CMSIS-DAP TCP Backend (127.0.0.1:4441, 8-byte "DAP\0" header)
        │
Virtual CMSIS-DAP Probe (simulator/probe.py, simulator/protocol.py)
        │
Simulated ARM ADIv5 Debug Port (simulator/debug_port.py)
        │
Simulated AHB Memory Access Port (simulator/access_port.py)
        │
Simulated MCU Memory, CoreSight/SCB & Target Profile (simulator/target.py)
```

## Protocol Specifications (Verified from OpenOCD Source)

### CMSIS-DAP TCP Framing (`src/jtag/drivers/cmsis_dap_tcp.c`)
- Little-endian 8-byte header prepended to every CMSIS-DAP packet:
  - Bytes `0..3`: `signature = 0x00504144` (`"DAP\0"` → `44 41 50 00`)
  - Bytes `4..5`: `length` (`uint16_t`, payload byte count, excluding header)
  - Byte `6`: `packet_type` (`0x01` = Request, `0x02` = Response)
  - Byte `7`: `reserved` (`0x00`)
- Max payload size: `1024` bytes (`CMSIS_DAP_PACKET_SIZE`).

### OpenOCD Tcl RPC Framing (`src/server/tcl_server.c`)
- UTF-8 command bytes terminated by `0x1A` (Ctrl-Z).
- UTF-8 response bytes terminated by `0x1A`.
- Optional async notifications terminated by `\r\n\x1a`.

## Milestones

1. **Environment Verification & Source Inspection**
   - Verify WSL2, Python venv, OpenOCD binary (`BUILD_CMSIS_DAP_TCP=1`), previous virtual probe.
   - Read `cmsis_dap_tcp.c`, `cmsis_dap.c`, `tcl_server.c`, `server.c`.
   - Create `AGENTS.md`, `PLAN.md`, `PROGRESS.md`.

2. **Virtual CMSIS-DAP Probe** (`simulator/protocol.py`, `simulator/probe.py`)
   - TCP framing with partial-read handling, timeouts, packet logging, graceful shutdown, localhost binding.
   - Commands: `DAP_Info`, `DAP_LED`, `DAP_Connect`, `DAP_Disconnect`, `DAP_TransferConfigure`, `DAP_Transfer`, `DAP_TransferBlock`, `DAP_WriteABORT`, `DAP_Delay`, `DAP_ResetTarget`, `DAP_SWJ_Pins`, `DAP_SWJ_Clock`, `DAP_SWJ_Sequence`, `DAP_SWD_Configure`, `DAP_SWD_Sequence`.
   - Unit tests (`tests/test_protocol.py`).

3. **Simulated ARM ADIv5 Debug Hardware** (`simulator/debug_port.py`, `simulator/access_port.py`, `simulator/target.py`, `simulator/profiles/`)
   - DP: `DPIDR`, `ABORT`, `CTRL/STAT` (power-up req/ack), `SELECT`, `RDBUFF`.
   - MEM-AP: `CSW` (size, addr-inc), `TAR`, `DRW` (read/write, auto-increment), `BD0..BD3`, `CFG`, `BASE`, `IDR`.
   - CoreSight / Cortex-M registers: `CPUID` (`0xE000ED00`), `AIRCR` (`0xE000ED0C`), `DHCSR` (`0xE000EDF0`), `DCRSR` (`0xE000EDF4`), `DCRDR` (`0xE000EDF8`), `DEMCR` (`0xE000EDFC`), `MVFR0/1` (for M4 FPU detection), `CPACR` (`0xE000ED88`), ROM table / CoreSight CIDR/PIDR if needed.
   - SRAM at `0x20000000`, CPU halt/resume/step state, core registers `r0..r15`, `xPSR`, `MSP`, `PSP`, `CONTROL`/`FAULTMASK`/`BASEPRI`/`PRIMASK`.
   - Target profiles: `stm32f103` (Cortex-M3, `DBGMCU_IDCODE` at `0xE0042000` = `0x10036410`), `stm32f411` (Cortex-M4, `DBGMCU_IDCODE` at `0xE0042000` = `0x10006431`).
   - Unit tests (`tests/test_debug_port.py`, `tests/test_access_port.py`).

4. **Real OpenOCD Integration** (`configs/bootstrap.cfg`)
   - Configure `cmsis-dap backend tcp`, `cmsis-dap tcp host 127.0.0.1`, `cmsis-dap tcp port 4441`, `bindto 127.0.0.1`.
   - Verify SWD connect, DPIDR, power-up, AP examination, Cortex-M examine, CPUID, SRAM read, halt/resume, register read, GDB server startup.
   - Integration tests (`tests/test_integration.py`).

5. **OpenOCD Tcl RPC Client & Process Manager** (`autodap/rpc.py`, `autodap/openocd.py`)
   - Connect, send `\x1a`-framed commands, read complete responses, memory read helpers, timeout/error handling.
   - Process manager: launch, readiness wait, log capture, startup error detection, clean shutdown of owned PID only.

6. **Automatic MCU Discovery & Identification** (`autodap/discovery.py`, `autodap/identify.py`)
   - Interrogate target strictly via OpenOCD RPC (DPIDR, CPUID, AP IDR, DBGMCU_IDCODE, flash size register, MVFR0).
   - Decode ARM core/architecture (distinguish Cortex-M3 vs Cortex-M4).
   - Confidence-scored candidate matching from a small documented database.
   - Structured JSON/YAML hardware description output.
   - Unit tests (`tests/test_discovery.py`).

7. **Configuration Generator & Validator** (`autodap/generator.py`, `autodap/ai_backend.py`, `autodap/validator.py`)
   - Deterministic template renderer from validated structured hardware description (no flash config, localhost bound, no MCU-specific script sourcing).
   - Extensible AI backend interface (reports unavailable if no credentials; never fabricates AI output; never executes raw AI Tcl).
   - Validator: schema checks, allowlist of OpenOCD commands, localhost check, forbidden command check, numeric range checks, live OpenOCD re-launch validation.
   - Unit tests (`tests/test_generator.py`).

8. **CLI, Demonstration & Documentation** (`main.py`, `README.md`, `docs/*.md`)
   - Rich CLI: `demo --target stm32f103|stm32f411`, `discover`, `generate`, `validate`.
   - Honest labeling of simulation / real OpenOCD / deterministic / AI status.
   - Complete docs: `architecture.md`, `protocol.md`, `limitations.md`, `hardware-testing.md`, `roadmap.md`, `x-post.md`.
   - End-to-end verification & cleanup.

# AutoDAP Architecture

## Core Design Rule: Strict Separation of Concerns

```
autodap/     (host-side framework — knows NOTHING about simulator/)
simulator/   (replaces physical CMSIS-DAP probe + target silicon)
configs/     (generic bootstrap OpenOCD config only)
generated/   (discovered JSON/YAML + rendered & validated .cfg outputs)
logs/        (runtime packet & OpenOCD logs; gitignored)
```

`autodap/discovery.py` and `autodap/identify.py` never import from `simulator/`. Furthermore, `simulator/probe.py` deliberately returns empty strings for `DAP_Info` target/board fields (`TD_VEND`, `TD_NAME`, `TB_VEND`, `TB_NAME`). The only path for target information to reach discovery is real SWD/ADIv5 register reads mediated by the real OpenOCD binary.

## Module Responsibilities

### `simulator/`
- `protocol.py`: OpenOCD CMSIS-DAP TCP 8-byte header codec, command/ACK constants, partial-read frame receiver (`recv_frame`).
- `debug_port.py`: SW-DP model (`DPIDR`, `ABORT`, `CTRL/STAT` power-up handshake, `SELECT`, `RDBUFF`, sticky error semantics).
- `access_port.py`: AHB3 MEM-AP model (`CSW`, `TAR`, `DRW`, `BD0..3`, `CFG`, `BASE`, `IDR`, 8/16/32-bit sizing, 1 KiB-wrapped auto-increment).
- `target.py`: Thread-safe Cortex-M memory space (SRAM, minimal flash vector stub, SCB, CoreDebug, DWT, FPB, CoreSight ROM table, vendor ID & flash size registers) and CPU halt/resume/step/core register state.
- `probe.py`: Localhost-only multi-threaded TCP server dispatching CMSIS-DAP commands and logging packets.
- `profiles/`: `TargetProfile` definitions (`stm32f103`, `stm32f411`) with documented ID registers and clearly labeled synthetic SRAM/core state.

### `autodap/`
- `rpc.py`: Synchronous client for OpenOCD's `0x1A`-delimited Tcl RPC interface with timeout handling and async notification skipping.
- `openocd.py`: Subprocess manager owning exactly one OpenOCD PID — starts, waits for Tcl RPC readiness, captures logs, and shuts down cleanly (`shutdown` RPC → `terminate` → `kill` fallback).
- `discovery.py`: Queries DPIDR, enumerates APs `0..3`, reads `CPUID`, `MVFR0/1`, CoreSight ROM table `CIDR`/`PIDR`, probes `DBGMCU_IDCODE` (`0xE0042000`), and reads family-appropriate 16-bit flash size registers.
- `identify.py`: Decodes ARM bitfields, distinguishes Cortex-M3 vs Cortex-M4F, consults a small documented STM32 DB, calculates confidence (`LOW` / `MEDIUM` / `MEDIUM-HIGH`), flags ambiguity explicitly, and exports JSON/YAML `HardwareDescription`.
- `generator.py`: Deterministic OpenOCD `.cfg` renderer from validated structured fields. Emits modern non-deprecated directives (`-tap`, `gdb port`, `telnet port`, `tcl port`), binds `127.0.0.1`, omits flash programming.
- `validator.py`: Validates both structured `HardwareDescription` fields and rendered `.cfg` text against strict command allowlists, forbidden keyword lists, Tcl metacharacter rejection, and localhost binding checks.
- `ai_backend.py`: Extensible abstract interface for future LLM-assisted datasheet interpretation. Reports `available=False` when unconfigured; never fakes output or executes raw LLM Tcl.

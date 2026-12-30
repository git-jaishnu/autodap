# X Showcase & Terminal Demo Guide

## Concise Launch Post

> I've been exploring how embedded debuggers identify and communicate with MCUs.
>
> Today I built **AutoDAP v0.1.0**, an experimental POC that connects **real OpenOCD** to a virtual CMSIS-DAP v2 TCP probe + simulated ARM ADIv5 hardware (Cortex-M3 / Cortex-M4F), discovers the unknown target over Tcl RPC, generates & validates a clean OpenOCD config automatically, restarts OpenOCD, and verifies halt/resume/regs/SRAM.
>
> No pre-written MCU cfg. No fake mocks — real OpenOCD binary talking raw `"DAP\0"` TCP frames.
>
> Next up: testing on real STM32F103 & STM32F411 silicon.

## Longer Engineering Thread / Post

1. Traditional OpenOCD workflows rely on hand-maintained chip scripts (`stm32f1x.cfg`, `stm32f4x.cfg`), even though CMSIS-DAP, SWD, ADIv5, and CoreSight are standardized.
2. With no physical board on my desk today, I read OpenOCD's `cmsis_dap_tcp.c`, `cmsis_dap.c`, and `tcl_server.c` to implement a minimal virtual CMSIS-DAP v2 TCP probe in Python (`127.0.0.1`).
   - Exact 8-byte LE `"DAP\0"` header framing + partial TCP read handling.
   - Fun catch from OpenOCD source: `cmsis_dap.c` re-emulates SWD posted AP reads on the host side via `last_read`, so the virtual probe returns unposted AP values just like real probe firmware.
3. Behind the probe sits a minimal ARM ADIv5 Debug Port + AHB3 MEM-AP + Cortex-M3 / M4F target state (no hidden metadata leakage — `DAP_Info` target strings are empty).
4. AutoDAP boots **real OpenOCD** (`0.12.0+dev`) with a generic `cortex_m` bootstrap, reads `DPIDR`, `AP IDR`, `CPUID`, `MVFR0`, `DBGMCU_IDCODE`, and flash size over `0x1A`-delimited Tcl RPC, explicitly reports part ambiguity (e.g. `STM32F411CE` vs `STM32F411RE`), renders a deterministic allowlist-validated `.cfg`, restarts OpenOCD, and validates halt / resume / register read / SRAM read / GDB server.
5. 32/32 automated unit + real-OpenOCD integration tests passing. Flash drivers and AI-assisted datasheet parsing are intentionally out of scope for v0.1.0.

## Recording a 20–40 Second Terminal Demo

1. Resize terminal to ~90×36 with clean dark theme and readable monospace font.
2. Run:
   ```bash
   cd /home/jaishnu/autodap && source .venv/bin/activate
   clear
   python main.py demo --target stm32f103
   ```
3. Pause 2–3 seconds on the completed `Debug Validation` table, then run:
   ```bash
   python main.py demo --target stm32f411
   ```
4. Optionally display the generated config:
   ```bash
   cat generated/stm32f411.cfg
   ```

## Suggested Screenshots
1. Rich terminal output for `stm32f411` showing `Cortex-M4F r0p1`, `Device ID 0x431`, `Ambiguous: Yes`, and all 6 `PASS` checks.
2. Side-by-side comparison of `stm32f103` (`Cortex-M3`, `0x1ba01477`, `64 KB`) vs `stm32f411` (`Cortex-M4F`, `0x2ba01477`, `512 KB`).
3. Clean generated `generated/stm32f411.cfg` showing zero MCU-specific script sourcing and localhost-only binding.

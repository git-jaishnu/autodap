# AutoDAP — Persistent Agent Instructions

This repository implements **AutoDAP**, an experimental proof of concept for autonomous embedded debugging: discovering unknown ARM Cortex-M debug hardware through a real OpenOCD instance connected to a virtual CMSIS-DAP TCP probe and simulated ADIv5 target hardware, then generating and validating OpenOCD target configurations.

## Environment

- **Host OS**: Windows with WSL2 Ubuntu 22.04.5 LTS
- **Project path (Linux)**: `/home/jaishnu/autodap`
- **Project path (Windows)**: `\\wsl.localhost\Ubuntu-22.04\home\jaishnu\autodap`
- **Python venv**: `/home/jaishnu/autodap/.venv` (Python 3.10.12; `rich`, `PyYAML`)
- **OpenOCD binary**: `/home/jaishnu/openocd/src/openocd` (`0.12.0+dev-03000-g3afb6b912`, `BUILD_CMSIS_DAP_TCP=1`)
- **OpenOCD scripts**: `/home/jaishnu/openocd/tcl`
- **Command execution**: Run all Python, pytest/unittest, OpenOCD, and git commands inside WSL via:
  ```powershell
  wsl.exe -d Ubuntu-22.04 -- bash -lc "cd /home/jaishnu/autodap && <command>"
  ```

## Architecture Boundaries (Strict)

1. **No shortcut leakage**: Target profile metadata (`name`, `part_number`, `flash_size`, etc.) stays inside `simulator/`. The discovery engine (`autodap/discovery.py`) and identifier (`autodap/identify.py`) MUST infer target identity strictly from observable debug transactions over OpenOCD Tcl RPC.
2. **Real OpenOCD**: Always use `/home/jaishnu/openocd/src/openocd` in integration tests and the main simulation demo. Do not source existing MCU-specific OpenOCD target scripts (e.g., `stm32f1x.cfg`, `stm32f4x.cfg`).
3. **No arbitrary AI Tcl execution**: AI-assisted mode produces structured hardware descriptions only; Tcl configs are rendered deterministically from validated fields.
4. **Honesty**: Never fake AI responses, never claim tests passed without running them, clearly label simulated registers and mock fallback paths.
5. **Localhost only**: Bind virtual probe TCP server, OpenOCD gdb/telnet/tcl servers to `127.0.0.1`.

## Safety Restrictions

- Do NOT modify `/home/jaishnu/openocd`.
- Do NOT modify `/home/jaishnu/universal-debug`.
- Keep all project edits inside `/home/jaishnu/autodap`.
- Do NOT install system packages or use `sudo` without approval.
- Do NOT expose API credentials or commit `.env`.
- Do NOT perform flash erase/program operations.
- Do NOT leave background OpenOCD or simulator processes running.
- Do NOT push/publish to git remotes without approval.

## Code Style & Testing

- Keep code modular, readable, and well-typed (Python 3.10 standard library + `rich` + `PyYAML`).
- Run unit and integration tests via:
  ```bash
  /home/jaishnu/autodap/.venv/bin/python -m unittest discover -s tests -v
  ```
- Update `PROGRESS.md` after every milestone with real command outputs and status.

# AutoDAP — Autonomous Embedded Debugging Framework

> **Experimental Proof of Concept (v0.1.0)** — Simulation-based foundation for automatic target discovery, hardware fingerprinting, and validated OpenOCD configuration generation.

AutoDAP explores how embedded debuggers can reduce dependence on manually maintained MCU-specific target scripts. Instead of pointing OpenOCD at a pre-written `stm32f1x.cfg` or `stm32f4x.cfg`, AutoDAP connects the **real OpenOCD executable** to an unknown target through a generic `cortex_m` bootstrap, interrogates standardized ARM ADIv5 / CoreSight / vendor ID registers over Tcl RPC, decodes a structured hardware description, deterministically generates and validates a clean OpenOCD configuration, restarts OpenOCD with it, and verifies live debug operations.

> **Honest Scope:** Today's POC uses **simulated ARM debug hardware** over a **virtual CMSIS-DAP v2 TCP probe**. Physical hardware, AI-assisted datasheet parsing, and flash programming drivers are **not** implemented or validated yet.

---

## Problem Statement & Motivation

Although physical and debug transport protocols such as **CMSIS-DAP**, **SWD**, and **ARM ADIv5** are standardized, real debugging tools like OpenOCD still depend heavily on hand-maintained chip-specific scripts for identification, memory maps, reset sequences, and flash programming. When working with a new, undocumented, or clone MCU, engineers often spend hours piecing together target configs from reference manuals.

AutoDAP investigates a modular pipeline that:
1. Connects to an unknown target using only an architecture-level bootstrap.
2. Reads observable debug hardware registers (without hidden simulator shortcuts).
3. Reports processor architecture, core, confidence, and **explicit ambiguity** when multiple parts share a silicon ID.
4. Produces a structured JSON/YAML hardware description.
5. Renders a minimal, validated OpenOCD config deterministically (leaving room for future AI-assisted structured description generation — never executing raw AI-generated Tcl).

## Architecture

```mermaid
flowchart TD
    CLI["AutoDAP Python CLI (Rich)"] --> DISC["Discovery & Identification<br/>(autodap/discovery.py, identify.py)"]
    DISC --> GEN["Deterministic Generator & Validator<br/>(autodap/generator.py, validator.py)"]
    GEN --> AI["Optional AI Backend Interface<br/>(autodap/ai_backend.py — unavailable in POC)"]
    DISC --> RPC["OpenOCD Tcl RPC Client<br/>(127.0.0.1, 0x1A-delimited)"]
    GEN --> MGR["OpenOCD Process Manager<br/>(autodap/openocd.py)"]
    MGR --> OCD["Real OpenOCD Executable<br/>(0.12.0+dev, cmsis-dap tcp backend)"]
    RPC --> OCD
    OCD -->|"CMSIS-DAP TCP (8-byte DAP\\0 header)"| PROBE["Virtual CMSIS-DAP Probe<br/>(simulator/probe.py, protocol.py)"]
    PROBE --> DP["Simulated ARM ADIv5 Debug Port<br/>(simulator/debug_port.py)"]
    DP --> AP["Simulated AHB3 MEM-AP<br/>(simulator/access_port.py)"]
    AP --> TGT["Simulated Cortex-M Core & Memory<br/>(STM32F103 / STM32F411 profiles)"]
```

## Protocol Stack Overview

| Layer | Role in AutoDAP |
|---|---|
| **CMSIS-DAP v2 (TCP)** | Packetized probe protocol between real OpenOCD (`cmsis_dap_tcp.c`) and the virtual probe using an 8-byte little-endian `"DAP\0"` header. |
| **SWD** | Two-wire ARM serial debug transport used to queue DP and AP register transfers. |
| **ARM ADIv5** | Standardized Debug Port (`DPIDR`, `CTRL/STAT`, `SELECT`, `RDBUFF`, `ABORT`) and Memory Access Port (`CSW`, `TAR`, `DRW`, `BD0..3`, `CFG`, `BASE`, `IDR`). |
| **CoreSight & SCB** | Standard ROM table, `CPUID` (`0xE000ED00`), `MVFR0/1`, `DHCSR`/`DCRSR`/`DCRDR`/`DEMCR` registers enabling generic Cortex-M examination and core control. |
| **OpenOCD Tcl RPC** | `0x1A` (Ctrl-Z) delimited local TCP protocol used by AutoDAP to interrogate the target and verify debug operations. |

See [docs/protocol.md](docs/protocol.md) for exact byte layouts verified directly against OpenOCD's C source.

## What AutoDAP Implements vs. Existing Tools

| Capability | Existing Tools (OpenOCD) | AutoDAP v0.1.0 POC |
|---|---|---|
| CMSIS-DAP TCP backend & SWD stack | Provided by OpenOCD | Reused unmodified (real binary) |
| Generic `cortex_m` target driver | Provided by OpenOCD | Reused unmodified |
| Virtual CMSIS-DAP TCP probe + ADIv5 sim | Not built into OpenOCD | Implemented in `simulator/` |
| Automated discovery over Tcl RPC | Manual commands | Automated (`autodap/discovery.py`) |
| Confidence-aware MCU identification | Manual cfg selection | Small STM32 ID DB with explicit ambiguity reporting |
| Structured HW description + safe cfg renderer | Hand-written `.cfg` files | Deterministic JSON/YAML → allowlist-validated `.cfg` |
| Optional AI-assisted description interface | None | Extensible stub (`unavailable` without creds; no raw Tcl) |

## Installation

All execution in the POC environment runs inside WSL2 Ubuntu 22.04 with Python 3.10+ and an OpenOCD binary built with `BUILD_CMSIS_DAP_TCP=1`.

```bash
cd /home/jaishnu/autodap
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Demo & CLI Commands

```bash
# Full end-to-end simulation demo (real OpenOCD + virtual probe)
python main.py demo --target stm32f103
python main.py demo --target stm32f411

# Standalone subcommands
python main.py discover --tcl-port 6666 --output generated/discovered.json
python main.py generate --input generated/stm32f103.json --output generated/target.cfg
python main.py validate --config generated/stm32f103.cfg --description generated/stm32f103.json

# Automated unit + real OpenOCD integration test suite
python -m unittest discover -s tests -v
```

## Actual Demonstration Output (`stm32f411`)

```text
╭──────────────────────────────────────────────────────────────────────────────╮
│                                                                              │
│  AutoDAP v0.1.0                                                              │
│  Autonomous Embedded Debugging Framework                                     │
│                                                                              │
│  Mode         : SIMULATION (real OpenOCD + virtual CMSIS-DAP probe)          │
│  OpenOCD      : REAL executable                                              │
│  Hardware     : SIMULATED ARM ADIv5 / Cortex-M (physical HW untested)        │
│  Generation   : DETERMINISTIC template                                       │
│  AI Backend   : UNAVAILABLE (deterministic mode)                             │
│                                                                              │
╰──────────────────────────────────────────────────────────────────────────────╯
[OK] Virtual CMSIS-DAP probe started on 127.0.0.1:52729
[OK] Real OpenOCD connected via generic bootstrap (Tcl RPC :40353)
[OK] Generic unknown.cpu examined over SWD (no MCU-specific cfg)

                   Hardware Fingerprint
 DPIDR             0x2ba01477 (DPv1, ARM Ltd)
 AP[0]             0x24770011 (ARM Ltd MEM-AP AHB3-AP r2)
 CPUID             0x410fc241
 Architecture      ARMv7E-M
 Core              Cortex-M4F r0p1
 Vendor            STMicroelectronics
 Family            STM32F411xC/E
 Device ID         0x431 (Rev 0x1000)
 Flash Size        512 KB
 Candidates        STM32F411CE, STM32F411RE
 Confidence        MEDIUM-HIGH
 Ambiguous         Yes — multiple parts share silicon ID
[WARN] Matched STMicroelectronics DBGMCU_IDCODE DEV_ID=0x431, core=Cortex-M4,
and flash size=512 KB. Package/pinout variants share identical silicon IDs.

[OK] Hardware description saved: generated/stm32f411.json / .yaml
[OK] Target configuration generated: generated/stm32f411.cfg
[OK] Generated configuration passed allowlist & safety validation
[OK] Real OpenOCD restarted with stm32f411.cfg

                     Debug Validation (Real OpenOCD)
┏━━━━━━━━━━━━━━━┳━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Check         ┃ Status   ┃ Observed Detail                             ┃
┡━━━━━━━━━━━━━━━╇━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ Target init   │ PASS     │ stm32f411x.cpu                              │
│ CPU halt      │ PASS     │ halted                                      │
│ Register read │ PASS     │ pc=0x08000100, r0=0x00000001                │
│ SRAM read     │ PASS     │ 0xdeadbeef 0x12345678 0xcafebabe 0xa5a55a5a │
│ CPU resume    │ PASS     │ running                                     │
│ GDB server    │ PASS     │ 127.0.0.1:40431                             │
└───────────────┴──────────┴─────────────────────────────────────────────┘

CMSIS-DAP packets exchanged: 162 | Logs: logs/demo_stm32f411_*.log
Cleanup complete — probe and OpenOCD processes stopped cleanly.

Simulation demonstration completed.
```

## Test Results

Executed with `/home/jaishnu/autodap/.venv/bin/python -m unittest discover -s tests -v`:

- **32 tests run — 32 passed, 0 failed** (2.902s)
- Covers: CMSIS-DAP TCP framing & partial reads, metadata isolation, DP power-up/sticky errors, MEM-AP auto-increment/16-bit reads, target halt/resume/core registers, fingerprint decoding, ambiguity reporting, JSON/YAML round-trip, deterministic generator & safety validator, AI backend unavailability, and **both** end-to-end real OpenOCD integration tests (`stm32f103` and `stm32f411`).

## Documentation Index

- [docs/architecture.md](docs/architecture.md) — Module boundaries & design decisions
- [docs/protocol.md](docs/protocol.md) — CMSIS-DAP TCP & Tcl RPC specs from OpenOCD source
- [docs/limitations.md](docs/limitations.md) — Current POC boundaries & known gaps
- [docs/hardware-testing.md](docs/hardware-testing.md) — How to swap in a physical CMSIS-DAP probe
- [docs/roadmap.md](docs/roadmap.md) — Long-term development roadmap
- [docs/x-post.md](docs/x-post.md) — Technical launch post & terminal recording guide

## Attribution & Licensing

- **OpenOCD** (`GPL-2.0-or-later`) is invoked strictly as an external executable and was inspected read-only for wire protocol compatibility. No OpenOCD C source files or target `.cfg` scripts are copied into this repository.
- Register definitions reference publicly documented **ARM ADIv5.2**, **ARMv7-M Architecture Reference Manual**, **ST RM0008**, and **ST RM0383**.
- Python dependencies: `rich` (MIT) and `PyYAML` (MIT).

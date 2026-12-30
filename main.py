#!/usr/bin/env python3
"""AutoDAP — Autonomous Embedded Debugging Framework CLI.

Provides an end-to-end simulation demonstration using the real OpenOCD binary
connected to a virtual CMSIS-DAP TCP probe and simulated ARM ADIv5 targets,
plus standalone `discover`, `generate`, and `validate` commands.
"""

from __future__ import annotations

import argparse
import socket
import sys
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from autodap import __version__
from autodap.ai_backend import get_ai_backend
from autodap.discovery import discover_target
from autodap.generator import write_openocd_config
from autodap.identify import HardwareDescription, identify_hardware
from autodap.openocd import DEFAULT_OPENOCD_BIN, OpenOCDProcess
from autodap.rpc import DEFAULT_TCL_PORT, OpenOCDRPCClient
from autodap.validator import (
    validate_hardware_description,
    validate_openocd_config_file,
)
from simulator.probe import VirtualCMSISProbe
from simulator.profiles import list_profiles

PROJECT_ROOT = Path(__file__).resolve().parent
BOOTSTRAP_CFG = PROJECT_ROOT / "configs" / "bootstrap.cfg"
GENERATED_DIR = PROJECT_ROOT / "generated"
LOGS_DIR = PROJECT_ROOT / "logs"

console = Console()


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _print_banner(mode_label: str) -> None:
    ai_status = get_ai_backend().status()
    ai_text = "AVAILABLE" if ai_status.available else "UNAVAILABLE (deterministic mode)"

    header = Text()
    header.append(f"AutoDAP v{__version__}\n", style="bold cyan")
    header.append("Autonomous Embedded Debugging Framework\n\n", style="white")
    header.append("Mode         : ", style="dim")
    header.append(f"{mode_label}\n", style="bold yellow")
    header.append("OpenOCD      : ", style="dim")
    header.append("REAL executable\n", style="bold green")
    header.append("Hardware     : ", style="dim")
    header.append("SIMULATED ARM ADIv5 / Cortex-M (physical HW untested)\n", style="yellow")
    header.append("Generation   : ", style="dim")
    header.append("DETERMINISTIC template\n", style="bold green")
    header.append("AI Backend   : ", style="dim")
    header.append(ai_text, style="dim")

    console.print(Panel(header, border_style="cyan", padding=(1, 2)))


def _print_fingerprint(desc: HardwareDescription) -> None:
    raw = desc.raw_fingerprint
    tbl = Table(title="Hardware Fingerprint", show_header=False, border_style="blue", box=None)
    tbl.add_column("Field", style="bold white", width=16)
    tbl.add_column("Value", style="cyan")

    tbl.add_row("DPIDR", f"{raw.get('dpidr_hex')} ({desc.dp_version}, {desc.dp_designer})")
    tbl.add_row("AP[0]", f"{raw.get('ap_idr_hex')} ({desc.ap_summary})")
    tbl.add_row("CPUID", f"{raw.get('cpuid_hex')}")
    tbl.add_row("Architecture", desc.architecture)
    tbl.add_row("Core", f"{desc.core} {desc.core_revision}")
    tbl.add_row("Vendor", desc.vendor)
    tbl.add_row("Family", desc.family)
    if desc.device_id_hex:
        tbl.add_row("Device ID", f"{desc.device_id_hex} (Rev {desc.device_rev_hex})")
    else:
        tbl.add_row("Device ID", "Not detected")
    tbl.add_row(
        "Flash Size",
        f"{desc.flash_size_kb} KB" if desc.flash_size_kb is not None else "Unknown",
    )
    tbl.add_row("Candidates", ", ".join(desc.candidates))
    conf_style = "green" if desc.confidence == "MEDIUM-HIGH" else "yellow"
    tbl.add_row("Confidence", Text(desc.confidence, style=conf_style))
    tbl.add_row("Ambiguous", "Yes — multiple parts share silicon ID" if desc.ambiguous else "No")
    console.print()
    console.print(tbl)


def _ok(msg: str) -> None:
    console.print(f"[bold green][OK][/bold green] {msg}")


def _warn(msg: str) -> None:
    console.print(f"[bold yellow][WARN][/bold yellow] {msg}")


def _fail(msg: str) -> None:
    console.print(f"[bold red][FAIL][/bold red] {msg}")


def cmd_demo(args: argparse.Namespace) -> int:
    _print_banner("SIMULATION (real OpenOCD + virtual CMSIS-DAP probe)")

    if not DEFAULT_OPENOCD_BIN.exists():
        _fail(f"OpenOCD executable not found at {DEFAULT_OPENOCD_BIN}")
        return 1

    sim_target = args.target
    dap_port = _find_free_port()
    gdb_port = _find_free_port()
    telnet_port = _find_free_port()
    tcl_port = _find_free_port()

    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    probe_log = LOGS_DIR / f"demo_{sim_target}_probe.log"
    boot_log = LOGS_DIR / f"demo_{sim_target}_bootstrap_openocd.log"
    gen_log = LOGS_DIR / f"demo_{sim_target}_generated_openocd.log"
    desc_json = GENERATED_DIR / f"{sim_target}.json"
    desc_yaml = GENERATED_DIR / f"{sim_target}.yaml"
    gen_cfg = GENERATED_DIR / f"{sim_target}.cfg"

    try:
        with VirtualCMSISProbe(
            target_name=sim_target,
            port=dap_port,
            log_path=probe_log,
        ) as probe:
            _ok(f"Virtual CMSIS-DAP probe started on 127.0.0.1:{dap_port}")

            # Step 1: Boot real OpenOCD with generic bootstrap configuration
            with OpenOCDProcess(
                BOOTSTRAP_CFG,
                log_path=boot_log,
                dap_port=dap_port,
                gdb_port=gdb_port,
                telnet_port=telnet_port,
                tcl_port=tcl_port,
            ):
                _ok(f"Real OpenOCD connected via generic bootstrap (Tcl RPC :{tcl_port})")
                with OpenOCDRPCClient(port=tcl_port, timeout=5.0) as rpc:
                    fp = discover_target(rpc)
                _ok(f"Generic {fp.target_name} examined over SWD (no MCU-specific cfg)")

            # Step 2: Decode hardware fingerprint and identify candidate MCU
            desc = identify_hardware(fp, mode="simulation")
            _print_fingerprint(desc)
            if desc.ambiguous:
                _warn(desc.confidence_reason)

            # Step 3: Validate structured hardware description & save JSON/YAML
            desc_val = validate_hardware_description(desc)
            if not desc_val.ok:
                for err in desc_val.errors:
                    _fail(f"Description validation: {err}")
                return 1
            desc.save(desc_json)
            desc.save(desc_yaml)
            console.print()
            _ok(f"Hardware description saved: {desc_json.relative_to(PROJECT_ROOT)} / .yaml")

            # Step 4: Deterministic config generation
            write_openocd_config(
                desc,
                gen_cfg,
                dap_port=dap_port,
                gdb_port=gdb_port,
                telnet_port=telnet_port,
                tcl_port=tcl_port,
                generation_mode="deterministic",
            )
            _ok(f"Target configuration generated: {gen_cfg.relative_to(PROJECT_ROOT)}")

            # Step 5: Static config validation
            cfg_val = validate_openocd_config_file(gen_cfg)
            if not cfg_val.ok:
                for err in cfg_val.errors:
                    _fail(f"Config validation: {err}")
                return 1
            _ok("Generated configuration passed allowlist & safety validation")

            # Step 6: Restart real OpenOCD using the GENERATED config and validate debug ops
            debug_results: list[tuple[str, bool, str]] = []
            with OpenOCDProcess(
                gen_cfg,
                log_path=gen_log,
                tcl_port=tcl_port,
            ):
                _ok(f"Real OpenOCD restarted with {gen_cfg.name}")
                with OpenOCDRPCClient(port=tcl_port, timeout=5.0) as rpc:
                    active_target = rpc.current_target()
                    debug_results.append(
                        ("Target init", active_target.startswith(desc.suggested_chip_name), active_target)
                    )

                    # CPU halt
                    rpc.halt()
                    halted_state = rpc.target_state()
                    debug_results.append(("CPU halt", halted_state == "halted", halted_state))

                    # Register read
                    pc_val = rpc.read_reg("pc")
                    r0_val = rpc.read_reg("r0")
                    debug_results.append(
                        ("Register read", pc_val != 0, f"pc=0x{pc_val:08x}, r0=0x{r0_val:08x}")
                    )

                    # SRAM read
                    sram_words = rpc.read_memory_words(0x20000000, 4)
                    sram_hex = " ".join(f"0x{w:08x}" for w in sram_words)
                    debug_results.append(
                        ("SRAM read", len(sram_words) == 4 and any(sram_words), sram_hex)
                    )

                    # CPU resume
                    rpc.resume()
                    resumed_state = rpc.target_state()
                    debug_results.append(("CPU resume", resumed_state == "running", resumed_state))

                    # GDB server listening
                    gdb_ok = False
                    try:
                        with socket.create_connection(("127.0.0.1", gdb_port), timeout=1.0):
                            gdb_ok = True
                    except OSError:
                        gdb_ok = False
                    debug_results.append(
                        ("GDB server", gdb_ok, f"127.0.0.1:{gdb_port}")
                    )

            packet_total = probe.packet_count

        # Display debug validation results
        val_tbl = Table(title="Debug Validation (Real OpenOCD)", border_style="green")
        val_tbl.add_column("Check", style="bold white")
        val_tbl.add_column("Status", width=8)
        val_tbl.add_column("Observed Detail", style="dim")
        all_passed = True
        for name, passed, detail in debug_results:
            all_passed = all_passed and passed
            status_cell = "[bold green]PASS[/bold green]" if passed else "[bold red]FAIL[/bold red]"
            val_tbl.add_row(name, status_cell, detail)
        console.print()
        console.print(val_tbl)

        console.print(
            f"\n[dim]CMSIS-DAP packets exchanged: {packet_total} | "
            f"Logs: logs/demo_{sim_target}_*.log[/dim]"
        )
        console.print(
            "[dim]Cleanup complete — probe and OpenOCD processes stopped cleanly.[/dim]"
        )

        if all_passed:
            console.print("\n[bold green]Simulation demonstration completed.[/bold green]")
            return 0
        console.print("\n[bold red]One or more debug validation checks failed.[/bold red]")
        return 1

    except Exception as exc:
        _fail(f"Demo failed: {exc}")
        return 1


def cmd_discover(args: argparse.Namespace) -> int:
    _print_banner("LIVE DISCOVERY (existing OpenOCD Tcl RPC)")
    try:
        with OpenOCDRPCClient(host="127.0.0.1", port=args.tcl_port, timeout=5.0) as rpc:
            fp = discover_target(rpc)
        desc = identify_hardware(fp, mode="rpc-attached")
        _print_fingerprint(desc)
        out = Path(args.output)
        desc.save(out)
        _ok(f"Saved hardware description to {out}")
        return 0
    except Exception as exc:
        _fail(f"Discovery failed: {exc}")
        return 1


def cmd_generate(args: argparse.Namespace) -> int:
    _print_banner("DETERMINISTIC CONFIG GENERATION")
    try:
        desc = HardwareDescription.load(args.input)
        val = validate_hardware_description(desc)
        if not val.ok:
            for err in val.errors:
                _fail(err)
            return 1
        out = write_openocd_config(
            desc,
            args.output,
            dap_backend=args.dap_backend,
            dap_host="127.0.0.1",
            dap_port=args.dap_port,
            gdb_port=args.gdb_port,
            telnet_port=args.telnet_port,
            tcl_port=args.tcl_port,
            generation_mode="deterministic",
        )
        _ok(f"Generated OpenOCD config: {out}")
        return 0
    except Exception as exc:
        _fail(f"Generation failed: {exc}")
        return 1


def cmd_validate(args: argparse.Namespace) -> int:
    _print_banner("CONFIGURATION VALIDATION")
    ok = True
    if args.description:
        desc = HardwareDescription.load(args.description)
        dres = validate_hardware_description(desc)
        if dres.ok:
            _ok(f"Hardware description valid: {args.description}")
        else:
            ok = False
            for err in dres.errors:
                _fail(err)
        for warn in dres.warnings:
            _warn(warn)

    cres = validate_openocd_config_file(args.config)
    if cres.ok:
        _ok(f"OpenOCD config valid: {args.config}")
        for chk in cres.checks:
            console.print(f"  [green]✓[/green] {chk}")
    else:
        ok = False
        for err in cres.errors:
            _fail(err)
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="autodap",
        description="AutoDAP — Autonomous Embedded Debugging Framework (POC)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_demo = sub.add_parser("demo", help="Run full simulation POC demo with real OpenOCD")
    p_demo.add_argument(
        "--target",
        default="stm32f103",
        choices=list_profiles(),
        help="Simulated MCU profile (internal to simulator; hidden from discovery)",
    )
    p_demo.set_defaults(func=cmd_demo)

    p_disc = sub.add_parser("discover", help="Discover target via an already-running OpenOCD")
    p_disc.add_argument("--tcl-port", type=int, default=DEFAULT_TCL_PORT)
    p_disc.add_argument("--output", default=str(GENERATED_DIR / "discovered.json"))
    p_disc.set_defaults(func=cmd_discover)

    p_gen = sub.add_parser("generate", help="Generate OpenOCD config from hardware description")
    p_gen.add_argument("--input", default=str(GENERATED_DIR / "stm32f103.json"))
    p_gen.add_argument("--output", default=str(GENERATED_DIR / "target.cfg"))
    p_gen.add_argument("--dap-backend", choices=["tcp", "auto"], default="tcp")
    p_gen.add_argument("--dap-port", type=int, default=4441)
    p_gen.add_argument("--gdb-port", type=int, default=3333)
    p_gen.add_argument("--telnet-port", type=int, default=4444)
    p_gen.add_argument("--tcl-port", type=int, default=DEFAULT_TCL_PORT)
    p_gen.set_defaults(func=cmd_generate)

    p_val = sub.add_parser("validate", help="Validate generated config and hardware description")
    p_val.add_argument("--config", default=str(GENERATED_DIR / "stm32f103.cfg"))
    p_val.add_argument("--description", default=str(GENERATED_DIR / "stm32f103.json"))
    p_val.set_defaults(func=cmd_validate)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

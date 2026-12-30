"""Deterministic OpenOCD configuration renderer.

Renders OpenOCD target configs exclusively from validated structured
`HardwareDescription` fields — never copies/sources MCU-specific OpenOCD
scripts and never emits unvalidated LLM-generated Tcl.
"""

from __future__ import annotations

import re
from pathlib import Path

from .identify import HardwareDescription

CHIP_NAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{1,31}$")


def render_openocd_config(
    desc: HardwareDescription,
    *,
    dap_backend: str = "tcp",
    dap_host: str = "127.0.0.1",
    dap_port: int = 4441,
    gdb_port: int = 3333,
    telnet_port: int = 4444,
    tcl_port: int = 6666,
    generation_mode: str = "deterministic",
) -> str:
    """Render a minimal, localhost-bound, architecture-level OpenOCD config."""
    chip = desc.suggested_chip_name
    if not CHIP_NAME_RE.match(chip):
        raise ValueError(f"Invalid chip name identifier: '{chip}'")
    if desc.openocd_target_type != "cortex_m":
        raise ValueError(
            f"Unsupported OpenOCD target type for POC: '{desc.openocd_target_type}'"
        )
    if desc.transport != "swd":
        raise ValueError(f"Unsupported transport for POC: '{desc.transport}'")
    if dap_backend not in ("tcp", "auto"):
        raise ValueError(f"Unsupported CMSIS-DAP backend: '{dap_backend}'")
    if dap_backend == "tcp" and dap_host not in ("127.0.0.1", "localhost"):
        raise ValueError(f"Refusing non-localhost CMSIS-DAP TCP host: '{dap_host}'")
    if not (1 <= desc.adapter_speed_khz <= 50000):
        raise ValueError(f"Invalid adapter speed (kHz): {desc.adapter_speed_khz}")
    for name, port in (
        ("dap_port", dap_port),
        ("gdb_port", gdb_port),
        ("telnet_port", telnet_port),
        ("tcl_port", tcl_port),
    ):
        if not (1024 <= port <= 65535):
            raise ValueError(f"Invalid TCP port for {name}: {port}")

    candidate_text = ", ".join(desc.candidates) if desc.candidates else "Unknown"
    dev_id_text = desc.device_id_hex or "N/A"
    flash_text = f"{desc.flash_size_kb} KB" if desc.flash_size_kb is not None else "Unknown"

    lines = [
        "# AutoDAP generated OpenOCD target configuration",
        f"# Generation mode : {generation_mode}",
        f"# Discovery mode  : {desc.mode}",
        f"# Architecture    : {desc.architecture}",
        f"# Core            : {desc.core} {desc.core_revision}",
        f"# Family          : {desc.family}",
        f"# Device ID       : {dev_id_text}",
        f"# Flash size      : {flash_text}",
        f"# Candidates      : {candidate_text}",
        f"# Confidence      : {desc.confidence}",
        "# Note: Uses generic OpenOCD cortex_m driver; flash driver omitted in POC.",
        "",
        "adapter driver cmsis-dap",
    ]
    if dap_backend == "tcp":
        lines.extend(
            [
                "cmsis-dap backend tcp",
                f"cmsis-dap tcp host {dap_host}",
                f"cmsis-dap tcp port {dap_port}",
            ]
        )
    else:
        lines.append("cmsis-dap backend auto")

    lines.extend(
        [
            "",
            f"transport select {desc.transport}",
            f"adapter speed {desc.adapter_speed_khz}",
            "",
            f"swd newdap {chip} cpu",
            f"dap create {chip}.dap -tap {chip}.cpu",
            f"target create {chip}.cpu {desc.openocd_target_type} -dap {chip}.dap",
            "",
            "bindto 127.0.0.1",
            f"gdb port {gdb_port}",
            f"telnet port {telnet_port}",
            f"tcl port {tcl_port}",
            "",
        ]
    )
    return "\n".join(lines)


def write_openocd_config(
    desc: HardwareDescription,
    output_path: str | Path,
    **kwargs,
) -> Path:
    """Render and write an OpenOCD `.cfg` file to `output_path`."""
    content = render_openocd_config(desc, **kwargs)
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content, encoding="utf-8")
    return dest

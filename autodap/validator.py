"""Validation for AutoDAP hardware descriptions and generated OpenOCD configs."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .identify import HardwareDescription

ALLOWED_ARCHITECTURES = {
    "ARMv6-M",
    "ARMv7-M",
    "ARMv7E-M",
    "ARMv8-M Baseline",
    "ARMv8-M Mainline",
}
ALLOWED_TRANSPORTS = {"swd"}
ALLOWED_TARGET_TYPES = {"cortex_m"}
ALLOWED_LOCALHOSTS = {"127.0.0.1", "localhost"}

# Strict allowlist of non-comment OpenOCD directive prefixes
ALLOWED_COMMAND_PREFIXES = (
    "adapter driver ",
    "adapter speed ",
    "cmsis-dap backend ",
    "cmsis-dap tcp host ",
    "cmsis-dap tcp port ",
    "transport select ",
    "swd newdap ",
    "dap create ",
    "target create ",
    "bindto ",
    "gdb port ",
    "telnet port ",
    "tcl port ",
)

FORBIDDEN_KEYWORDS = (
    "source",
    "exec",
    "open",
    "eval",
    "flash",
    "erase",
    "program",
    "reset",
    "shutdown",
    "exit",
    "mww",
    "mwb",
    "mwh",
)

# Disallow Tcl command/variable substitution and statement chaining.
FORBIDDEN_CHARS_RE = re.compile(r"[\[\]\{\}$;`]")
CHIP_NAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{1,31}$")


@dataclass
class ValidationResult:
    """Structured validation outcome."""

    ok: bool
    checks: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def validate_hardware_description(desc: HardwareDescription) -> ValidationResult:
    """Validate structured hardware description fields before rendering Tcl."""
    checks: list[str] = []
    errors: list[str] = []
    warnings: list[str] = []

    if desc.architecture in ALLOWED_ARCHITECTURES:
        checks.append(f"Architecture supported: {desc.architecture}")
    else:
        errors.append(f"Unsupported architecture: '{desc.architecture}'")

    if desc.openocd_target_type in ALLOWED_TARGET_TYPES:
        checks.append(f"OpenOCD target driver supported: {desc.openocd_target_type}")
    else:
        errors.append(f"Unsupported OpenOCD target type: '{desc.openocd_target_type}'")

    if desc.transport in ALLOWED_TRANSPORTS:
        checks.append(f"Transport supported: {desc.transport}")
    else:
        errors.append(f"Unsupported transport: '{desc.transport}'")

    if CHIP_NAME_RE.match(desc.suggested_chip_name):
        checks.append(f"Chip identifier valid: {desc.suggested_chip_name}")
    else:
        errors.append(f"Invalid chip name identifier: '{desc.suggested_chip_name}'")

    if 1 <= desc.adapter_speed_khz <= 50000:
        checks.append(f"Adapter speed in range: {desc.adapter_speed_khz} kHz")
    else:
        errors.append(f"Adapter speed out of range: {desc.adapter_speed_khz} kHz")

    if not desc.candidates:
        errors.append("Hardware description missing candidate list")
    else:
        checks.append(f"Candidates populated: {len(desc.candidates)}")

    if desc.flash_size_kb is not None and not (1 <= desc.flash_size_kb <= 4096):
        errors.append(f"Implausible flash size: {desc.flash_size_kb} KB")

    if desc.ambiguous:
        warnings.append("Target identification is ambiguous (multiple candidates match).")

    # Validate raw hex register fields if present
    for key in ("dpidr_hex", "ap_idr_hex", "ap_base_hex", "cpuid_hex"):
        val = desc.raw_fingerprint.get(key)
        if not isinstance(val, str) or not re.match(r"^0x[0-9a-fA-F]{1,8}$", val):
            errors.append(f"Missing or malformed register field '{key}': {val!r}")
    if not errors:
        checks.append("Register address/value fields valid")

    return ValidationResult(ok=not errors, checks=checks, errors=errors, warnings=warnings)


def validate_openocd_config_text(cfg_text: str) -> ValidationResult:
    """Validate rendered OpenOCD `.cfg` text against strict safety allowlists."""
    checks: list[str] = []
    errors: list[str] = []
    warnings: list[str] = []

    saw_adapter = False
    saw_transport = False
    saw_target = False
    saw_bindto_localhost = False

    for line_no, raw_line in enumerate(cfg_text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        if FORBIDDEN_CHARS_RE.search(line):
            errors.append(f"Line {line_no}: forbidden Tcl metacharacter in '{line}'")
            continue

        tokens = line.split()
        first_tok = tokens[0].lower()
        if first_tok in FORBIDDEN_KEYWORDS:
            errors.append(f"Line {line_no}: forbidden command '{first_tok}'")
            continue

        if not any(line.startswith(prefix) for prefix in ALLOWED_COMMAND_PREFIXES):
            errors.append(f"Line {line_no}: command not in allowlist: '{line}'")
            continue

        if line.startswith("adapter driver "):
            driver = tokens[2] if len(tokens) == 3 else ""
            if driver != "cmsis-dap":
                errors.append(f"Line {line_no}: unexpected adapter driver '{driver}'")
            else:
                saw_adapter = True

        elif line.startswith("transport select "):
            transport = tokens[2] if len(tokens) == 3 else ""
            if transport not in ALLOWED_TRANSPORTS:
                errors.append(f"Line {line_no}: unsupported transport '{transport}'")
            else:
                saw_transport = True

        elif line.startswith("adapter speed "):
            try:
                spd = int(tokens[2])
                if not (1 <= spd <= 50000):
                    raise ValueError
            except (IndexError, ValueError):
                errors.append(f"Line {line_no}: invalid adapter speed in '{line}'")

        elif line.startswith("target create "):
            if len(tokens) != 6 or tokens[3] not in ALLOWED_TARGET_TYPES:
                errors.append(f"Line {line_no}: invalid target create statement '{line}'")
            else:
                saw_target = True

        elif line.startswith("bindto "):
            host = tokens[1] if len(tokens) == 2 else ""
            if host not in ALLOWED_LOCALHOSTS:
                errors.append(f"Line {line_no}: non-localhost bindto '{host}'")
            else:
                saw_bindto_localhost = True

        elif line.startswith("cmsis-dap tcp host "):
            host = tokens[3] if len(tokens) == 4 else ""
            if host not in ALLOWED_LOCALHOSTS:
                errors.append(f"Line {line_no}: non-localhost CMSIS-DAP host '{host}'")

        elif line.startswith(("cmsis-dap tcp port ", "gdb port ", "telnet port ", "tcl port ")):
            try:
                port = int(tokens[-1])
                if not (1024 <= port <= 65535):
                    raise ValueError
            except ValueError:
                errors.append(f"Line {line_no}: invalid TCP port in '{line}'")

    if not saw_adapter:
        errors.append("Missing required 'adapter driver cmsis-dap' directive")
    if not saw_transport:
        errors.append("Missing required 'transport select swd' directive")
    if not saw_target:
        errors.append("Missing required 'target create ... cortex_m' directive")
    if not saw_bindto_localhost:
        errors.append("Missing required 'bindto 127.0.0.1' localhost binding directive")

    if not errors:
        checks.extend(
            [
                "All directives match strict allowlist",
                "No forbidden/destructive commands or Tcl substitutions",
                "Localhost-only server binding confirmed",
                "Required adapter, transport, and target directives present",
            ]
        )

    return ValidationResult(ok=not errors, checks=checks, errors=errors, warnings=warnings)


def validate_openocd_config_file(path: str | Path) -> ValidationResult:
    src = Path(path)
    if not src.exists():
        return ValidationResult(ok=False, errors=[f"Config file not found: {src}"])
    return validate_openocd_config_text(src.read_text(encoding="utf-8"))

"""Decode ARM ADIv5/CoreSight fingerprints and identify candidate MCUs.

Explicitly models confidence and ambiguity: DPIDR and CPUID alone do NOT
uniquely identify a microcontroller part number.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .discovery import HardwareFingerprint

# ARM Cortex-M CPUID part numbers (ARMv6-M / ARMv7-M / ARMv8-M)
CORTEX_PART_MAP: dict[int, tuple[str, str]] = {
    0xC20: ("ARMv6-M", "Cortex-M0"),
    0xC60: ("ARMv6-M", "Cortex-M0+"),
    0xC21: ("ARMv7-M", "Cortex-M1"),
    0xC23: ("ARMv7-M", "Cortex-M3"),
    0xC24: ("ARMv7E-M", "Cortex-M4"),
    0xC27: ("ARMv7E-M", "Cortex-M7"),
    0xD20: ("ARMv8-M Baseline", "Cortex-M23"),
    0xD21: ("ARMv8-M Mainline", "Cortex-M33"),
}

# JEDEC designer codes (bits [11:1] of DPIDR / AP IDR)
DESIGNER_MAP: dict[int, str] = {
    0x23B: "ARM Ltd",
}

AP_TYPE_MAP: dict[int, str] = {
    0x0: "JTAG-AP",
    0x1: "AHB3-AP",
    0x2: "APB-AP",
    0x4: "AXI-AP",
    0x5: "AHB5-AP",
}


@dataclass(frozen=True)
class DeviceDBEntry:
    """Small documented STM32 identification database entry (POC scope)."""

    dev_id: int
    vendor: str
    family: str
    expected_core: str
    doc_ref: str
    candidates: list[str]
    flash_kb_map: dict[int, list[str]] = field(default_factory=dict)


STM32_DEVICE_DB: dict[int, DeviceDBEntry] = {
    0x410: DeviceDBEntry(
        dev_id=0x410,
        vendor="STMicroelectronics",
        family="STM32F10x (Medium-Density)",
        expected_core="Cortex-M3",
        doc_ref="ST RM0008 Section 31.6.1 (DBGMCU_IDCODE)",
        candidates=["STM32F103C8/CB", "STM32F103R8/RB", "STM32F101x8/B", "STM32F102x8/B"],
        flash_kb_map={
            64: ["STM32F103C8", "STM32F103R8", "STM32F103T8", "STM32F101C8"],
            128: ["STM32F103CB", "STM32F103RB", "STM32F103TB", "STM32F101CB"],
        },
    ),
    0x412: DeviceDBEntry(
        dev_id=0x412,
        vendor="STMicroelectronics",
        family="STM32F10x (Low-Density)",
        expected_core="Cortex-M3",
        doc_ref="ST RM0008 Section 31.6.1",
        candidates=["STM32F103x4/6", "STM32F101x4/6", "STM32F102x4/6"],
    ),
    0x414: DeviceDBEntry(
        dev_id=0x414,
        vendor="STMicroelectronics",
        family="STM32F10x (High-Density)",
        expected_core="Cortex-M3",
        doc_ref="ST RM0008 Section 31.6.1",
        candidates=["STM32F103xC/D/E", "STM32F101xC/D/E"],
    ),
    0x413: DeviceDBEntry(
        dev_id=0x413,
        vendor="STMicroelectronics",
        family="STM32F405/407/415/417",
        expected_core="Cortex-M4",
        doc_ref="ST RM0090 Section 38.6.1",
        candidates=["STM32F407VG/ZG", "STM32F405RG", "STM32F417VG"],
    ),
    0x423: DeviceDBEntry(
        dev_id=0x423,
        vendor="STMicroelectronics",
        family="STM32F401xB/C",
        expected_core="Cortex-M4",
        doc_ref="ST RM0368 Section 22.6.1",
        candidates=["STM32F401CB", "STM32F401CC", "STM32F401RB", "STM32F401RC"],
    ),
    0x431: DeviceDBEntry(
        dev_id=0x431,
        vendor="STMicroelectronics",
        family="STM32F411xC/E",
        expected_core="Cortex-M4",
        doc_ref="ST RM0383 Section 24.6.1 (DBGMCU_IDCODE)",
        candidates=["STM32F411CE", "STM32F411CC", "STM32F411RE", "STM32F411RC"],
        flash_kb_map={
            256: ["STM32F411CC", "STM32F411RC"],
            512: ["STM32F411CE", "STM32F411RE"],
        },
    ),
}


@dataclass
class HardwareDescription:
    """Structured target hardware description produced by discovery + identification."""

    schema_version: str
    mode: str
    architecture: str
    core: str
    core_revision: str
    has_fpu: bool
    dp_version: str
    dp_designer: str
    ap_summary: str
    vendor: str
    family: str
    device_id_hex: str | None
    device_rev_hex: str | None
    flash_size_kb: int | None
    candidates: list[str]
    confidence: str
    confidence_reason: str
    ambiguous: bool
    openocd_target_type: str
    suggested_chip_name: str
    transport: str
    adapter_speed_khz: int
    raw_fingerprint: dict[str, Any]
    doc_references: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.to_dict(), sort_keys=False)

    def save(self, path: str | Path) -> Path:
        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.suffix.lower() in (".yaml", ".yml"):
            dest.write_text(self.to_yaml(), encoding="utf-8")
        else:
            dest.write_text(self.to_json(), encoding="utf-8")
        return dest

    @classmethod
    def load(cls, path: str | Path) -> HardwareDescription:
        src = Path(path)
        text = src.read_text(encoding="utf-8")
        if src.suffix.lower() in (".yaml", ".yml"):
            data = yaml.safe_load(text)
        else:
            data = json.loads(text)
        return cls(**data)


def decode_dpidr(dpidr: int) -> dict[str, Any]:
    designer = (dpidr >> 1) & 0x7FF
    version = (dpidr >> 12) & 0x0F
    partno = (dpidr >> 20) & 0xFF
    revision = (dpidr >> 28) & 0x0F
    return {
        "designer_code": designer,
        "designer_name": DESIGNER_MAP.get(designer, f"Unknown(0x{designer:03x})"),
        "version": f"DPv{version}",
        "partno": partno,
        "revision": revision,
    }


def decode_cpuid(cpuid: int, mvfr0: int = 0) -> dict[str, Any]:
    implementer = (cpuid >> 24) & 0xFF
    variant = (cpuid >> 20) & 0x0F
    arch_code = (cpuid >> 16) & 0x0F
    partno = (cpuid >> 4) & 0xFFF
    revision = cpuid & 0x0F

    arch, base_core = CORTEX_PART_MAP.get(partno, (f"Unknown(0x{arch_code:x})", f"Unknown(0x{partno:03x})"))
    has_fpu = bool((mvfr0 & 0x00000FF0) != 0)
    core_display = f"{base_core}F" if (has_fpu and base_core in ("Cortex-M4", "Cortex-M7", "Cortex-M33")) else base_core

    return {
        "implementer": implementer,
        "variant": variant,
        "partno": partno,
        "base_core": base_core,
        "core": core_display,
        "architecture": arch,
        "revision": f"r{variant}p{revision}",
        "has_fpu": has_fpu,
    }


def decode_ap_idr(ap_idr: int) -> str:
    if ap_idr == 0:
        return "None"
    revision = (ap_idr >> 28) & 0x0F
    designer = (ap_idr >> 17) & 0x7FF
    ap_class = (ap_idr >> 13) & 0x0F
    ap_type = ap_idr & 0x0F
    designer_name = DESIGNER_MAP.get(designer, f"0x{designer:03x}")
    type_name = AP_TYPE_MAP.get(ap_type, f"Type(0x{ap_type:x})")
    cls_name = "MEM-AP" if ap_class == 0x8 else f"Class(0x{ap_class:x})"
    return f"{designer_name} {cls_name} {type_name} r{revision}"


def _sanitize_chip_name(family: str, base_core: str) -> str:
    low = family.lower()
    if "stm32f10x" in low:
        return "stm32f10x"
    if "stm32f411" in low:
        return "stm32f411x"
    if "stm32f401" in low:
        return "stm32f401x"
    if "stm32f405" in low:
        return "stm32f40x"
    core_slug = base_core.lower().replace("-", "").replace("+", "plus")
    return f"generic_{core_slug}"


def identify_hardware(
    fingerprint: HardwareFingerprint,
    mode: str = "simulation",
    transport: str = "swd",
    adapter_speed_khz: int = 1000,
) -> HardwareDescription:
    """Identify processor architecture and candidate MCU family from observed registers."""
    dp_info = decode_dpidr(fingerprint.dpidr)
    cpu_info = decode_cpuid(fingerprint.cpuid, mvfr0=fingerprint.mvfr0)
    ap_summary = decode_ap_idr(fingerprint.ap_idr)

    vendor = "Unknown"
    family = f"Generic {cpu_info['core']} (vendor unknown)"
    device_id_hex: str | None = None
    device_rev_hex: str | None = None
    candidates: list[str] = [f"Generic ARM {cpu_info['core']} MCU"]
    confidence = "LOW"
    confidence_reason = (
        "Only ARM DPIDR/CPUID were matched; these registers identify the core family "
        "and do not uniquely identify an MCU part number."
    )
    ambiguous = True
    doc_refs: list[str] = ["ARM ADIv5.2 Architecture Specification", "ARMv7-M Architecture Reference Manual"]
    warnings: list[str] = list(fingerprint.notes)

    if fingerprint.dbgmcu_idcode is not None:
        dev_id = fingerprint.dbgmcu_idcode & 0xFFF
        rev_id = (fingerprint.dbgmcu_idcode >> 16) & 0xFFFF
        device_id_hex = f"0x{dev_id:03x}"
        device_rev_hex = f"0x{rev_id:04x}"

        entry = STM32_DEVICE_DB.get(dev_id)
        if entry is not None:
            if entry.expected_core == cpu_info["base_core"]:
                vendor = entry.vendor
                family = entry.family
                doc_refs.append(entry.doc_ref)

                narrowed = (
                    entry.flash_kb_map.get(fingerprint.flash_size_kb)
                    if fingerprint.flash_size_kb is not None
                    else None
                )
                if narrowed:
                    candidates = list(narrowed)
                    confidence = "MEDIUM-HIGH"
                    confidence_reason = (
                        f"Matched {entry.vendor} DBGMCU_IDCODE DEV_ID={device_id_hex}, "
                        f"core={cpu_info['base_core']}, and flash size={fingerprint.flash_size_kb} KB. "
                        "Package/pinout variants share identical silicon IDs."
                    )
                else:
                    candidates = list(entry.candidates)
                    confidence = "MEDIUM"
                    confidence_reason = (
                        f"Matched {entry.vendor} DBGMCU_IDCODE DEV_ID={device_id_hex} "
                        f"and core={cpu_info['base_core']}; multiple part variants share this DEV_ID."
                    )
                ambiguous = len(candidates) > 1
                if ambiguous:
                    warnings.append(
                        f"Exact part number is ambiguous ({len(candidates)} candidates share DEV_ID {device_id_hex})."
                    )
            else:
                warnings.append(
                    f"Core mismatch for DEV_ID {device_id_hex}: DB expects {entry.expected_core}, "
                    f"CPUID reports {cpu_info['base_core']}."
                )
        else:
            warnings.append(
                f"Observed DBGMCU_IDCODE DEV_ID={device_id_hex} is not in the POC identification database."
            )
    else:
        warnings.append("No vendor DBGMCU_IDCODE detected; falling back to core-only identification.")

    # All supported ARM Cortex-M parts map to OpenOCD's generic architecture driver `cortex_m`.
    openocd_target_type = "cortex_m"
    suggested_chip_name = _sanitize_chip_name(family, cpu_info["base_core"])

    return HardwareDescription(
        schema_version="1.0",
        mode=mode,
        architecture=cpu_info["architecture"],
        core=cpu_info["core"],
        core_revision=cpu_info["revision"],
        has_fpu=cpu_info["has_fpu"],
        dp_version=dp_info["version"],
        dp_designer=dp_info["designer_name"],
        ap_summary=ap_summary,
        vendor=vendor,
        family=family,
        device_id_hex=device_id_hex,
        device_rev_hex=device_rev_hex,
        flash_size_kb=fingerprint.flash_size_kb,
        candidates=candidates,
        confidence=confidence,
        confidence_reason=confidence_reason,
        ambiguous=ambiguous,
        openocd_target_type=openocd_target_type,
        suggested_chip_name=suggested_chip_name,
        transport=transport,
        adapter_speed_khz=adapter_speed_khz,
        raw_fingerprint=fingerprint.to_dict(),
        doc_references=doc_refs,
        warnings=warnings,
    )

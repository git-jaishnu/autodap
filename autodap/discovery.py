"""Automatic MCU discovery over OpenOCD Tcl RPC.

Strictly decoupled from `simulator/`: discovers target information solely
through observable SWD/ADIv5/CoreSight/vendor debug register reads via OpenOCD.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .rpc import OpenOCDRPCClient, OpenOCDRPCError

# Standard ARM CoreSight & Cortex-M SCB addresses
ADDR_CPUID = 0xE000ED00
ADDR_MVFR0 = 0xE000EF40
ADDR_MVFR1 = 0xE000EF44
ADDR_ROM_PIDR0 = 0xE00FFFE0
ADDR_ROM_CIDR0 = 0xE00FFFF0

# STM32 DBGMCU_IDCODE address (common across F1/F2/F3/F4/F7/L4 families)
ADDR_STM32_DBGMCU_IDCODE = 0xE0042000

# STM32 Flash size register addresses keyed by documented DEV_ID
STM32_FLASH_SIZE_ADDR_BY_DEVID: dict[int, int] = {
    0x410: 0x1FFFF7E0,  # STM32F10x medium-density (RM0008)
    0x412: 0x1FFFF7E0,  # STM32F10x low-density (RM0008)
    0x414: 0x1FFFF7E0,  # STM32F10x high-density (RM0008)
    0x413: 0x1FFF7A22,  # STM32F405/407/415/417 (RM0090)
    0x423: 0x1FFF7A22,  # STM32F401xB/C (RM0368)
    0x431: 0x1FFF7A22,  # STM32F411xC/E (RM0383)
    0x433: 0x1FFF7A22,  # STM32F401xD/E (RM0368)
}


@dataclass
class AccessPortInfo:
    """Observed ARM ADIv5 Access Port metadata."""

    index: int
    idr: int
    base: int


@dataclass
class HardwareFingerprint:
    """Raw observable hardware values interrogated through OpenOCD."""

    target_name: str
    dpidr: int
    ap_idr: int
    ap_base: int
    cpuid: int
    mvfr0: int = 0
    mvfr1: int = 0
    rom_cidr: int = 0
    rom_pidr: int = 0
    dbgmcu_idcode: int | None = None
    flash_size_addr: int | None = None
    flash_size_kb: int | None = None
    access_ports: list[AccessPortInfo] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        raw = asdict(self)
        raw["dpidr_hex"] = f"0x{self.dpidr:08x}"
        raw["ap_idr_hex"] = f"0x{self.ap_idr:08x}"
        raw["ap_base_hex"] = f"0x{self.ap_base:08x}"
        raw["cpuid_hex"] = f"0x{self.cpuid:08x}"
        raw["mvfr0_hex"] = f"0x{self.mvfr0:08x}"
        raw["mvfr1_hex"] = f"0x{self.mvfr1:08x}"
        raw["rom_cidr_hex"] = f"0x{self.rom_cidr:08x}"
        raw["rom_pidr_hex"] = f"0x{self.rom_pidr:08x}"
        raw["dbgmcu_idcode_hex"] = (
            f"0x{self.dbgmcu_idcode:08x}" if self.dbgmcu_idcode is not None else None
        )
        raw["flash_size_addr_hex"] = (
            f"0x{self.flash_size_addr:08x}" if self.flash_size_addr is not None else None
        )
        return raw


def _read_id_bytes(rpc: OpenOCDRPCClient, base_addr: int) -> int:
    """Pack four consecutive CoreSight 8-bit ID words into a 32-bit value."""
    val = 0
    for i in range(4):
        word = rpc.read_u32(base_addr + i * 4)
        val |= (word & 0xFF) << (i * 8)
    return val


def discover_target(
    rpc: OpenOCDRPCClient,
    max_ap_scan: int = 4,
    probe_stm32_idcode: bool = True,
) -> HardwareFingerprint:
    """Interrogate the attached target via OpenOCD Tcl RPC without simulator shortcuts."""
    notes: list[str] = []

    # Refresh target state without modifying flash or core registers.
    try:
        rpc.command("poll")
    except OpenOCDRPCError as exc:
        notes.append(f"poll warning: {exc}")

    target_name = rpc.current_target()
    dpidr = rpc.read_dpidr()

    # Enumerate Access Ports (0..max_ap_scan-1)
    aps: list[AccessPortInfo] = []
    for ap_idx in range(max_ap_scan):
        try:
            idr = rpc.read_dap_apreg(ap_idx, 0xFC)
        except OpenOCDRPCError:
            break
        if idr == 0:
            continue
        try:
            base = rpc.read_dap_apreg(ap_idx, 0xF8)
        except OpenOCDRPCError:
            base = 0
        aps.append(AccessPortInfo(index=ap_idx, idr=idr, base=base))

    ap_idr = aps[0].idr if aps else 0
    ap_base = aps[0].base if aps else 0

    cpuid = rpc.read_u32(ADDR_CPUID)

    # Read FPU feature registers (present on Cortex-M4F/M7/M33; 0 on Cortex-M3)
    try:
        mvfr0 = rpc.read_u32(ADDR_MVFR0)
        mvfr1 = rpc.read_u32(ADDR_MVFR1)
    except OpenOCDRPCError:
        mvfr0 = 0
        mvfr1 = 0
        notes.append("Could not read MVFR0/MVFR1")

    # Read CoreSight ROM table identification registers if BASE points to a ROM table.
    rom_cidr = 0
    rom_pidr = 0
    if (ap_base & 0x03) == 0x03:
        rom_base = ap_base & 0xFFFFF000
        try:
            rom_cidr = _read_id_bytes(rpc, rom_base + 0xFF0)
            rom_pidr = _read_id_bytes(rpc, rom_base + 0xFE0)
        except OpenOCDRPCError:
            notes.append(f"Could not read ROM table IDs at 0x{rom_base:08x}")

    # Probe vendor DBGMCU_IDCODE (STM32 family register at 0xE0042000).
    dbgmcu_idcode: int | None = None
    flash_size_addr: int | None = None
    flash_size_kb: int | None = None
    if probe_stm32_idcode:
        try:
            raw_id = rpc.read_u32(ADDR_STM32_DBGMCU_IDCODE)
            if raw_id not in (0x00000000, 0xFFFFFFFF):
                dbgmcu_idcode = raw_id
                dev_id = raw_id & 0xFFF
                fsize_addr = STM32_FLASH_SIZE_ADDR_BY_DEVID.get(dev_id)
                if fsize_addr is not None:
                    flash_size_addr = fsize_addr
                    try:
                        fsize = rpc.read_u16(fsize_addr)
                        if 0 < fsize <= 4096:
                            flash_size_kb = fsize
                    except OpenOCDRPCError as exc:
                        notes.append(f"Flash size read failed @ 0x{fsize_addr:08x}: {exc}")
        except OpenOCDRPCError as exc:
            notes.append(f"DBGMCU_IDCODE probe skipped/failed: {exc}")

    return HardwareFingerprint(
        target_name=target_name,
        dpidr=dpidr,
        ap_idr=ap_idr,
        ap_base=ap_base,
        cpuid=cpuid,
        mvfr0=mvfr0,
        mvfr1=mvfr1,
        rom_cidr=rom_cidr,
        rom_pidr=rom_pidr,
        dbgmcu_idcode=dbgmcu_idcode,
        flash_size_addr=flash_size_addr,
        flash_size_kb=flash_size_kb,
        access_ports=aps,
        notes=notes,
    )

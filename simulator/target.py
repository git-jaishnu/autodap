"""Simulated ARM Cortex-M memory map, CoreSight/SCB registers, and CPU debug state."""

from __future__ import annotations

import struct
import threading

from .profiles.base import TargetProfile

# CoreSight / System Control Space addresses (ARMv7-M Architecture Ref Manual)
ADDR_DWT_CTRL = 0xE0001000
ADDR_DWT_START = 0xE0001000
ADDR_DWT_END = 0xE0001060

ADDR_FPB_CTRL = 0xE0002000
ADDR_FPB_REMAP = 0xE0002004
ADDR_FPB_START = 0xE0002000
ADDR_FPB_END = 0xE0002030

ADDR_CPUID = 0xE000ED00
ADDR_ICSR = 0xE000ED04
ADDR_VTOR = 0xE000ED08
ADDR_AIRCR = 0xE000ED0C
ADDR_CCR = 0xE000ED14
ADDR_SHCSR = 0xE000ED24
ADDR_CFSR = 0xE000ED28
ADDR_DFSR = 0xE000ED30
ADDR_CPACR = 0xE000ED88

ADDR_DHCSR = 0xE000EDF0
ADDR_DCRSR = 0xE000EDF4
ADDR_DCRDR = 0xE000EDF8
ADDR_DEMCR = 0xE000EDFC

ADDR_MVFR0 = 0xE000EF40
ADDR_MVFR1 = 0xE000EF44

ADDR_ROM_TABLE_BASE = 0xE00FF000
ADDR_ROM_TABLE_END = 0xE00FFFFF

# DHCSR bits
DHCSR_DBGKEY = 0xA05F0000
DHCSR_DBGKEY_MASK = 0xFFFF0000
DHCSR_C_DEBUGEN = 1 << 0
DHCSR_C_HALT = 1 << 1
DHCSR_C_STEP = 1 << 2
DHCSR_C_MASKINTS = 1 << 3
DHCSR_C_SNAPSTALL = 1 << 5
DHCSR_S_REGRDY = 1 << 16
DHCSR_S_HALT = 1 << 17
DHCSR_S_SLEEP = 1 << 18
DHCSR_S_LOCKUP = 1 << 19
DHCSR_S_RETIRE_ST = 1 << 24
DHCSR_S_RESET_ST = 1 << 25

# DCRSR bits
DCRSR_REGSEL_MASK = 0x1F
DCRSR_REGWNR = 1 << 16

# AIRCR bits
AIRCR_VECTKEY = 0x05FA0000
AIRCR_VECTKEY_MASK = 0xFFFF0000
AIRCR_SYSRESETREQ = 1 << 2

# DEMCR bits
DEMCR_VC_CORERESET = 1 << 0
DEMCR_TRCENA = 1 << 24


class SimulatedTarget:
    """Thread-safe simulated Cortex-M target state (no instruction execution)."""

    def __init__(self, profile: TargetProfile) -> None:
        self.profile = profile
        self._lock = threading.RLock()

        # SRAM backing store
        self.sram = bytearray(profile.sram_size_bytes)
        for addr, word in profile.initial_sram_words.items():
            self._write_sram_u32(addr, word)

        # Synthetic minimal flash vector stub (512 bytes)
        self.flash_stub = bytearray(0x200)
        initial_sp = profile.sram_base + profile.sram_size_bytes
        reset_vector = (profile.flash_base + 0x100) | 1  # Thumb bit
        struct.pack_into("<II", self.flash_stub, 0, initial_sp, reset_vector)

        # Core registers indexed by ARMv7-M DCRSR.REGSEL
        self.core_regs: dict[int, int] = dict(profile.initial_regs)
        self.core_regs[13] = initial_sp  # SP
        self.core_regs[17] = initial_sp  # MSP
        self.core_regs[18] = initial_sp - 0x400  # PSP

        # Debug/SCB registers
        self.dhcsr_ctrl = 0x00000000
        self.halted = False
        self.reset_sticky = False
        self.dcrdr = 0x00000000
        self.demcr = 0x00000000
        self.dfsr = 0x00000000
        self.vtor = profile.flash_base
        self.cpacr = 0x00000000
        self.ccr = 0x00000200  # STKALIGN=1
        self.shcsr = 0x00000000
        self.cfsr = 0x00000000

        # Auxiliary writable register map for FPB/DWT comparators
        self.fpb_regs: dict[int, int] = {
            ADDR_FPB_CTRL: 0x00000260,  # NUM_CODE=6, NUM_LIT=2, REV=0
            ADDR_FPB_REMAP: 0x00000000,
        }
        self.dwt_regs: dict[int, int] = {
            ADDR_DWT_CTRL: 0x40000000,  # NUMCOMP=4
        }

        # Precompute CoreSight ROM table & SCS IDs
        self.fixed_words: dict[int, int] = self._build_coresight_map()

    def _build_coresight_map(self) -> dict[int, int]:
        p = self.profile
        m: dict[int, int] = {
            # ROM table entries relative to 0xE00FF000 (bit 0 = present, bit 1 = 32-bit)
            0xE00FF000: 0xFFF0F003,  # SCS  @ 0xE000E000
            0xE00FF004: 0xFFF02003,  # DWT  @ 0xE0001000
            0xE00FF008: 0xFFF03003,  # FPB  @ 0xE0002000
            0xE00FF00C: 0x00000000,  # End of table
            0xE00FFFCC: 0x00000001,  # MEMTYPE: system memory accessible
            # ROM table PIDR4..7, PIDR0..3, CIDR0..3 (synthetic/representative)
            0xE00FFFD0: 0x04,
            0xE00FFFD4: 0x00,
            0xE00FFFD8: 0x00,
            0xE00FFFDC: 0x00,
            0xE00FFFE0: p.rom_pidr0,
            0xE00FFFE4: p.rom_pidr1,
            0xE00FFFE8: p.rom_pidr2,
            0xE00FFFEC: p.rom_pidr3,
            0xE00FFFF0: 0x0D,
            0xE00FFFF4: 0x10,  # Class 0x1 = ROM table
            0xE00FFFF8: 0x05,
            0xE00FFFFC: 0xB1,
            # SCS CIDR0..3
            0xE000EFF0: 0x0D,
            0xE000EFF4: 0xE0,  # Class 0xE = Generic IP
            0xE000EFF8: 0x05,
            0xE000EFFC: 0xB1,
            # SCS PIDR0..3
            0xE000EFE0: 0x00,
            0xE000EFE4: 0xB0,
            0xE000EFE8: 0x0B,
            0xE000EFEC: 0x00,
            # CPUID / FPU MVFR registers
            ADDR_CPUID: p.cpuid,
            ADDR_MVFR0: p.mvfr0,
            ADDR_MVFR1: p.mvfr1,
            # Vendor DBGMCU_IDCODE (STM32 RM0008 / RM0383)
            p.dbgmcu_idcode_addr: p.dbgmcu_idcode,
        }
        return m

    def reset_target(self, halt_on_reset: bool | None = None) -> None:
        """Reset simulated CPU state (preserves SRAM contents)."""
        with self._lock:
            initial_sp = self.profile.sram_base + self.profile.sram_size_bytes
            self.core_regs = dict(self.profile.initial_regs)
            self.core_regs[13] = initial_sp
            self.core_regs[17] = initial_sp
            self.core_regs[18] = initial_sp - 0x400
            self.reset_sticky = True
            should_halt = (
                bool(self.demcr & DEMCR_VC_CORERESET)
                if halt_on_reset is None
                else halt_on_reset
            )
            if should_halt:
                self.halted = True
                self.dhcsr_ctrl |= DHCSR_C_DEBUGEN | DHCSR_C_HALT
                self.dfsr |= 0x08  # VCATCH
            else:
                self.halted = False
                self.dhcsr_ctrl &= ~DHCSR_C_HALT

    def _in_sram(self, addr: int, size: int) -> bool:
        base = self.profile.sram_base
        end = base + self.profile.sram_size_bytes
        return base <= addr and addr + size <= end

    def _in_flash_stub(self, addr: int, size: int) -> bool:
        base = self.profile.flash_base
        end = base + len(self.flash_stub)
        return base <= addr and addr + size <= end

    def _write_sram_u32(self, addr: int, value: int) -> None:
        offset = addr - self.profile.sram_base
        struct.pack_into("<I", self.sram, offset, value & 0xFFFFFFFF)

    def _read_flash_size_word(self, aligned_addr: int) -> int | None:
        f_addr = self.profile.flash_size_addr
        f_aligned = f_addr & ~0x03
        if aligned_addr != f_aligned:
            return None
        shift = (f_addr & 0x03) * 8
        return ((self.profile.flash_size_kb & 0xFFFF) << shift) & 0xFFFFFFFF

    def read_u32(self, addr: int) -> int:
        """Read a 32-bit word from the simulated address space."""
        addr &= 0xFFFFFFFC
        with self._lock:
            if self._in_sram(addr, 4):
                offset = addr - self.profile.sram_base
                return struct.unpack_from("<I", self.sram, offset)[0]

            if self._in_flash_stub(addr, 4):
                offset = addr - self.profile.flash_base
                return struct.unpack_from("<I", self.flash_stub, offset)[0]

            flash_sz_word = self._read_flash_size_word(addr)
            if flash_sz_word is not None:
                return flash_sz_word

            if addr == ADDR_DHCSR:
                val = self.dhcsr_ctrl & 0x0000003F
                val |= DHCSR_S_REGRDY  # Simulated register transfers complete immediately
                if self.halted:
                    val |= DHCSR_S_HALT
                if self.reset_sticky:
                    val |= DHCSR_S_RESET_ST
                    self.reset_sticky = False
                return val

            if addr == ADDR_DCRDR:
                return self.dcrdr
            if addr == ADDR_DEMCR:
                return self.demcr
            if addr == ADDR_DFSR:
                return self.dfsr
            if addr == ADDR_VTOR:
                return self.vtor
            if addr == ADDR_AIRCR:
                return 0xFA050000  # VECTKEYSTAT on read
            if addr == ADDR_ICSR:
                return 0x00000000
            if addr == ADDR_CCR:
                return self.ccr
            if addr == ADDR_SHCSR:
                return self.shcsr
            if addr == ADDR_CFSR:
                return self.cfsr
            if addr == ADDR_CPACR:
                return self.cpacr

            if addr in self.fixed_words:
                return self.fixed_words[addr]
            if ADDR_FPB_START <= addr < ADDR_FPB_END:
                return self.fpb_regs.get(addr, 0)
            if ADDR_DWT_START <= addr < ADDR_DWT_END:
                return self.dwt_regs.get(addr, 0)

            return 0x00000000

    def write_u32(self, addr: int, value: int) -> None:
        """Write a 32-bit word into the simulated address space."""
        addr &= 0xFFFFFFFC
        value &= 0xFFFFFFFF
        with self._lock:
            if self._in_sram(addr, 4):
                self._write_sram_u32(addr, value)
                return

            if addr == ADDR_DHCSR:
                if (value & DHCSR_DBGKEY_MASK) != DHCSR_DBGKEY:
                    return
                self.dhcsr_ctrl = value & 0x0000003F
                if value & DHCSR_C_DEBUGEN:
                    if value & DHCSR_C_STEP and self.halted:
                        # Synthetic single step: advance PC by one 16-bit Thumb instruction.
                        self.core_regs[15] = (self.core_regs.get(15, 0) + 2) & 0xFFFFFFFF
                        self.halted = True
                        self.dfsr |= 0x01  # HALTED
                    elif value & DHCSR_C_HALT:
                        self.halted = True
                        self.dfsr |= 0x01  # HALTED
                    else:
                        self.halted = False
                else:
                    self.halted = False
                return

            if addr == ADDR_DCRSR:
                regsel = value & DCRSR_REGSEL_MASK
                is_write = bool(value & DCRSR_REGWNR)
                if is_write:
                    self._write_core_reg(regsel, self.dcrdr)
                else:
                    self.dcrdr = self._read_core_reg(regsel)
                return

            if addr == ADDR_DCRDR:
                self.dcrdr = value
                return
            if addr == ADDR_DEMCR:
                self.demcr = value
                return
            if addr == ADDR_DFSR:
                # Write-1-to-clear
                self.dfsr &= ~value
                return
            if addr == ADDR_AIRCR:
                if (value & AIRCR_VECTKEY_MASK) == AIRCR_VECTKEY and (value & AIRCR_SYSRESETREQ):
                    self.reset_target()
                return
            if addr == ADDR_VTOR:
                self.vtor = value
                return
            if addr == ADDR_CPACR:
                self.cpacr = value
                return
            if addr == ADDR_CCR:
                self.ccr = value
                return
            if addr == ADDR_SHCSR:
                self.shcsr = value
                return
            if addr == ADDR_CFSR:
                self.cfsr &= ~value
                return

            if ADDR_FPB_START <= addr < ADDR_FPB_END:
                if addr == ADDR_FPB_CTRL:
                    # Only KEY (bit 1) authorizes writing ENABLE (bit 0).
                    if value & 0x02:
                        self.fpb_regs[addr] = (self.fpb_regs[addr] & ~0x01) | (value & 0x01)
                elif addr != ADDR_FPB_REMAP:
                    self.fpb_regs[addr] = value
                return

            if ADDR_DWT_START <= addr < ADDR_DWT_END:
                if addr != ADDR_DWT_CTRL:
                    self.dwt_regs[addr] = value
                return

    def read_u16(self, addr: int) -> int:
        word = self.read_u32(addr & ~0x03)
        shift = (addr & 0x02) * 8
        return (word >> shift) & 0xFFFF

    def read_u8(self, addr: int) -> int:
        word = self.read_u32(addr & ~0x03)
        shift = (addr & 0x03) * 8
        return (word >> shift) & 0xFF

    def write_u16(self, addr: int, value: int) -> None:
        aligned = addr & ~0x03
        shift = (addr & 0x02) * 8
        word = self.read_u32(aligned)
        mask = 0xFFFF << shift
        self.write_u32(aligned, (word & ~mask) | ((value & 0xFFFF) << shift))

    def write_u8(self, addr: int, value: int) -> None:
        aligned = addr & ~0x03
        shift = (addr & 0x03) * 8
        word = self.read_u32(aligned)
        mask = 0xFF << shift
        self.write_u32(aligned, (word & ~mask) | ((value & 0xFF) << shift))

    def _read_core_reg(self, regsel: int) -> int:
        if regsel == 13:
            return self.core_regs.get(17, 0)  # MSP as active SP
        return self.core_regs.get(regsel, 0)

    def _write_core_reg(self, regsel: int, value: int) -> None:
        value &= 0xFFFFFFFF
        if regsel == 13:
            self.core_regs[13] = value
            self.core_regs[17] = value
            return
        if regsel == 17:
            self.core_regs[17] = value
            self.core_regs[13] = value
            return
        self.core_regs[regsel] = value

"""Simulated ARM ADIv5 AHB Memory Access Port (MEM-AP)."""

from __future__ import annotations

from .target import SimulatedTarget

# MEM-AP bank 0x0 offsets
AP_REG_CSW = 0x00
AP_REG_TAR = 0x04
AP_REG_DRW = 0x0C

# MEM-AP bank 0x1 offsets (Banked Data 0..3)
AP_REG_BD0 = 0x00
AP_REG_BD1 = 0x04
AP_REG_BD2 = 0x08
AP_REG_BD3 = 0x0C

# MEM-AP bank 0xF offsets
AP_REG_CFG = 0x04
AP_REG_BASE = 0x08
AP_REG_IDR = 0x0C

# CSW bitfields (ARM ADIv5.2 C2.2.2)
CSW_SIZE_MASK = 0x07
CSW_SIZE_8 = 0x00
CSW_SIZE_16 = 0x01
CSW_SIZE_32 = 0x02

CSW_ADDRINC_MASK = 0x30
CSW_ADDRINC_OFF = 0x00
CSW_ADDRINC_SINGLE = 0x10
CSW_ADDRINC_PACKED = 0x20

CSW_DEVICE_EN = 1 << 6
CSW_TRIN_PROG = 1 << 7
CSW_SPIDEN = 1 << 23
CSW_DBGSW_ENABLE = 1 << 31

# Cortex-M CoreSight ROM table base (entry present, 32-bit format)
DEFAULT_ROM_TABLE_BASE = 0xE00FF003


class MemoryAccessPort:
    """Minimal ARM ADIv5 AHB-AP model backed by a SimulatedTarget."""

    def __init__(
        self,
        target: SimulatedTarget,
        idr: int,
        rom_base: int = DEFAULT_ROM_TABLE_BASE,
    ) -> None:
        self.target = target
        self.idr = idr & 0xFFFFFFFF
        self.cfg = 0x00000000  # Little-endian, 32-bit address
        self.base = rom_base & 0xFFFFFFFF
        # Default CSW: 32-bit transfers, DeviceEn=1, SPIDEN=1, DbgSwEnable=1, HPROT=0x23
        self.csw = 0x23000000 | CSW_DEVICE_EN | CSW_SIZE_32
        self.tar = 0x00000000

    @property
    def transfer_size_bytes(self) -> int:
        size_code = self.csw & CSW_SIZE_MASK
        if size_code == CSW_SIZE_8:
            return 1
        if size_code == CSW_SIZE_16:
            return 2
        return 4

    @property
    def addr_inc_mode(self) -> int:
        return self.csw & CSW_ADDRINC_MASK

    def _auto_increment(self) -> None:
        mode = self.addr_inc_mode
        if mode == CSW_ADDRINC_OFF:
            return
        # ARM ADIv5: TAR auto-increment wraps only within a 1 KiB (0x400) page.
        # For packed transfers we advance by 4 bytes per DRW word.
        step = 4 if mode == CSW_ADDRINC_PACKED else self.transfer_size_bytes
        page = self.tar & ~0x3FF
        offset = (self.tar + step) & 0x3FF
        self.tar = (page | offset) & 0xFFFFFFFF

    def read_reg(self, bank: int, offset: int) -> int:
        """Read a MEM-AP register selected by (APBANKSEL, A[3:2])."""
        bank &= 0x0F
        offset &= 0x0C

        if bank == 0x0:
            if offset == AP_REG_CSW:
                return self.csw | CSW_DEVICE_EN | CSW_SPIDEN
            if offset == AP_REG_TAR:
                return self.tar
            if offset == AP_REG_DRW:
                val = self._read_drw()
                self._auto_increment()
                return val
            return 0

        if bank == 0x1:
            addr = (self.tar & ~0x0F) | offset
            return self.target.read_u32(addr)

        if bank == 0xF:
            if offset == AP_REG_CFG:
                return self.cfg
            if offset == AP_REG_BASE:
                return self.base
            if offset == AP_REG_IDR:
                return self.idr
            return 0

        return 0

    def write_reg(self, bank: int, offset: int, value: int) -> None:
        """Write a MEM-AP register selected by (APBANKSEL, A[3:2])."""
        bank &= 0x0F
        offset &= 0x0C
        value &= 0xFFFFFFFF

        if bank == 0x0:
            if offset == AP_REG_CSW:
                # Preserve read-only DeviceEn, SPIDEN, and clear TrInProg.
                self.csw = (value & ~CSW_TRIN_PROG) | CSW_DEVICE_EN | CSW_SPIDEN
                return
            if offset == AP_REG_TAR:
                self.tar = value
                return
            if offset == AP_REG_DRW:
                self._write_drw(value)
                self._auto_increment()
                return
            return

        if bank == 0x1:
            addr = (self.tar & ~0x0F) | offset
            self.target.write_u32(addr, value)
            return

        # Bank 0xF registers are read-only.

    def _read_drw(self) -> int:
        size = self.transfer_size_bytes
        if size == 1:
            byte_val = self.target.read_u8(self.tar)
            shift = (self.tar & 0x03) * 8
            return (byte_val << shift) & 0xFFFFFFFF
        if size == 2:
            half_val = self.target.read_u16(self.tar & ~0x01)
            shift = (self.tar & 0x02) * 8
            return (half_val << shift) & 0xFFFFFFFF
        return self.target.read_u32(self.tar & ~0x03)

    def _write_drw(self, value: int) -> None:
        size = self.transfer_size_bytes
        if size == 1:
            shift = (self.tar & 0x03) * 8
            self.target.write_u8(self.tar, (value >> shift) & 0xFF)
            return
        if size == 2:
            shift = (self.tar & 0x02) * 8
            self.target.write_u16(self.tar & ~0x01, (value >> shift) & 0xFFFF)
            return
        self.target.write_u32(self.tar & ~0x03, value)

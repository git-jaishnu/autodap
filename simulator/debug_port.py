"""Simulated ARM ADIv5 Debug Port (DP)."""

from __future__ import annotations

from dataclasses import dataclass

from .access_port import MemoryAccessPort

# DP register offsets (A[3:2])
DP_DPIDR = 0x00  # read-only (ABORT on write)
DP_ABORT = 0x00  # write-only
DP_CTRL_STAT = 0x04  # r/w (DPBANKSEL == 0)
DP_DLCR = 0x04  # r/w (DPBANKSEL == 1)
DP_SELECT = 0x08  # write-only
DP_RDBUFF = 0x0C  # read-only

# CTRL/STAT bit definitions (ARM ADIv5.2 B2.2.1)
CORUNDETECT = 1 << 0
STICKYORUN = 1 << 1
STICKYCMP = 1 << 4
STICKYERR = 1 << 5
READOK = 1 << 6
WDATAERR = 1 << 7
CDBGRSTREQ = 1 << 26
CDBGRSTACK = 1 << 27
CDBGPWRUPREQ = 1 << 28
CDBGPWRUPACK = 1 << 29
CSYSPWRUPREQ = 1 << 30
CSYSPWRUPACK = 1 << 31

# ABORT bit definitions
DAPABORT = 1 << 0
STKCMPCLR = 1 << 1
STKERRCLR = 1 << 2
WDERRCLR = 1 << 3
ORUNERRCLR = 1 << 4


@dataclass
class DPStatus:
    """Snapshot of DP state for diagnostics and unit tests."""

    dpidr: int
    ctrl_stat: int
    select: int
    rdbuff: int

    @property
    def apsel(self) -> int:
        return (self.select >> 24) & 0xFF

    @property
    def apbanksel(self) -> int:
        return (self.select >> 4) & 0x0F

    @property
    def dpbanksel(self) -> int:
        return self.select & 0x0F

    @property
    def dbg_powered_up(self) -> bool:
        return bool(self.ctrl_stat & CDBGPWRUPACK)

    @property
    def sys_powered_up(self) -> bool:
        return bool(self.ctrl_stat & CSYSPWRUPACK)


class DebugPort:
    """Minimal ARM ADIv5 SW-DP model.

    Handles DPIDR, ABORT, CTRL/STAT power-up handshake, SELECT, and RDBUFF,
    and routes AP accesses to the attached Access Ports by APSEL.
    """

    def __init__(self, dpidr: int, ap0: MemoryAccessPort) -> None:
        self.dpidr = dpidr & 0xFFFFFFFF
        self.aps: dict[int, MemoryAccessPort] = {0: ap0}
        self.ctrl_stat = 0x00000000
        self.dlcr = 0x00000040  # Default TURNROUND = 1 (bits 9:8 = 0)
        self.select = 0x00000000
        self.rdbuff = 0x00000000
        self.swd_connected = True

    @property
    def apsel(self) -> int:
        return (self.select >> 24) & 0xFF

    @property
    def apbanksel(self) -> int:
        return (self.select >> 4) & 0x0F

    @property
    def dpbanksel(self) -> int:
        return self.select & 0x0F

    def status(self) -> DPStatus:
        return DPStatus(
            dpidr=self.dpidr,
            ctrl_stat=self.ctrl_stat,
            select=self.select,
            rdbuff=self.rdbuff,
        )

    def reset_line(self) -> None:
        """Reset SWD line state (does not wipe target SRAM)."""
        self.select = 0
        self.ctrl_stat &= ~(STICKYERR | STICKYCMP | STICKYORUN | WDATAERR)
        self.rdbuff = 0

    def read_dp(self, reg_offset: int) -> int:
        """Read a DP register by byte offset (0x00, 0x04, 0x08, 0x0C)."""
        reg_offset &= 0x0C
        if reg_offset == DP_DPIDR:
            return self.dpidr
        if reg_offset == DP_CTRL_STAT:
            if self.dpbanksel == 1:
                return self.dlcr
            return self.ctrl_stat
        if reg_offset == DP_SELECT:
            # RESEND on read in ADIv5; return last RDBUFF.
            return self.rdbuff
        if reg_offset == DP_RDBUFF:
            return self.rdbuff
        return 0

    def write_dp(self, reg_offset: int, value: int) -> None:
        """Write a DP register by byte offset (0x00, 0x04, 0x08, 0x0C)."""
        reg_offset &= 0x0C
        value &= 0xFFFFFFFF

        if reg_offset == DP_ABORT:
            self.write_abort(value)
            return

        if reg_offset == DP_CTRL_STAT:
            if self.dpbanksel == 1:
                self.dlcr = value
                return

            # Preserve read-only sticky error flags (cleared only via ABORT).
            sticky_mask = STICKYERR | STICKYCMP | STICKYORUN | WDATAERR
            sticky = self.ctrl_stat & sticky_mask

            # Mirror power-up and debug reset requests into ACK bits immediately.
            new_val = (value & ~(CDBGPWRUPACK | CSYSPWRUPACK | CDBGRSTACK | sticky_mask)) | sticky
            if value & CDBGPWRUPREQ:
                new_val |= CDBGPWRUPACK
            if value & CSYSPWRUPREQ:
                new_val |= CSYSPWRUPACK
            if value & CDBGRSTREQ:
                new_val |= CDBGRSTACK
            self.ctrl_stat = new_val
            return

        if reg_offset == DP_SELECT:
            self.select = value
            return

        # DP_RDBUFF / TARGETSEL writes are ignored for single-drop targets.

    def write_abort(self, value: int) -> None:
        """Handle DP ABORT register writes (also invoked by DAP_WriteABORT)."""
        if value & STKERRCLR:
            self.ctrl_stat &= ~STICKYERR
        if value & STKCMPCLR:
            self.ctrl_stat &= ~STICKYCMP
        if value & WDERRCLR:
            self.ctrl_stat &= ~WDATAERR
        if value & ORUNERRCLR:
            self.ctrl_stat &= ~STICKYORUN

    def read_ap(self, reg_offset: int) -> int:
        """Read the currently selected AP register.

        Returns the actual (unposted) value, matching what CMSIS-DAP probe
        firmware places in DAP_Transfer responses (OpenOCD's cmsis_dap.c
        re-emulates SWD posted reads on the host side).
        """
        reg_offset &= 0x0C
        ap = self.aps.get(self.apsel)
        if ap is None:
            # Reading a non-existent AP returns 0 (e.g., IDR = 0x00000000).
            self.rdbuff = 0
            return 0

        if not (self.ctrl_stat & CDBGPWRUPACK):
            self.ctrl_stat |= STICKYERR
            self.rdbuff = 0
            return 0

        value = ap.read_reg(self.apbanksel, reg_offset)
        self.rdbuff = value
        return value

    def write_ap(self, reg_offset: int, value: int) -> None:
        """Write the currently selected AP register."""
        reg_offset &= 0x0C
        value &= 0xFFFFFFFF
        ap = self.aps.get(self.apsel)
        if ap is None:
            return
        if not (self.ctrl_stat & CDBGPWRUPACK):
            self.ctrl_stat |= STICKYERR
            return
        ap.write_reg(self.apbanksel, reg_offset, value)

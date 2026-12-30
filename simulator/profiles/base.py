"""Target profile definitions for the AutoDAP simulator.

IMPORTANT: These profiles live strictly inside `simulator/` and MUST NOT be
imported by `autodap/discovery.py` or `autodap/identify.py`. Discovery infers
target identity solely through observable SWD/ADIv5 debug transactions.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class TargetProfile:
    """Hardware parameters for a simulated ARM Cortex-M MCU."""

    key: str
    description: str
    dpidr: int
    ap_idr: int
    cpuid: int
    dbgmcu_idcode_addr: int
    dbgmcu_idcode: int
    flash_size_addr: int
    flash_size_kb: int
    flash_base: int
    sram_base: int
    sram_size_bytes: int
    mvfr0: int = 0x00000000
    mvfr1: int = 0x00000000
    rom_pidr0: int = 0xC3  # Synthetic/representative Cortex-M3 part byte
    rom_pidr1: int = 0xB4
    rom_pidr2: int = 0x0B
    rom_pidr3: int = 0x00
    initial_sram_words: dict[int, int] = field(
        default_factory=lambda: {
            # Clearly labeled synthetic SRAM contents for read verification.
            0x20000000: 0xDEADBEEF,
            0x20000004: 0x12345678,
            0x20000008: 0xCAFEBABE,
            0x2000000C: 0xA5A55A5A,
        }
    )
    initial_regs: dict[int, int] = field(
        default_factory=lambda: {
            # Clearly labeled synthetic core register snapshot.
            0: 0x00000001,  # r0
            1: 0x00000002,  # r1
            2: 0x00000003,  # r2
            3: 0x20000000,  # r3
            4: 0x00000004,  # r4
            5: 0x00000005,  # r5
            6: 0x00000006,  # r6
            7: 0x00000007,  # r7
            8: 0x00000008,  # r8
            9: 0x00000009,  # r9
            10: 0x0000000A,  # r10
            11: 0x0000000B,  # r11
            12: 0x0000000C,  # r12
            14: 0x08000121,  # lr
            15: 0x08000100,  # pc
            16: 0x01000000,  # xPSR (Thumb bit set)
            20: 0x00000000,  # CONTROL/FAULTMASK/BASEPRI/PRIMASK
        }
    )
    notes: str = ""

"""Simulated STM32F103C8 (Cortex-M3) target profile.

Documented register values:
  - DPIDR:         0x1BA01477 (SW-DP v1, STM32F10x / Cortex-M3)
  - AP IDR:        0x14770011 (ARM AHB-AP r1)
  - CPUID:         0x411FC231 (ARM Cortex-M3 r1p1, ARMv7-M)
  - DBGMCU_IDCODE: 0x10036410 at 0xE0042000 (RM0008: DEV_ID=0x410 medium-density, REV_ID=0x1003)
  - F_SIZE:        0x0040 (64 KB) at 0x1FFFF7E0 (RM0008)
  - SRAM:          20 KB at 0x20000000
  - MVFR0/MVFR1:   0x00000000 (no FPU on Cortex-M3)

Synthetic values:
  - SRAM initial words, core register snapshot, flash vector stub, ROM table PIDR bytes.
"""

from .base import TargetProfile

STM32F103_PROFILE = TargetProfile(
    key="stm32f103",
    description="Simulated STM32F103C8 (ARM Cortex-M3, Medium-Density)",
    dpidr=0x1BA01477,
    ap_idr=0x14770011,
    cpuid=0x411FC231,
    dbgmcu_idcode_addr=0xE0042000,
    dbgmcu_idcode=0x10036410,
    flash_size_addr=0x1FFFF7E0,
    flash_size_kb=64,
    flash_base=0x08000000,
    sram_base=0x20000000,
    sram_size_bytes=20 * 1024,
    mvfr0=0x00000000,
    mvfr1=0x00000000,
    rom_pidr0=0xC3,
    rom_pidr1=0xB4,
    rom_pidr2=0x0B,
    rom_pidr3=0x00,
    notes="Register IDs match ST RM0008 & ARM Cortex-M3 TRM; SRAM/core state is synthetic.",
)

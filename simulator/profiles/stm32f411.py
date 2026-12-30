"""Simulated STM32F411CE (Cortex-M4F) target profile.

Documented register values:
  - DPIDR:         0x2BA01477 (SW-DP v1, STM32F4xx / Cortex-M4)
  - AP IDR:        0x24770011 (ARM AHB-AP r2)
  - CPUID:         0x410FC241 (ARM Cortex-M4 r0p1, ARMv7E-M)
  - DBGMCU_IDCODE: 0x10006431 at 0xE0042000 (RM0383: DEV_ID=0x431 STM32F411xC/E, REV_ID=0x1000)
  - F_SIZE:        0x0200 (512 KB) at 0x1FFF7A22 (RM0383)
  - SRAM:          128 KB at 0x20000000
  - MVFR0/MVFR1:   0x10110021 / 0x11000011 (ARMv7E-M FPv4-SP single-precision FPU)

Synthetic values:
  - SRAM initial words, core register snapshot, flash vector stub, ROM table PIDR bytes.
"""

from .base import TargetProfile

STM32F411_PROFILE = TargetProfile(
    key="stm32f411",
    description="Simulated STM32F411CE (ARM Cortex-M4F)",
    dpidr=0x2BA01477,
    ap_idr=0x24770011,
    cpuid=0x410FC241,
    dbgmcu_idcode_addr=0xE0042000,
    dbgmcu_idcode=0x10006431,
    flash_size_addr=0x1FFF7A22,
    flash_size_kb=512,
    flash_base=0x08000000,
    sram_base=0x20000000,
    sram_size_bytes=128 * 1024,
    mvfr0=0x10110021,
    mvfr1=0x11000011,
    rom_pidr0=0xC4,
    rom_pidr1=0xB4,
    rom_pidr2=0x0B,
    rom_pidr3=0x00,
    notes="Register IDs match ST RM0383 & ARM Cortex-M4 TRM; SRAM/core state is synthetic.",
)

# AutoDAP Long-Term Roadmap

The items below are **future goals**, not implemented features of POC v0.1.0:

1. Physical CMSIS-DAP probe support (USB bulk / HID via `cmsis-dap backend auto`).
2. STM32F103 and STM32F411 physical hardware validation.
3. Direct CMSIS-DAP discovery without requiring OpenOCD for initial probing.
4. Full CoreSight ROM table & component tree enumeration (ITM, TPIU, ETM, CTI).
5. Broader MCU identification across families.
6. Manufacturer documentation retrieval (datasheets / reference manuals / errata).
7. CMSIS-SVD and CMSIS-Pack ingestion for register maps and flash loaders.
8. Real AI-assisted structured hardware description generation (validated before rendering).
9. Declarative flash programming engine (safe non-destructive description of sector layouts & sequences).
10. AI-generated OpenOCD flash drivers for unsupported MCUs.
11. Automated driver compilation and sandboxed validation.
12. Safe hardware-in-the-loop (HIL) regression testing.
13. Additional MCU manufacturers (NXP, Nordic, Microchip, ST, Renesas, Espressif).
14. RISC-V debug architecture support (Debug Module Spec v0.13 / v1.0).

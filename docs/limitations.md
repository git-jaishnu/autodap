# Current Limitations (POC v0.1.0)

1. **Simulated hardware only**: No physical debug probe or MCU has been tested with AutoDAP yet.
2. **No instruction execution**: The simulator models externally visible SWD/ADIv5/CoreSight debug registers and SRAM, not an ARM instruction set emulator.
3. **Synthetic state**: SRAM words (`0xDEADBEEF`, etc.), initial core register values, flash vector stub, and ROM table PIDR bytes are synthetic and labeled as such in `simulator/profiles/`.
4. **No flash programming or drivers**: Generated configs intentionally omit flash bank declarations, flash algorithms, and erase/program commands.
5. **Narrow identification database**: Only a small set of STM32F1 and STM32F4 `DBGMCU_IDCODE` `DEV_ID` entries are included. Non-STM32 MCUs fall back to `LOW` confidence core-only identification (`cortex_m`).
6. **Inherent silicon-ID ambiguity**: Debug registers cannot distinguish pinout/package variants (e.g., `STM32F411CE` vs `STM32F411RE` or `STM32F103C8` vs `STM32F103R8`). AutoDAP reports ambiguity explicitly.
7. **AI backend not active**: `autodap/ai_backend.py` defines the structured interface only; no LLM API client is bundled or executed in this POC.
8. **ARM Cortex-M / SWD only**: JTAG, RISC-V, Xtensa, and other architectures are out of scope for v0.1.0.

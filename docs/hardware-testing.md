# Physical Hardware Testing Guide (Future Validation)

AutoDAP is designed so the discovery, identification, generation, and validation layers talk only to OpenOCD's Tcl RPC port — meaning the virtual probe can later be replaced by a real CMSIS-DAP probe (e.g., DAPLink, CMSIS-DAP v2 on RP2040/STM32, or MCU-Link).

## Steps to Test on Real Hardware

1. Create a physical-probe bootstrap config (do **not** add `cmsis-dap backend tcp`):
   ```tcl
   adapter driver cmsis-dap
   transport select swd
   adapter speed 1000

   swd newdap unknown cpu
   dap create unknown.dap -tap unknown.cpu
   target create unknown.cpu cortex_m -dap unknown.dap

   bindto 127.0.0.1
   gdb port 3333
   telnet port 4444
   tcl port 6666
   ```
2. Start OpenOCD against your connected probe and target board (read-only; no flash erase):
   ```bash
   /home/jaishnu/openocd/src/openocd -s /home/jaishnu/openocd/tcl -f bootstrap_hw.cfg
   ```
3. Run AutoDAP discovery against the live Tcl RPC port:
   ```bash
   python main.py discover --tcl-port 6666 --output generated/hw_discovered.json
   ```
4. Generate a physical-probe configuration (`--dap-backend auto`):
   ```bash
   python main.py generate --input generated/hw_discovered.json --output generated/hw_target.cfg --dap-backend auto
   ```
5. Validate before use:
   ```bash
   python main.py validate --config generated/hw_target.cfg --description generated/hw_discovered.json
   ```

## Safety Checklist Before Physical Testing
- Confirm target logic voltage matches probe VTref (typically 3.3 V).
- Verify `SWDIO`, `SWCLK`, `GND` wiring; keep `NRST` optional for initial read-only discovery.
- Do **not** run flash erase/program commands until the target driver is independently verified.
- Keep `bindto 127.0.0.1` enabled.

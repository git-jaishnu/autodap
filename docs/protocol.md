# Wire Protocols (Verified from OpenOCD Source)

All framing details below were read directly from `/home/jaishnu/openocd` (`0.12.0+dev-03000-g3afb6b912`) without guessing.

## 1. CMSIS-DAP over TCP (`src/jtag/drivers/cmsis_dap_tcp.c`)

Every CMSIS-DAP request and response is wrapped in an 8-byte little-endian header:

| Offset | Size | Field | Value |
|---|---|---|---|
| `0` | 4 | `signature` | `0x00504144` (`"DAP\0"` → `44 41 50 00`) |
| `4` | 2 | `length` | Payload length in bytes (excludes header; max `1024`) |
| `6` | 1 | `packet_type` | `0x01` = Request, `0x02` = Response |
| `7` | 1 | `reserved` | `0x00` |

### Decoding the Previous Experiment's Initial Bytes

Observed raw bytes: `44 41 50 00 02 00 01 00 00 f0`

- `44 41 50 00` → signature `"DAP\0"` (`0x00504144`)
- `02 00` → payload length `2` bytes
- `01` → `DAP_PKT_TYPE_REQUEST`
- `00` → reserved
- `00 f0` → `CMD_DAP_INFO (0x00)` with `INFO_ID_CAPS (0xF0)`

### OpenOCD Configuration Directives

```tcl
adapter driver cmsis-dap
cmsis-dap backend tcp
cmsis-dap tcp host 127.0.0.1
cmsis-dap tcp port 4441
```

## 2. Posted AP Reads Quirk (`src/jtag/drivers/cmsis_dap.c`)

In `cmsis_dap_swd_read_process()`, OpenOCD assumes the CMSIS-DAP probe returns the **actual** (unposted) AP read value for each AP read slot inside `DAP_Transfer` / `DAP_TransferBlock`. OpenOCD then shifts AP and `DP_RDBUFF` reads through a host-side `last_read` variable to emulate SWD posted-read pipelining for `adi_v5_swd.c`.

Accordingly, `simulator/debug_port.py:read_ap()` returns the immediate AP register value and updates `rdbuff`, matching real CMSIS-DAP probe firmware behavior.

## 3. OpenOCD `DAP_Transfer` Request Byte Layout

From `cmsis_dap.c`: `command[idx++] = (cmd >> 1) & 0x0f;`

| Bit | Mask | Meaning |
|---|---|---|
| `0` | `0x01` | `APnDP` (`0` = DP, `1` = AP) |
| `1` | `0x02` | `RnW` (`0` = Write, `1` = Read) |
| `2` | `0x04` | `A2` |
| `3` | `0x08` | `A3` |

`addr = req & 0x0C` yields the byte offset (`0x00`, `0x04`, `0x08`, `0x0C`).

## 4. OpenOCD Tcl RPC Server (`src/server/tcl_server.c`)

- Commands sent as UTF-8 terminated by `0x1A` (Ctrl-Z).
- Responses received as UTF-8 terminated by `0x1A`.
- Optional async event lines (when `tcl notifications on`) also terminate with `\r\n\x1a` and are skipped by `OpenOCDRPCClient`.
- Example: `capture {unknown.dap dpreg 0x00}\x1a` → `0x1ba01477\x1a`.

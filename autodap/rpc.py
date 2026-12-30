"""Client for OpenOCD's Tcl RPC server (0x1A / Ctrl-Z delimited protocol).

Verified directly against OpenOCD source:
  /home/jaishnu/openocd/src/server/tcl_server.c
"""

from __future__ import annotations

import re
import socket

TCL_TERMINATOR = b"\x1a"
DEFAULT_TCL_HOST = "127.0.0.1"
DEFAULT_TCL_PORT = 6666


class OpenOCDRPCError(RuntimeError):
    """Raised on Tcl RPC transport or command execution errors."""


class OpenOCDRPCClient:
    """Minimal synchronous client for OpenOCD's localhost Tcl RPC interface."""

    def __init__(
        self,
        host: str = DEFAULT_TCL_HOST,
        port: int = DEFAULT_TCL_PORT,
        timeout: float = 5.0,
    ) -> None:
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError(f"OpenOCD RPC client must connect to localhost, got '{host}'")
        self.host = host
        self.port = port
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._rx_buf = bytearray()

    def connect(self) -> None:
        if self._sock is not None:
            return
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(self.timeout)
            self._sock = sock
            self._rx_buf.clear()
        except OSError as exc:
            raise OpenOCDRPCError(
                f"Failed to connect to OpenOCD Tcl RPC at {self.host}:{self.port}: {exc}"
            ) from exc

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        self._rx_buf.clear()

    def __enter__(self) -> OpenOCDRPCClient:
        self.connect()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def command(self, cmd: str) -> str:
        """Send a Tcl command and return its complete decoded response string."""
        if self._sock is None:
            raise OpenOCDRPCError("Not connected to OpenOCD Tcl RPC server")

        payload = cmd.encode("utf-8") + TCL_TERMINATOR
        try:
            self._sock.sendall(payload)
        except OSError as exc:
            raise OpenOCDRPCError(f"Failed sending command '{cmd}': {exc}") from exc

        while True:
            term_idx = self._rx_buf.find(TCL_TERMINATOR)
            if term_idx != -1:
                raw = bytes(self._rx_buf[:term_idx])
                del self._rx_buf[: term_idx + 1]
                text = raw.decode("utf-8", errors="replace").strip()
                # Skip asynchronous notification frames if notifications are enabled.
                if text.startswith("type target_"):
                    continue
                return text

            try:
                chunk = self._sock.recv(4096)
            except socket.timeout as exc:
                raise OpenOCDRPCError(
                    f"Timed out waiting for OpenOCD response to '{cmd}'"
                ) from exc
            except OSError as exc:
                raise OpenOCDRPCError(f"Socket error receiving response to '{cmd}': {exc}") from exc

            if not chunk:
                raise OpenOCDRPCError(
                    f"OpenOCD closed Tcl RPC connection during command '{cmd}'"
                )
            self._rx_buf.extend(chunk)

    def eval_capture(self, cmd: str) -> str:
        """Run a command inside OpenOCD `capture` so stdout output is returned."""
        return self.command(f"capture {{{cmd}}}")

    def read_u32(self, address: int) -> int:
        """Read a single 32-bit word from target memory via `read_memory`."""
        resp = self.command(f"read_memory 0x{address:08x} 32 1")
        match = re.search(r"0x[0-9a-fA-F]+|\b\d+\b", resp)
        if not match:
            raise OpenOCDRPCError(
                f"Unexpected response reading 32-bit word @ 0x{address:08x}: '{resp}'"
            )
        return int(match.group(0), 0)

    def read_u16(self, address: int) -> int:
        """Read a single 16-bit halfword from target memory via `read_memory`."""
        resp = self.command(f"read_memory 0x{address:08x} 16 1")
        match = re.search(r"0x[0-9a-fA-F]+|\b\d+\b", resp)
        if not match:
            raise OpenOCDRPCError(
                f"Unexpected response reading 16-bit halfword @ 0x{address:08x}: '{resp}'"
            )
        return int(match.group(0), 0)

    def read_memory_words(self, address: int, count: int) -> list[int]:
        """Read `count` consecutive 32-bit words from target memory."""
        resp = self.command(f"read_memory 0x{address:08x} 32 {count}")
        tokens = re.findall(r"0x[0-9a-fA-F]+|\b\d+\b", resp)
        if len(tokens) < count:
            raise OpenOCDRPCError(
                f"Expected {count} words @ 0x{address:08x}, got '{resp}'"
            )
        return [int(t, 0) for t in tokens[:count]]

    def current_target(self) -> str:
        return self.command("target current")

    def target_state(self) -> str:
        return self.command("[target current] curstate")

    def halt(self) -> str:
        return self.command("halt")

    def resume(self) -> str:
        return self.command("resume")

    def read_reg(self, reg_name: str) -> int:
        resp = self.command(f"get_reg {{{reg_name}}}")
        match = re.search(r"0x[0-9a-fA-F]+", resp)
        if not match:
            raise OpenOCDRPCError(f"Could not parse register '{reg_name}' from '{resp}'")
        return int(match.group(0), 16)

    def read_dpidr(self) -> int:
        """Query the active DAP's DPIDR via OpenOCD's `<dap> dpreg 0x00` command."""
        dap_names = self.command("dap names").split()
        if not dap_names:
            raise OpenOCDRPCError("No DAP instances reported by OpenOCD")
        dap_name = dap_names[0]
        resp = self.eval_capture(f"{dap_name} dpreg 0x00")
        match = re.search(r"0x[0-9a-fA-F]+", resp)
        if not match:
            raise OpenOCDRPCError(f"Could not parse DPIDR from '{resp}'")
        return int(match.group(0), 16)

    def read_dap_apreg(self, ap_num: int, reg_offset: int) -> int:
        """Read an AP register (e.g., IDR at 0xFC, BASE at 0xF8) via OpenOCD."""
        dap_names = self.command("dap names").split()
        if not dap_names:
            raise OpenOCDRPCError("No DAP instances reported by OpenOCD")
        dap_name = dap_names[0]
        resp = self.eval_capture(f"{dap_name} apreg {ap_num} 0x{reg_offset:02x}")
        match = re.search(r"0x[0-9a-fA-F]+", resp)
        if not match:
            raise OpenOCDRPCError(
                f"Could not parse AP{ap_num} reg 0x{reg_offset:02x} from '{resp}'"
            )
        return int(match.group(0), 16)

    def shutdown_server(self) -> None:
        try:
            self.command("shutdown")
        except OpenOCDRPCError:
            pass

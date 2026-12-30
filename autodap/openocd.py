"""Process manager for running the real OpenOCD executable cleanly."""

from __future__ import annotations

import socket
import subprocess
import time
from pathlib import Path

from .rpc import DEFAULT_TCL_HOST, DEFAULT_TCL_PORT, OpenOCDRPCClient, OpenOCDRPCError

DEFAULT_OPENOCD_BIN = Path("/home/jaishnu/openocd/src/openocd")
DEFAULT_OPENOCD_SCRIPTS = Path("/home/jaishnu/openocd/tcl")


class OpenOCDStartupError(RuntimeError):
    """Raised when OpenOCD fails to start or become ready."""


class OpenOCDProcess:
    """Owns and manages a single OpenOCD subprocess."""

    def __init__(
        self,
        config_path: str | Path,
        log_path: str | Path | None = None,
        openocd_bin: str | Path = DEFAULT_OPENOCD_BIN,
        scripts_dir: str | Path = DEFAULT_OPENOCD_SCRIPTS,
        tcl_host: str = DEFAULT_TCL_HOST,
        tcl_port: int = DEFAULT_TCL_PORT,
        dap_port: int | None = None,
        gdb_port: int | None = None,
        telnet_port: int | None = None,
        extra_commands: list[str] | None = None,
        debug_level: int = 2,
    ) -> None:
        self.config_path = Path(config_path)
        self.log_path = Path(log_path) if log_path else None
        self.openocd_bin = Path(openocd_bin)
        self.scripts_dir = Path(scripts_dir)
        self.tcl_host = tcl_host
        self.tcl_port = tcl_port
        self.dap_port = dap_port
        self.gdb_port = gdb_port
        self.telnet_port = telnet_port
        self.extra_commands = list(extra_commands or [])
        self.debug_level = debug_level

        self._proc: subprocess.Popen[bytes] | None = None
        self._log_file = None

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc else None

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _build_command(self) -> list[str]:
        if not self.openocd_bin.exists():
            raise OpenOCDStartupError(f"OpenOCD binary not found: {self.openocd_bin}")
        if not self.config_path.exists():
            raise OpenOCDStartupError(f"OpenOCD config not found: {self.config_path}")

        cmd = [
            str(self.openocd_bin),
            "-s",
            str(self.scripts_dir),
            "-d" + str(self.debug_level),
            "-f",
            str(self.config_path),
        ]
        # Allow callers/tests to override ports cleanly via -c commands after -f.
        if self.dap_port is not None:
            cmd.extend(["-c", f"cmsis-dap tcp port {self.dap_port}"])
        if self.gdb_port is not None:
            cmd.extend(["-c", f"gdb port {self.gdb_port}"])
        if self.telnet_port is not None:
            cmd.extend(["-c", f"telnet port {self.telnet_port}"])
        cmd.extend(["-c", f"tcl port {self.tcl_port}"])
        for extra in self.extra_commands:
            cmd.extend(["-c", extra])
        return cmd

    def read_log(self) -> str:
        if self.log_path and self.log_path.exists():
            return self.log_path.read_text(encoding="utf-8", errors="replace")
        return ""

    def start(self, ready_timeout: float = 10.0) -> None:
        """Start OpenOCD and wait until its Tcl RPC port accepts commands."""
        if self.is_running:
            return

        cmd = self._build_command()
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log_file = open(self.log_path, "wb")
            stdout_dest = self._log_file
            stderr_dest = subprocess.STDOUT
        else:
            stdout_dest = subprocess.PIPE
            stderr_dest = subprocess.STDOUT

        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=stdout_dest,
                stderr=stderr_dest,
                stdin=subprocess.DEVNULL,
            )
        except OSError as exc:
            self._close_log()
            raise OpenOCDStartupError(f"Failed launching OpenOCD: {exc}") from exc

        deadline = time.monotonic() + ready_timeout
        last_err: str | None = None

        while time.monotonic() < deadline:
            exit_code = self._proc.poll()
            if exit_code is not None:
                output = self._capture_remaining_output()
                self.stop()
                raise OpenOCDStartupError(
                    f"OpenOCD exited prematurely with code {exit_code}.\n{output}"
                )

            try:
                with socket.create_connection((self.tcl_host, self.tcl_port), timeout=0.3):
                    pass
                # Confirm Tcl RPC server actually answers commands.
                with OpenOCDRPCClient(self.tcl_host, self.tcl_port, timeout=2.0) as rpc:
                    rpc.command("version")
                return
            except (OSError, OpenOCDRPCError) as exc:
                last_err = str(exc)
                time.sleep(0.1)

        output = self.read_log()
        self.stop()
        raise OpenOCDStartupError(
            f"OpenOCD did not become ready on {self.tcl_host}:{self.tcl_port} "
            f"within {ready_timeout:.1f}s (last error: {last_err}).\n{output}"
        )

    def _capture_remaining_output(self) -> str:
        if self.log_path:
            self._flush_log()
            return self.read_log()
        if self._proc and self._proc.stdout:
            return self._proc.stdout.read().decode("utf-8", errors="replace")
        return ""

    def _flush_log(self) -> None:
        if self._log_file is not None:
            try:
                self._log_file.flush()
            except OSError:
                pass

    def _close_log(self) -> None:
        if self._log_file is not None:
            try:
                self._log_file.close()
            except OSError:
                pass
            self._log_file = None

    def stop(self, timeout: float = 3.0) -> None:
        """Cleanly shut down ONLY the OpenOCD process owned by this instance."""
        proc = self._proc
        if proc is None:
            self._close_log()
            return

        if proc.poll() is None:
            # Try graceful Tcl RPC shutdown first.
            try:
                with OpenOCDRPCClient(self.tcl_host, self.tcl_port, timeout=1.0) as rpc:
                    rpc.shutdown_server()
            except OpenOCDRPCError:
                pass

            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2.0)

        self._proc = None
        self._close_log()

    def __enter__(self) -> OpenOCDProcess:
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

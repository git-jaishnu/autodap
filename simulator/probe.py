"""Virtual CMSIS-DAP v2 TCP probe server compatible with OpenOCD's tcp backend.

Binds strictly to localhost (127.0.0.1). Exposes NO target-identifying metadata
in DAP_Info strings so AutoDAP discovery must interrogate the simulated ARM
debug hardware via SWD/ADIv5 transfers.
"""

from __future__ import annotations

import logging
import socket
import struct
import threading
import time
from collections import Counter, deque
from pathlib import Path

from .access_port import MemoryAccessPort
from .debug_port import DebugPort
from .profiles import get_profile
from .protocol import (
    CMSIS_DAP_DEFAULT_PORT,
    CMSIS_DAP_MAX_PACKET_SIZE,
    CMD_DAP_CONNECT,
    CMD_DAP_DELAY,
    CMD_DAP_DISCONNECT,
    CMD_DAP_INFO,
    CMD_DAP_LED,
    CMD_DAP_RESET_TARGET,
    CMD_DAP_SWD_CONFIGURE,
    CMD_DAP_SWD_SEQUENCE,
    CMD_DAP_SWJ_CLOCK,
    CMD_DAP_SWJ_PINS,
    CMD_DAP_SWJ_SEQ,
    CMD_DAP_TFER,
    CMD_DAP_TFER_ABORT,
    CMD_DAP_TFER_BLOCK,
    CMD_DAP_TFER_CONFIGURE,
    CMD_DAP_WRITE_ABORT,
    CONNECT_DEFAULT,
    CONNECT_SWD,
    DAP_ERROR,
    DAP_OK,
    DAP_PKT_TYPE_REQUEST,
    DAP_PKT_TYPE_RESPONSE,
    INFO_CAPS_SWD,
    INFO_ID_CAPS,
    INFO_ID_FW_VER,
    INFO_ID_PKT_CNT,
    INFO_ID_PKT_SZ,
    INFO_ID_PRODUCT,
    INFO_ID_PRODUCT_FW_VER,
    INFO_ID_SERNUM,
    INFO_ID_SWO_BUF_SZ,
    INFO_ID_TB_NAME,
    INFO_ID_TB_VEND,
    INFO_ID_TD_NAME,
    INFO_ID_TD_VEND,
    INFO_ID_VENDOR,
    ProtocolError,
    SWD_ACK_OK,
    SWJ_PIN_SRST,
    SWJ_PIN_TCK,
    SWJ_PIN_TDI,
    SWJ_PIN_TDO,
    SWJ_PIN_TMS,
    SWJ_PIN_TRST,
    TFER_APnDP,
    TFER_RnW,
    command_name,
    encode_frame,
    recv_frame,
)
from .target import SimulatedTarget

LOCALHOST = "127.0.0.1"


class CMSISDAPCommandHandler:
    """Stateless-framing / stateful-DAP command dispatcher for OpenOCD."""

    def __init__(
        self,
        dp: DebugPort,
        target: SimulatedTarget,
        packet_size: int = CMSIS_DAP_MAX_PACKET_SIZE,
        packet_count: int = 1,
    ) -> None:
        self.dp = dp
        self.target = target
        self.packet_size = packet_size
        self.packet_count = packet_count
        self.connected_mode = 0
        self.swj_clock_hz = 1_000_000
        self.pins = SWJ_PIN_SRST | SWJ_PIN_TRST | SWJ_PIN_TMS | SWJ_PIN_TCK | SWJ_PIN_TDI | SWJ_PIN_TDO
        self.tfer_idle_cycles = 0
        self.tfer_wait_retry = 64
        self.tfer_match_retry = 0
        self.swd_cfg = 0
        self.command_counts: Counter[str] = Counter()

    def handle_packet(self, payload: bytes) -> bytes:
        """Process one raw CMSIS-DAP command payload and return its response payload."""
        if not payload:
            return bytes([DAP_ERROR])

        cmd_id = payload[0]
        self.command_counts[command_name(cmd_id)] += 1

        if cmd_id == CMD_DAP_INFO:
            return self._handle_info(payload)
        if cmd_id == CMD_DAP_LED:
            return bytes([CMD_DAP_LED, DAP_OK])
        if cmd_id == CMD_DAP_CONNECT:
            return self._handle_connect(payload)
        if cmd_id == CMD_DAP_DISCONNECT:
            self.connected_mode = 0
            return bytes([CMD_DAP_DISCONNECT, DAP_OK])
        if cmd_id == CMD_DAP_TFER_CONFIGURE:
            return self._handle_tfer_configure(payload)
        if cmd_id == CMD_DAP_TFER:
            return self._handle_transfer(payload)
        if cmd_id == CMD_DAP_TFER_BLOCK:
            return self._handle_transfer_block(payload)
        if cmd_id == CMD_DAP_TFER_ABORT:
            return bytes([CMD_DAP_TFER_ABORT, DAP_OK])
        if cmd_id == CMD_DAP_WRITE_ABORT:
            return self._handle_write_abort(payload)
        if cmd_id == CMD_DAP_DELAY:
            return bytes([CMD_DAP_DELAY, DAP_OK])
        if cmd_id == CMD_DAP_RESET_TARGET:
            self.target.reset_target()
            return bytes([CMD_DAP_RESET_TARGET, DAP_OK, 0x01])
        if cmd_id == CMD_DAP_SWJ_PINS:
            return self._handle_swj_pins(payload)
        if cmd_id == CMD_DAP_SWJ_CLOCK:
            return self._handle_swj_clock(payload)
        if cmd_id == CMD_DAP_SWJ_SEQ:
            return self._handle_swj_sequence(payload)
        if cmd_id == CMD_DAP_SWD_CONFIGURE:
            if len(payload) >= 2:
                self.swd_cfg = payload[1]
            return bytes([CMD_DAP_SWD_CONFIGURE, DAP_OK])
        if cmd_id == CMD_DAP_SWD_SEQUENCE:
            return self._handle_swd_sequence(payload)

        return bytes([DAP_ERROR])

    def _info_bytes(self, data: bytes) -> bytes:
        return bytes([CMD_DAP_INFO, len(data)]) + data

    def _info_str(self, text: str) -> bytes:
        raw = text.encode("ascii")
        # CMSIS-DAP strings include NUL terminator when non-empty; OpenOCD tolerates both.
        if not raw:
            return bytes([CMD_DAP_INFO, 0])
        raw_nul = raw + b"\x00"
        return bytes([CMD_DAP_INFO, len(raw_nul)]) + raw_nul

    def _handle_info(self, payload: bytes) -> bytes:
        if len(payload) < 2:
            return bytes([CMD_DAP_INFO, 0])
        info_id = payload[1]
        if info_id == INFO_ID_VENDOR:
            return self._info_str("AutoDAP")
        if info_id == INFO_ID_PRODUCT:
            return self._info_str("AutoDAP Virtual CMSIS-DAP Probe")
        if info_id == INFO_ID_SERNUM:
            return self._info_str("ADAP-SIM-0001")
        if info_id == INFO_ID_FW_VER:
            return self._info_str("2.1.0")
        if info_id == INFO_ID_PRODUCT_FW_VER:
            return self._info_str("0.1.0-sim")
        # Deliberately omit target/board metadata so discovery cannot cheat.
        if info_id in (INFO_ID_TD_VEND, INFO_ID_TD_NAME, INFO_ID_TB_VEND, INFO_ID_TB_NAME):
            return self._info_str("")
        if info_id == INFO_ID_CAPS:
            return self._info_bytes(bytes([INFO_CAPS_SWD]))
        if info_id == INFO_ID_PKT_CNT:
            return self._info_bytes(bytes([self.packet_count]))
        if info_id == INFO_ID_PKT_SZ:
            return self._info_bytes(struct.pack("<H", self.packet_size))
        if info_id == INFO_ID_SWO_BUF_SZ:
            return self._info_bytes(struct.pack("<I", 0))
        return bytes([CMD_DAP_INFO, 0])

    def _handle_connect(self, payload: bytes) -> bytes:
        req_mode = payload[1] if len(payload) >= 2 else CONNECT_DEFAULT
        if req_mode in (CONNECT_DEFAULT, CONNECT_SWD):
            self.connected_mode = CONNECT_SWD
            return bytes([CMD_DAP_CONNECT, CONNECT_SWD])
        return bytes([CMD_DAP_CONNECT, 0])

    def _handle_tfer_configure(self, payload: bytes) -> bytes:
        if len(payload) < 6:
            return bytes([CMD_DAP_TFER_CONFIGURE, DAP_ERROR])
        self.tfer_idle_cycles = payload[1]
        self.tfer_wait_retry, self.tfer_match_retry = struct.unpack_from("<HH", payload, 2)
        return bytes([CMD_DAP_TFER_CONFIGURE, DAP_OK])

    def _handle_write_abort(self, payload: bytes) -> bytes:
        if len(payload) < 6:
            return bytes([CMD_DAP_WRITE_ABORT, DAP_ERROR])
        # payload[1] = DAP index (ignored)
        (abort_val,) = struct.unpack_from("<I", payload, 2)
        self.dp.write_abort(abort_val)
        return bytes([CMD_DAP_WRITE_ABORT, DAP_OK])

    def _handle_swj_pins(self, payload: bytes) -> bytes:
        if len(payload) < 7:
            return bytes([CMD_DAP_SWJ_PINS, self.pins])
        output, select, _wait_us = struct.unpack_from("<BBI", payload, 1)
        prev_srst = bool(self.pins & SWJ_PIN_SRST)
        self.pins = (self.pins & ~select) | (output & select)
        now_srst = bool(self.pins & SWJ_PIN_SRST)
        # Active-low nRESET assertion (falling edge) resets target.
        if prev_srst and not now_srst:
            self.target.reset_target()
        return bytes([CMD_DAP_SWJ_PINS, self.pins])

    def _handle_swj_clock(self, payload: bytes) -> bytes:
        if len(payload) < 5:
            return bytes([CMD_DAP_SWJ_CLOCK, DAP_ERROR])
        (clock_hz,) = struct.unpack_from("<I", payload, 1)
        if clock_hz == 0:
            return bytes([CMD_DAP_SWJ_CLOCK, DAP_ERROR])
        self.swj_clock_hz = clock_hz
        return bytes([CMD_DAP_SWJ_CLOCK, DAP_OK])

    def _handle_swj_sequence(self, payload: bytes) -> bytes:
        if len(payload) < 2:
            return bytes([CMD_DAP_SWJ_SEQ, DAP_ERROR])
        bit_count = payload[1]
        if bit_count == 0:
            bit_count = 256
        byte_count = (bit_count + 7) // 8
        seq_data = payload[2 : 2 + byte_count]
        # Treat >= 50 consecutive 1-bits (line reset) as resetting SWD line state.
        if len(seq_data) >= 7 and seq_data[:6] == b"\xFF\xFF\xFF\xFF\xFF\xFF":
            self.dp.reset_line()
        return bytes([CMD_DAP_SWJ_SEQ, DAP_OK])

    def _handle_swd_sequence(self, payload: bytes) -> bytes:
        if len(payload) < 2:
            return bytes([CMD_DAP_SWD_SEQUENCE, DAP_ERROR])
        seq_count = payload[1]
        idx = 2
        resp = bytearray([CMD_DAP_SWD_SEQUENCE, DAP_OK])
        for _ in range(seq_count):
            if idx >= len(payload):
                return bytes([CMD_DAP_SWD_SEQUENCE, DAP_ERROR])
            info = payload[idx]
            idx += 1
            is_input = bool(info & 0x80)
            tck_cycles = info & 0x3F
            if tck_cycles == 0:
                tck_cycles = 64
            n_bytes = (tck_cycles + 7) // 8
            if is_input:
                resp.extend(b"\x00" * n_bytes)
            else:
                idx += n_bytes
        return bytes(resp)

    def _handle_transfer(self, payload: bytes) -> bytes:
        if len(payload) < 3:
            return bytes([CMD_DAP_TFER, 0, SWD_ACK_FAULT])
        # payload[1] = DAP index (ignored)
        transfer_count = payload[2]
        idx = 3
        completed = 0
        read_words = bytearray()

        for _ in range(transfer_count):
            if idx >= len(payload):
                break
            req = payload[idx]
            idx += 1
            is_ap = bool(req & TFER_APnDP)
            is_read = bool(req & TFER_RnW)
            reg_offset = req & 0x0C

            if is_read:
                value = self.dp.read_ap(reg_offset) if is_ap else self.dp.read_dp(reg_offset)
                read_words.extend(struct.pack("<I", value & 0xFFFFFFFF))
            else:
                if idx + 4 > len(payload):
                    break
                (value,) = struct.unpack_from("<I", payload, idx)
                idx += 4
                if is_ap:
                    self.dp.write_ap(reg_offset, value)
                else:
                    self.dp.write_dp(reg_offset, value)
            completed += 1

        return bytes([CMD_DAP_TFER, completed, SWD_ACK_OK]) + bytes(read_words)

    def _handle_transfer_block(self, payload: bytes) -> bytes:
        if len(payload) < 5:
            return bytes([CMD_DAP_TFER_BLOCK, 0, 0, SWD_ACK_FAULT])
        # payload[1] = DAP index (ignored)
        (transfer_count,) = struct.unpack_from("<H", payload, 2)
        req = payload[4]
        is_ap = bool(req & TFER_APnDP)
        is_read = bool(req & TFER_RnW)
        reg_offset = req & 0x0C

        idx = 5
        completed = 0
        read_words = bytearray()

        for _ in range(transfer_count):
            if is_read:
                value = self.dp.read_ap(reg_offset) if is_ap else self.dp.read_dp(reg_offset)
                read_words.extend(struct.pack("<I", value & 0xFFFFFFFF))
            else:
                if idx + 4 > len(payload):
                    break
                (value,) = struct.unpack_from("<I", payload, idx)
                idx += 4
                if is_ap:
                    self.dp.write_ap(reg_offset, value)
                else:
                    self.dp.write_dp(reg_offset, value)
            completed += 1

        header = struct.pack("<BHB", CMD_DAP_TFER_BLOCK, completed, SWD_ACK_OK)
        return header + bytes(read_words)


class VirtualCMSISProbe:
    """Localhost TCP server exposing a simulated ARM target over CMSIS-DAP v2 TCP."""

    def __init__(
        self,
        target_name: str = "stm32f103",
        host: str = LOCALHOST,
        port: int = CMSIS_DAP_DEFAULT_PORT,
        log_packets: bool = False,
        log_path: str | Path | None = None,
        socket_timeout: float = 0.5,
    ) -> None:
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError(f"Virtual probe must bind to localhost, got '{host}'")

        self.target_name = target_name
        self.host = host
        self.requested_port = port
        self.bound_port = port
        self.socket_timeout = socket_timeout
        self.log_packets = log_packets
        self.log_path = Path(log_path) if log_path else None

        profile = get_profile(target_name)
        self.target = SimulatedTarget(profile)
        self.ap0 = MemoryAccessPort(self.target, idr=profile.ap_idr)
        self.dp = DebugPort(dpidr=profile.dpidr, ap0=self.ap0)
        self.handler = CMSISDAPCommandHandler(self.dp, self.target)

        self._server_sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._client_socks: set[socket.socket] = set()
        self._clients_lock = threading.Lock()
        self.packet_count = 0
        self.recent_packets: deque[str] = deque(maxlen=200)
        self._logger = self._setup_logger()

    def _setup_logger(self) -> logging.Logger:
        logger = logging.getLogger(f"autodap.probe.{id(self)}")
        logger.setLevel(logging.DEBUG if (self.log_packets or self.log_path) else logging.WARNING)
        logger.propagate = False
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            fh = logging.FileHandler(self.log_path, encoding="utf-8")
            fh.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            logger.addHandler(fh)
        return logger

    def start(self) -> None:
        """Bind localhost TCP socket and start accepting OpenOCD connections."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.requested_port))
        srv.listen(4)
        srv.settimeout(self.socket_timeout)
        self.bound_port = srv.getsockname()[1]
        self._server_sock = srv

        self._thread = threading.Thread(
            target=self._accept_loop,
            name="autodap-virtual-probe",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Gracefully close all client sockets and shut down the server."""
        self._stop_event.set()
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except OSError:
                pass
            self._server_sock = None

        with self._clients_lock:
            for cs in list(self._client_socks):
                try:
                    cs.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    cs.close()
                except OSError:
                    pass
            self._client_socks.clear()

        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None

        for h in list(self._logger.handlers):
            h.close()
            self._logger.removeHandler(h)

    def __enter__(self) -> VirtualCMSISProbe:
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    def _log_pkt(self, direction: str, payload: bytes) -> None:
        cmd = command_name(payload[0]) if payload else "EMPTY"
        line = f"{direction} {cmd} ({len(payload)}B): {payload[:32].hex(' ')}"
        self.recent_packets.append(line)
        if self.log_packets or self.log_path:
            self._logger.debug(line)

    def _accept_loop(self) -> None:
        srv = self._server_sock
        if srv is None:
            return
        while not self._stop_event.is_set():
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            conn.settimeout(self.socket_timeout)
            with self._clients_lock:
                self._client_socks.add(conn)
            t = threading.Thread(
                target=self._serve_client,
                args=(conn, addr),
                daemon=True,
            )
            t.start()

    def _serve_client(self, conn: socket.socket, addr: tuple[str, int]) -> None:
        self._logger.debug("Client connected from %s:%s", addr[0], addr[1])
        try:
            while not self._stop_event.is_set():
                try:
                    frame = recv_frame(conn)
                except socket.timeout:
                    continue
                except (EOFError, ProtocolError, OSError) as exc:
                    self._logger.debug("Client read ended: %s", exc)
                    break

                if frame is None:
                    break
                if frame.packet_type != DAP_PKT_TYPE_REQUEST:
                    self._logger.debug("Ignoring non-request packet_type=0x%02x", frame.packet_type)
                    continue

                self.packet_count += 1
                self._log_pkt("RX", frame.payload)
                resp_payload = self.handler.handle_packet(frame.payload)
                self._log_pkt("TX", resp_payload)
                conn.sendall(encode_frame(resp_payload, packet_type=DAP_PKT_TYPE_RESPONSE))
        finally:
            with self._clients_lock:
                self._client_socks.discard(conn)
            try:
                conn.close()
            except OSError:
                pass
            self._logger.debug("Client disconnected: %s:%s", addr[0], addr[1])


def main() -> None:
    """Allow running the virtual probe standalone for debugging."""
    import argparse

    parser = argparse.ArgumentParser(description="AutoDAP Virtual CMSIS-DAP TCP Probe")
    parser.add_argument("--target", default="stm32f103", choices=["stm32f103", "stm32f411"])
    parser.add_argument("--port", type=int, default=CMSIS_DAP_DEFAULT_PORT)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    probe = VirtualCMSISProbe(
        target_name=args.target,
        port=args.port,
        log_packets=args.verbose,
    )
    probe.start()
    print(f"Virtual CMSIS-DAP probe ({args.target}) listening on 127.0.0.1:{probe.bound_port}")
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        probe.stop()


if __name__ == "__main__":
    main()

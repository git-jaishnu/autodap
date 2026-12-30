"""CMSIS-DAP v2 TCP wire protocol constants and framing helpers.

Verified directly against OpenOCD source:
  /home/jaishnu/openocd/src/jtag/drivers/cmsis_dap_tcp.c
  /home/jaishnu/openocd/src/jtag/drivers/cmsis_dap.c
"""

from __future__ import annotations

import socket
import struct
from dataclasses import dataclass

# Header format from cmsis_dap_tcp.c:
#   uint32_t signature;   // 0x00504144 ("DAP\0" LE: 44 41 50 00)
#   uint16_t length;      // payload length, NOT including 8-byte header
#   uint8_t  packet_type; // 0x01 = request, 0x02 = response
#   uint8_t  reserved;    // 0x00
TCP_HEADER_STRUCT = struct.Struct("<IHBB")
TCP_HEADER_SIZE = TCP_HEADER_STRUCT.size  # 8 bytes

DAP_PKT_HDR_SIGNATURE = 0x00504144
DAP_PKT_TYPE_REQUEST = 0x01
DAP_PKT_TYPE_RESPONSE = 0x02

CMSIS_DAP_DEFAULT_PORT = 4441
CMSIS_DAP_MAX_PACKET_SIZE = 1024

# General CMSIS-DAP commands
CMD_DAP_INFO = 0x00
CMD_DAP_LED = 0x01
CMD_DAP_CONNECT = 0x02
CMD_DAP_DISCONNECT = 0x03
CMD_DAP_TFER_CONFIGURE = 0x04
CMD_DAP_TFER = 0x05
CMD_DAP_TFER_BLOCK = 0x06
CMD_DAP_TFER_ABORT = 0x07
CMD_DAP_WRITE_ABORT = 0x08
CMD_DAP_DELAY = 0x09
CMD_DAP_RESET_TARGET = 0x0A

# Common SWJ commands
CMD_DAP_SWJ_PINS = 0x10
CMD_DAP_SWJ_CLOCK = 0x11
CMD_DAP_SWJ_SEQ = 0x12

# SWD commands
CMD_DAP_SWD_CONFIGURE = 0x13
CMD_DAP_SWD_SEQUENCE = 0x1D

# DAP_Info IDs
INFO_ID_VENDOR = 0x01
INFO_ID_PRODUCT = 0x02
INFO_ID_SERNUM = 0x03
INFO_ID_FW_VER = 0x04
INFO_ID_TD_VEND = 0x05
INFO_ID_TD_NAME = 0x06
INFO_ID_TB_VEND = 0x07
INFO_ID_TB_NAME = 0x08
INFO_ID_PRODUCT_FW_VER = 0x09
INFO_ID_CAPS = 0xF0
INFO_ID_SWO_BUF_SZ = 0xFD
INFO_ID_PKT_CNT = 0xFE
INFO_ID_PKT_SZ = 0xFF

# DAP_Info Capabilities bits
INFO_CAPS_SWD = 1 << 0
INFO_CAPS_JTAG = 1 << 1

# DAP_Connect modes
CONNECT_DEFAULT = 0x00
CONNECT_SWD = 0x01
CONNECT_JTAG = 0x02

# Status codes
DAP_OK = 0x00
DAP_ERROR = 0xFF

# SWD Transfer ACK values (bits [2:0])
SWD_ACK_OK = 0x01
SWD_ACK_WAIT = 0x02
SWD_ACK_FAULT = 0x04

# Transfer request byte bits (cmsis_dap.c: (cmd >> 1) & 0x0f)
TFER_APnDP = 1 << 0
TFER_RnW = 1 << 1
TFER_A2 = 1 << 2
TFER_A3 = 1 << 3
TFER_VALUE_MATCH = 1 << 4
TFER_MATCH_MASK = 1 << 5

# SWJ pin bits
SWJ_PIN_TCK = 1 << 0
SWJ_PIN_TMS = 1 << 1
SWJ_PIN_TDI = 1 << 2
SWJ_PIN_TDO = 1 << 3
SWJ_PIN_TRST = 1 << 5
SWJ_PIN_SRST = 1 << 7

COMMAND_NAMES: dict[int, str] = {
    CMD_DAP_INFO: "DAP_Info",
    CMD_DAP_LED: "DAP_LED",
    CMD_DAP_CONNECT: "DAP_Connect",
    CMD_DAP_DISCONNECT: "DAP_Disconnect",
    CMD_DAP_TFER_CONFIGURE: "DAP_TransferConfigure",
    CMD_DAP_TFER: "DAP_Transfer",
    CMD_DAP_TFER_BLOCK: "DAP_TransferBlock",
    CMD_DAP_TFER_ABORT: "DAP_TransferAbort",
    CMD_DAP_WRITE_ABORT: "DAP_WriteABORT",
    CMD_DAP_DELAY: "DAP_Delay",
    CMD_DAP_RESET_TARGET: "DAP_ResetTarget",
    CMD_DAP_SWJ_PINS: "DAP_SWJ_Pins",
    CMD_DAP_SWJ_CLOCK: "DAP_SWJ_Clock",
    CMD_DAP_SWJ_SEQ: "DAP_SWJ_Sequence",
    CMD_DAP_SWD_CONFIGURE: "DAP_SWD_Configure",
    CMD_DAP_SWD_SEQUENCE: "DAP_SWD_Sequence",
}


class ProtocolError(ValueError):
    """Raised when a CMSIS-DAP TCP packet is malformed."""


@dataclass(frozen=True)
class DAPTCPFrame:
    """Decoded CMSIS-DAP TCP frame."""

    packet_type: int
    payload: bytes
    reserved: int = 0

    def encode(self) -> bytes:
        return encode_frame(self.payload, packet_type=self.packet_type, reserved=self.reserved)


def encode_frame(
    payload: bytes,
    packet_type: int = DAP_PKT_TYPE_RESPONSE,
    reserved: int = 0,
) -> bytes:
    """Wrap a CMSIS-DAP payload in the 8-byte OpenOCD TCP backend header."""
    if len(payload) > CMSIS_DAP_MAX_PACKET_SIZE:
        raise ProtocolError(
            f"Payload length {len(payload)} exceeds maximum {CMSIS_DAP_MAX_PACKET_SIZE}"
        )
    header = TCP_HEADER_STRUCT.pack(
        DAP_PKT_HDR_SIGNATURE,
        len(payload),
        packet_type & 0xFF,
        reserved & 0xFF,
    )
    return header + payload


def decode_header(raw: bytes) -> tuple[int, int, int, int]:
    """Decode and validate an 8-byte CMSIS-DAP TCP packet header."""
    if len(raw) != TCP_HEADER_SIZE:
        raise ProtocolError(f"Expected {TCP_HEADER_SIZE}-byte header, got {len(raw)}")
    signature, length, packet_type, reserved = TCP_HEADER_STRUCT.unpack(raw)
    if signature != DAP_PKT_HDR_SIGNATURE:
        raise ProtocolError(
            f"Invalid packet signature: 0x{signature:08x} (expected 0x{DAP_PKT_HDR_SIGNATURE:08x})"
        )
    if packet_type not in (DAP_PKT_TYPE_REQUEST, DAP_PKT_TYPE_RESPONSE):
        raise ProtocolError(f"Invalid packet type: 0x{packet_type:02x}")
    if length > CMSIS_DAP_MAX_PACKET_SIZE:
        raise ProtocolError(
            f"Packet payload length {length} exceeds maximum {CMSIS_DAP_MAX_PACKET_SIZE}"
        )
    return signature, length, packet_type, reserved


def recv_exact(sock: socket.socket, count: int) -> bytes | None:
    """Read exactly `count` bytes from `sock`, handling partial TCP reads.

    Returns None if the peer closed cleanly before any bytes of this read arrived.
    Raises EOFError if the peer closed mid-read.
    """
    buf = bytearray()
    while len(buf) < count:
        chunk = sock.recv(count - len(buf))
        if not chunk:
            if not buf:
                return None
            raise EOFError(
                f"Connection closed mid-frame (received {len(buf)}/{count} bytes)"
            )
        buf.extend(chunk)
    return bytes(buf)


def recv_frame(sock: socket.socket) -> DAPTCPFrame | None:
    """Receive one complete CMSIS-DAP TCP frame from `sock`.

    Returns None on clean peer EOF before the next frame header.
    """
    raw_header = recv_exact(sock, TCP_HEADER_SIZE)
    if raw_header is None:
        return None
    _, length, packet_type, reserved = decode_header(raw_header)
    if length == 0:
        payload = b""
    else:
        payload = recv_exact(sock, length)
        if payload is None:
            raise EOFError(f"Connection closed before {length}-byte payload")
    return DAPTCPFrame(packet_type=packet_type, payload=payload, reserved=reserved)


def command_name(cmd_id: int) -> str:
    """Return a human-readable CMSIS-DAP command name."""
    return COMMAND_NAMES.get(cmd_id, f"UNKNOWN(0x{cmd_id:02x})")

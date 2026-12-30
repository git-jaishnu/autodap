"""Unit tests for CMSIS-DAP TCP wire framing and probe protocol handling."""

from __future__ import annotations

import socket
import struct
import unittest

from simulator.probe import VirtualCMSISProbe
from simulator.protocol import (
    CMD_DAP_CONNECT,
    CMD_DAP_DISCONNECT,
    CMD_DAP_INFO,
    CMD_DAP_SWJ_CLOCK,
    CMD_DAP_TFER,
    CMD_DAP_TFER_BLOCK,
    CONNECT_SWD,
    DAP_OK,
    DAP_PKT_HDR_SIGNATURE,
    DAP_PKT_TYPE_REQUEST,
    DAP_PKT_TYPE_RESPONSE,
    INFO_CAPS_SWD,
    INFO_ID_CAPS,
    INFO_ID_PKT_CNT,
    INFO_ID_PKT_SZ,
    INFO_ID_TD_NAME,
    INFO_ID_TD_VEND,
    ProtocolError,
    SWD_ACK_OK,
    TFER_APnDP,
    TFER_A2,
    TFER_A3,
    TFER_RnW,
    decode_header,
    encode_frame,
    recv_frame,
)


class TestDAPTCPFraming(unittest.TestCase):
    def test_matches_observed_openocd_initial_packet(self) -> None:
        # Exact bytes captured from OpenOCD in universal-debug experiment:
        raw = bytes.fromhex("44 41 50 00 02 00 01 00 00 f0")
        sig, length, pkt_type, reserved = decode_header(raw[:8])
        self.assertEqual(sig, DAP_PKT_HDR_SIGNATURE)
        self.assertEqual(length, 2)
        self.assertEqual(pkt_type, DAP_PKT_TYPE_REQUEST)
        self.assertEqual(reserved, 0)
        self.assertEqual(raw[8:], bytes([CMD_DAP_INFO, INFO_ID_CAPS]))

    def test_encode_decode_roundtrip(self) -> None:
        payload = bytes([CMD_DAP_INFO, INFO_ID_PKT_SZ])
        frame_bytes = encode_frame(payload, packet_type=DAP_PKT_TYPE_REQUEST)
        sig, length, pkt_type, reserved = decode_header(frame_bytes[:8])
        self.assertEqual(sig, DAP_PKT_HDR_SIGNATURE)
        self.assertEqual(length, 2)
        self.assertEqual(pkt_type, DAP_PKT_TYPE_REQUEST)
        self.assertEqual(reserved, 0)
        self.assertEqual(frame_bytes[8:], payload)

    def test_invalid_signature_rejected(self) -> None:
        bad = struct.pack("<IHBB", 0xDEADBEEF, 1, DAP_PKT_TYPE_REQUEST, 0)
        with self.assertRaises(ProtocolError):
            decode_header(bad)

    def test_invalid_packet_type_rejected(self) -> None:
        bad = struct.pack("<IHBB", DAP_PKT_HDR_SIGNATURE, 1, 0x99, 0)
        with self.assertRaises(ProtocolError):
            decode_header(bad)

    def test_oversized_payload_rejected(self) -> None:
        bad = struct.pack("<IHBB", DAP_PKT_HDR_SIGNATURE, 2048, DAP_PKT_TYPE_REQUEST, 0)
        with self.assertRaises(ProtocolError):
            decode_header(bad)

    def test_partial_tcp_reads(self) -> None:
        with VirtualCMSISProbe(target_name="stm32f103", port=0) as probe:
            with socket.create_connection(("127.0.0.1", probe.bound_port), timeout=2.0) as s:
                frame = encode_frame(
                    bytes([CMD_DAP_INFO, INFO_ID_CAPS]),
                    packet_type=DAP_PKT_TYPE_REQUEST,
                )
                # Send one byte at a time to verify partial-read reassembly.
                for b in frame:
                    s.sendall(bytes([b]))
                resp = recv_frame(s)
                self.assertIsNotNone(resp)
                self.assertEqual(resp.packet_type, DAP_PKT_TYPE_RESPONSE)
                self.assertEqual(resp.payload, bytes([CMD_DAP_INFO, 1, INFO_CAPS_SWD]))

    def test_probe_hides_target_metadata(self) -> None:
        with VirtualCMSISProbe(target_name="stm32f411", port=0) as probe:
            with socket.create_connection(("127.0.0.1", probe.bound_port), timeout=2.0) as s:
                for info_id in (INFO_ID_TD_VEND, INFO_ID_TD_NAME):
                    s.sendall(encode_frame(bytes([CMD_DAP_INFO, info_id]), DAP_PKT_TYPE_REQUEST))
                    resp = recv_frame(s)
                    self.assertIsNotNone(resp)
                    self.assertEqual(resp.payload, bytes([CMD_DAP_INFO, 0]))

    def test_connect_info_and_transfer_dpidr(self) -> None:
        with VirtualCMSISProbe(target_name="stm32f103", port=0) as probe:
            with socket.create_connection(("127.0.0.1", probe.bound_port), timeout=2.0) as s:
                def xfer(payload: bytes) -> bytes:
                    s.sendall(encode_frame(payload, DAP_PKT_TYPE_REQUEST))
                    resp = recv_frame(s)
                    assert resp is not None
                    return resp.payload

                self.assertEqual(xfer(bytes([CMD_DAP_CONNECT, CONNECT_SWD])), bytes([CMD_DAP_CONNECT, CONNECT_SWD]))
                pkt_cnt = xfer(bytes([CMD_DAP_INFO, INFO_ID_PKT_CNT]))
                self.assertEqual(pkt_cnt, bytes([CMD_DAP_INFO, 1, 1]))
                pkt_sz = xfer(bytes([CMD_DAP_INFO, INFO_ID_PKT_SZ]))
                self.assertEqual(struct.unpack_from("<H", pkt_sz, 2)[0], 1024)
                self.assertEqual(xfer(bytes([CMD_DAP_SWJ_CLOCK]) + struct.pack("<I", 1_000_000)), bytes([CMD_DAP_SWJ_CLOCK, DAP_OK]))

                # Read DPIDR via DAP_Transfer
                dp_resp = xfer(bytes([CMD_DAP_TFER, 0x00, 0x01, TFER_RnW]))
                self.assertEqual(dp_resp[:3], bytes([CMD_DAP_TFER, 1, SWD_ACK_OK]))
                (dpidr,) = struct.unpack_from("<I", dp_resp, 3)
                self.assertEqual(dpidr, 0x1BA01477)

                # Power up debug & system domain
                pwr_req = (1 << 28) | (1 << 30)
                pwr_resp = xfer(bytes([CMD_DAP_TFER, 0x00, 0x01, TFER_A2]) + struct.pack("<I", pwr_req))
                self.assertEqual(pwr_resp, bytes([CMD_DAP_TFER, 1, SWD_ACK_OK]))

                # Select AP 0 bank 0x0, read SRAM via DAP_TransferBlock
                xfer(bytes([CMD_DAP_TFER, 0x00, 0x01, TFER_A3]) + struct.pack("<I", 0x00000000))
                # CSW = 32-bit, auto-inc single
                xfer(bytes([CMD_DAP_TFER, 0x00, 0x01, TFER_APnDP]) + struct.pack("<I", 0x23000052))
                # TAR = 0x20000000
                xfer(bytes([CMD_DAP_TFER, 0x00, 0x01, TFER_APnDP | TFER_A2]) + struct.pack("<I", 0x20000000))

                blk_cmd = struct.pack("<BBHB", CMD_DAP_TFER_BLOCK, 0, 4, TFER_APnDP | TFER_RnW | TFER_A2 | TFER_A3)
                blk_resp = xfer(blk_cmd)
                self.assertEqual(blk_resp[:4], struct.pack("<BHB", CMD_DAP_TFER_BLOCK, 4, SWD_ACK_OK))
                words = struct.unpack_from("<IIII", blk_resp, 4)
                self.assertEqual(words, (0xDEADBEEF, 0x12345678, 0xCAFEBABE, 0xA5A55A5A))

                self.assertEqual(xfer(bytes([CMD_DAP_DISCONNECT])), bytes([CMD_DAP_DISCONNECT, DAP_OK]))

    def test_localhost_enforced(self) -> None:
        with self.assertRaises(ValueError):
            VirtualCMSISProbe(host="0.0.0.0")


if __name__ == "__main__":
    unittest.main()

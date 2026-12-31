"""The packets sent to Fastweb, compared byte by byte with the original router's profile."""

import struct
import unittest

import fromfastwebtoubiquiti as ff
from tests.common import IP, MAC_BYTES, SERVER, VENDOR, config_text, load, read_request

XID = 0x12345678
CLIENT_ID = bytes([61, 7, 1]) + MAC_BYTES
VENDOR_CLASS = bytes([60, len(VENDOR)]) + VENDOR.encode()
MAX_SIZE = bytes([57, 2, 0x05, 0xC0])
REQUESTED_IP = bytes([50, 4, 203, 0, 113, 42])
SERVER_ID = bytes([54, 4, 192, 0, 2, 1])
REQUEST_LIST = bytes([55, 11, 1, 2, 3, 6, 28, 33, 43, 120, 121, 249, 212])
END = b"\xff\x00"


def ones_complement_sum(data):
    data += bytes(len(data) % 2)
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return total


class PacketTest(unittest.TestCase):
    def setUp(self):
        self.settings = load(config_text())

    def test_discover(self):
        expected = bytes([53, 1, 1]) + CLIENT_ID + VENDOR_CLASS + MAX_SIZE + REQUESTED_IP + REQUEST_LIST + END
        self.assertEqual(ff.build_discover(self.settings, XID, IP)[240:], expected)
        self.assertEqual(ff.build_discover(self.settings, XID, None)[240:], expected.replace(REQUESTED_IP, b""))

    def test_request_after_an_offer(self):
        expected = bytes([53, 1, 3]) + CLIENT_ID + VENDOR_CLASS + MAX_SIZE + REQUESTED_IP + SERVER_ID
        expected += REQUEST_LIST + END
        self.assertEqual(ff.build_request_selecting(self.settings, XID, IP, SERVER)[240:], expected)

    def test_renewal_request(self):
        # RFC 2131 4.3.6: address in ciaddr, no Option 50 and no Option 54.
        packet = ff.build_request_renewing(self.settings, XID, IP)
        self.assertEqual(packet[12:16], bytes([203, 0, 113, 42]))
        self.assertEqual(
            packet[240:], bytes([53, 1, 3]) + CLIENT_ID + VENDOR_CLASS + MAX_SIZE + REQUEST_LIST + END
        )

    def test_bootp_header(self):
        header = bytes([1, 1, 6, 0]) + struct.pack("!IHH", XID, 0, 0) + bytes(16) + MAC_BYTES + bytes(10 + 192)
        header += b"\x63\x82\x53\x63"
        self.assertEqual(ff.build_discover(self.settings, XID, IP)[:240], header)
        broadcast = load(config_text(bootp_broadcast_flag="true"))
        self.assertEqual(ff.build_discover(broadcast, XID, IP)[10:12], b"\x80\x00")

    def test_client_id_can_be_left_out(self):
        settings = load(config_text(client_id_mode="none"))
        frame = ff.make_frame(settings, ff.build_discover(settings, XID, IP))
        self.assertEqual(read_request(frame).order, [53, 60, 57, 50, 55])

    def test_frame_around_the_packet(self):
        # Two vendor classes, so that both even and odd lengths go through the checksum.
        for vendor in (VENDOR, VENDOR + "x"):
            settings = load(config_text(vendor_class=vendor, pcp="5"))
            for payload, source in (
                (ff.build_discover(settings, XID, IP), "0.0.0.0"),
                (ff.build_request_renewing(settings, XID, IP), IP),
            ):
                with self.subTest(vendor=vendor, source=source):
                    frame = ff.make_frame(settings, payload, source)
                    self.assertEqual(frame[:12], b"\xff" * 6 + MAC_BYTES)
                    self.assertEqual(frame[12:18], struct.pack("!HHH", 0x8100, 5 << 13 | 835, 0x0800))
                    ip, udp = frame[18:38], frame[38:]
                    self.assertEqual((ip[0], ip[1], ip[8], ip[9]), (0x45, 0xA0, 64, 17))
                    self.assertEqual(struct.unpack("!H", ip[2:4])[0], len(frame) - 18)
                    self.assertEqual(read_request(frame).source, source)
                    self.assertEqual(ip[16:20], b"\xff" * 4)
                    self.assertEqual(struct.unpack("!HHH", udp[:6]), (68, 67, len(udp)))
                    self.assertEqual(udp[8:], payload)
                    self.assertEqual(ones_complement_sum(ip), 0xFFFF)
                    pseudo_header = ip[12:20] + struct.pack("!HH", 17, len(udp))
                    self.assertEqual(ones_complement_sum(pseudo_header + udp), 0xFFFF)


if __name__ == "__main__":
    unittest.main()

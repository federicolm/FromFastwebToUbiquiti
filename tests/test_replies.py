"""Reading what the DHCP server answers."""

import unittest

import fromfastwebtoubiquiti as ff
from tests.common import ACK, GATEWAY, IP, LEASE_OPTIONS, MAC_BYTES, NAK, OFFER, SERVER
from tests.common import config_text, load, server_frame

XID = 0x12345678


class ReplyTest(unittest.TestCase):
    def setUp(self):
        self.settings = load(config_text())

    def parse(self, frame):
        return ff.parse_reply(self.settings, frame, XID)

    def test_replies_with_and_without_vlan_tag(self):
        for vlan in (835, None):
            for kind in (OFFER, ACK, NAK):
                with self.subTest(vlan=vlan, kind=kind):
                    self.assertEqual(self.parse(server_frame(kind, XID, vlan=vlan))[:2], (kind, IP))

    def test_other_traffic_is_ignored(self):
        ours = server_frame(ACK, XID)
        others = {
            "another exchange": server_frame(ACK, XID + 1),
            "another client": server_frame(ACK, XID, mac=MAC_BYTES[::-1]),
            "another VLAN": server_frame(ACK, XID, vlan=836),
            "a request": server_frame(ACK, XID, op=1),
            "another port": server_frame(ACK, XID, port=53),
            "not UDP": server_frame(ACK, XID, protocol=6),
            "not IPv4": ours[:16] + b"\x86\xdd" + ours[18:],
            "no magic cookie": ours.replace(b"\x63\x82\x53\x63", bytes(4)),
        }
        for name, frame in others.items():
            with self.subTest(name):
                self.assertIsNone(self.parse(frame))

    def test_cut_frames_never_raise(self):
        for frame in (server_frame(ACK, XID), server_frame(ACK, XID, vlan=None)):
            for length in range(len(frame)):
                self.parse(frame[:length])

    def test_lease(self):
        options = {**LEASE_OPTIONS, 15: b"example.net", 212: bytes.fromhex("0020") + b"\x20\x01\x0d\xb8" + bytes(16)}
        lease = ff.lease_from_ack(*self.parse(server_frame(ACK, XID, options=options))[1:])
        expected = {
            "ip": IP,
            "netmask": "255.255.255.128",
            "prefix": 25,
            "network": "203.0.113.0/25",
            "gateway": GATEWAY,
            "server": SERVER,
            "dns": ["192.0.2.53", "198.51.100.53"],
            "domain_name": "example.net",
            "lease_time": 28800,
            "t1": 14400,
            "t2": 14460,
            "option_212_6rd_hex": "002020010db8" + "00" * 16,
        }
        self.assertEqual({key: lease[key] for key in expected}, expected)

    def test_lease_times_are_optional(self):
        options = {code: LEASE_OPTIONS[code] for code in (54, 1, 3)}
        lease = ff.lease_from_ack(IP, options)
        self.assertEqual((lease["lease_time"], lease["t1"], lease["t2"], lease["dns"]), (3600, 1800, 3150, []))

    def test_lease_without_the_essentials_is_refused(self):
        for code in (54, 1, 3):
            options = {key: value for key, value in LEASE_OPTIONS.items() if key != code}
            with self.subTest(missing=code), self.assertRaisesRegex(RuntimeError, f"Option {code}"):
                ff.lease_from_ack(IP, options)


if __name__ == "__main__":
    unittest.main()

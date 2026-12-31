"""The parts that touch the Linux kernel: ip rules and the packet filter."""

import socket
import sys
import types
import unittest
from unittest import mock

import fromfastwebtoubiquiti as ff
from tests.common import ACK, config_text, load, server_frame

RULES = """\
0:\tfrom all lookup local
32502:\tfrom 198.51.100.7 lookup 202
32502:\tfrom all fwmark 0x1c0000/0x7e0000 lookup 202
32502:\tfrom 192.0.2.0/24 lookup 201.eth4.835
32502:\tfrom 203.0.113.77 lookup 201.eth4.835
32518:\tfrom 203.0.113.99 lookup 201.eth4.835
"""


class RuleTest(unittest.TestCase):
    def setUp(self):
        self.settings = load(config_text())
        self.commands = []

        def run_cmd(args, check=False, capture=False):
            if args == ["ip", "rule", "show"]:
                return types.SimpleNamespace(returncode=0, stdout=RULES)
            self.commands.append(" ".join(args))
            return types.SimpleNamespace(returncode=0, stdout="")

        for name, value in (("run_cmd", run_cmd), ("log", lambda message: None)):
            patch = mock.patch.object(ff, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(ff, "routing_table_aliases", lambda settings: {"201", "201.eth4.835"})
        patch.start()
        self.addCleanup(patch.stop)

    def test_existing_rule_must_match_the_whole_address(self):
        self.assertTrue(ff.source_rule_exists(self.settings, "203.0.113.77"))
        self.assertFalse(ff.source_rule_exists(self.settings, "203.0.113.7"))
        self.assertFalse(ff.source_rule_exists(self.settings, "198.51.100.7"))  # towards another table

    def test_new_address_replaces_only_our_old_rule(self):
        ff.ensure_source_rule(self.settings, "203.0.113.7")
        self.assertEqual(
            self.commands,
            [
                "ip rule del priority 32502 from 203.0.113.77 lookup 201.eth4.835",
                "ip rule add priority 32502 from 203.0.113.7 lookup 201",
            ],
        )

    def test_nothing_to_do(self):
        ff.ensure_source_rule(self.settings, "203.0.113.77")
        ff.ensure_source_rule(load(config_text(manage_source_rule="false")), "203.0.113.7")
        self.assertEqual(self.commands, [])


@unittest.skipUnless(sys.platform == "linux", "the packet filter exists only on Linux")
class FilterTest(unittest.TestCase):
    def test_only_dhcp_replies_get_through(self):
        # The real filter on a local socket, which needs no privileges, instead of the WAN port.
        sender, receiver = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(sender.close)
        self.addCleanup(receiver.close)
        receiver.setblocking(False)
        stand_in = types.SimpleNamespace(setsockopt=receiver.setsockopt, bind=mock.Mock())
        with mock.patch.object(ff.socket, "socket", return_value=stand_in), mock.patch.object(ff, "log") as log:
            ff.open_dhcp_socket(load(config_text()))
        log.assert_not_called()  # it would say that the filter is not available
        stand_in.bind.assert_called_once_with(("eth4", 0))

        reply = server_frame(ACK, 1, vlan=None)
        with_ip_options = reply[:14] + b"\x46" + reply[15:34] + bytes(4) + reply[34:]
        frames = {
            "reply": (reply, True),
            "reply with the VLAN tag": (server_frame(ACK, 1), True),
            "reply with IP options": (with_ip_options, True),
            "DNS": (server_frame(ACK, 1, vlan=None, port=53), False),
            "TCP": (server_frame(ACK, 1, vlan=None, protocol=6), False),
            "IPv6": (reply[:12] + b"\x86\xdd" + reply[14:], False),
        }
        for name, (frame, wanted) in frames.items():
            with self.subTest(name):
                sender.send(frame)
                try:
                    received = receiver.recv(65535)
                except BlockingIOError:
                    received = None
                self.assertEqual(received, frame if wanted else None)


if __name__ == "__main__":
    unittest.main()

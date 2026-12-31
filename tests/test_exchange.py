"""Getting and renewing a lease from a fake server, and the main loop hour by hour."""

import dataclasses
import json
import pathlib
import tempfile
import unittest
from unittest import mock

import fromfastwebtoubiquiti as ff
from tests.common import ACK, IP, LEASE_OPTIONS, NAK, OFFER, SERVER
from tests.common import Clock, FakeLine, config_text, load, server_frame


class ScriptTest(unittest.TestCase):
    """Base class: silent log, script marked as running, settings with a temporary data_dir."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings = dataclasses.replace(load(config_text()), data_dir=pathlib.Path(folder.name))
        self.replace("RUNNING", True)
        self.messages = []
        self.replace("log", self.messages.append)

    def replace(self, name, value):
        patch = mock.patch.object(ff, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def connect(self, answer):
        line = FakeLine(answer)
        self.replace("open_dhcp_socket", lambda settings: line)
        self.replace("time", line)
        return line


class ExchangeTest(ScriptTest):
    def test_lease_when_the_first_discover_is_ignored(self):
        # Seen on the real line: the answer comes at the second attempt.
        def answer(request, number):
            if request.kind == "DISCOVER":
                return server_frame(OFFER, request.xid) if number > 1 else None
            return server_frame(ACK, request.xid)

        line = self.connect(answer)
        lease = ff.acquire_lease(self.settings, IP)
        self.assertEqual([request.kind for request in line.requests], ["DISCOVER", "DISCOVER", "REQUEST"])
        self.assertEqual(line.requests[2].options[54], LEASE_OPTIONS[54])
        self.assertEqual(line.now, self.settings.offer_timeout_seconds)
        self.assertEqual((lease["ip"], lease["server"]), (IP, SERVER))
        self.assertEqual(json.loads(self.settings.lease_file.read_text(encoding="utf-8")), lease)
        self.assertEqual(ff.load_lease(self.settings), lease)

    def test_silent_or_refusing_server(self):
        for name, answer in (
            ("silent", lambda request, number: None),
            ("offers without Server-ID", lambda request, number: server_frame(OFFER, request.xid, options={})),
            ("refuses", lambda request, number: server_frame(NAK, request.xid)),
        ):
            with self.subTest(name):
                line = self.connect(answer)
                with self.assertRaisesRegex(RuntimeError, "Unable to obtain"):
                    ff.acquire_lease(self.settings, IP)
                # Three attempts with the previous address, then three without it.
                self.assertEqual([50 in request.options for request in line.requests], [True] * 3 + [False] * 3)

    def test_renewal_never_sends_a_discover(self):
        # A DISCOVER would make Fastweb close the session and stop traffic.
        line = self.connect(lambda request, number: server_frame(ACK, request.xid))
        self.assertEqual(ff.renew_lease(self.settings, {"ip": IP})["ip"], IP)
        (request,) = line.requests
        self.assertEqual((request.kind, request.ciaddr, request.source), ("REQUEST", IP, IP))
        self.assertEqual(ff.load_lease(self.settings)["ip"], IP)

    def test_renewal_without_an_answer(self):
        line = self.connect(lambda request, number: None)
        self.assertIsNone(ff.renew_lease(self.settings, {"ip": IP}))
        self.assertEqual([request.kind for request in line.requests], ["REQUEST"] * 3)

    def test_renewal_refused(self):
        for name, answer in (
            ("NAK", lambda request, number: server_frame(NAK, request.xid)),
            ("another address", lambda request, number: server_frame(ACK, request.xid, ip="203.0.113.77")),
        ):
            with self.subTest(name):
                self.connect(answer)
                with self.assertRaises(ff.LeaseRefused):
                    ff.renew_lease(self.settings, {"ip": IP})
                self.assertIsNone(ff.load_lease(self.settings))

    def test_stop_request_is_honoured_at_once(self):
        line = self.connect(lambda request, number: setattr(ff, "RUNNING", False))
        with self.assertRaisesRegex(RuntimeError, "stop requested"):
            ff.acquire_lease(self.settings, IP)
        self.assertEqual((len(line.requests), line.now), (1, 0))
        ff.pause(3600)
        self.assertEqual(line.now, 0)


class WatchdogTest(ScriptTest):
    """The main loop, with system commands and DHCP exchanges replaced."""

    LEASE = {"ip": IP, "prefix": 25, "gateway": "203.0.113.1", "dns": [], "lease_time": 28800, "t1": 14400}

    def run_for(self, seconds, renew=None, online=lambda now: True, new_unifi_client=lambda now: False):
        """Run the loop for some virtual seconds; return the times of full exchanges and of renewals."""
        clock, exchanges, renewals = Clock(), [], []

        def sleep(duration):
            clock.now += duration
            if clock.now >= seconds:
                ff.RUNNING = False

        def acquire(settings, hint):
            exchanges.append(clock.now)
            return self.LEASE

        def renewal(settings, lease):
            renewals.append(clock.now)
            return renew() if renew else self.LEASE

        clock.sleep = sleep
        for name, value in {
            "RUNNING": True,
            "time": clock,
            "iface_exists": lambda name: True,
            "iface_carrier": lambda name: True,
            "freeze_unifi_dhcp": lambda settings: new_unifi_client(clock.now),
            "ensure_interface_and_mac": lambda settings: (True, False),
            "kernel_state_ok": lambda settings, lease: True,
            "apply_lease": lambda settings, lease: None,
            "ping_ok": lambda settings, ip: online(clock.now),
            "acquire_lease": acquire,
            "renew_lease": renewal,
        }.items():
            self.replace(name, value)
        ff.watchdog(dataclasses.replace(self.settings, interface_poll_seconds=5))
        return exchanges, renewals

    def test_one_day_without_interruptions(self):
        exchanges, renewals = self.run_for(86400)
        self.assertEqual(exchanges, [0])
        self.assertEqual(renewals, [14340 * number for number in range(1, 7)])

    def test_unanswered_renewals_wait_before_a_new_exchange(self):
        exchanges, renewals = self.run_for(28800, renew=lambda: None)
        self.assertEqual(len(exchanges), 2)
        self.assertTrue(25200 <= exchanges[1] < 25300, exchanges)  # 7/8 of the lease, an hour before it ends
        self.assertTrue(5 <= len(renewals) <= 12, renewals)

    def test_refused_renewal_starts_a_new_exchange(self):
        exchanges, renewals = self.run_for(14400, renew=mock.Mock(side_effect=ff.LeaseRefused("no")))
        self.assertEqual((exchanges, renewals), ([0, 14340], [14340]))

    def test_lost_connection_starts_a_new_exchange(self):
        exchanges, _ = self.run_for(1100, online=lambda now: now < 1000)
        self.assertEqual(len(exchanges), 2)
        self.assertTrue(1040 <= exchanges[1] <= 1065, exchanges)  # three failed checks, 20 seconds apart

    def test_apply_in_unifi_starts_a_new_exchange(self):
        exchanges, _ = self.run_for(1100, new_unifi_client=lambda now: now == 1000)
        self.assertEqual(exchanges, [0, 1000])


if __name__ == "__main__":
    unittest.main()

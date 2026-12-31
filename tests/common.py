"""Shared helpers: a filled-in configuration, server replies and a fake line."""

import pathlib
import re
import socket
import struct
import tempfile
import types

import fromfastwebtoubiquiti as ff

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAC = "02:aa:bb:cc:dd:ee"
MAC_BYTES = bytes.fromhex("02aabbccddee")
VENDOR = "SERCOMM_HW_TEST_SW_TEST/dslforum.org/https"
IP, GATEWAY, SERVER = "203.0.113.42", "203.0.113.1", "192.0.2.1"
OFFER, ACK, NAK = 2, 5, 6

LEASE_OPTIONS = {
    54: socket.inet_aton(SERVER),
    51: struct.pack("!I", 28800),
    58: struct.pack("!I", 14400),
    59: struct.pack("!I", 14460),
    1: socket.inet_aton("255.255.255.128"),
    3: socket.inet_aton(GATEWAY),
    6: socket.inet_aton("192.0.2.53") + socket.inet_aton("198.51.100.53"),
}


def config_text(**changes):
    """Return config.example.ini filled in as the guide says; None removes a line."""
    text = (ROOT / "config.example.ini").read_text(encoding="utf-8")
    for key, value in {"mac": MAC, "vendor_class": VENDOR, **changes}.items():
        line = "" if value is None else f"{key} = {value}"
        text, count = re.subn(rf"(?m)^{key} =.*$", lambda _: line, text)
        assert count == 1, f"{key} found {count} times in config.example.ini"
    return text


def load(content):
    """Load a configuration given as text or as raw bytes."""
    with tempfile.TemporaryDirectory() as folder:
        path = pathlib.Path(folder, "config.ini")
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return ff.load_settings(str(path))


def server_frame(kind, xid, ip=IP, options=LEASE_OPTIONS, vlan=835, mac=MAC_BYTES, op=2, port=67, protocol=17):
    """Build the Ethernet frame of a server reply; vlan=None: tag removed by the network card."""
    dhcp = struct.pack("!BBBBIHH", op, 1, 6, 0, xid, 0, 0)
    dhcp += bytes(4) + socket.inet_aton(ip) + bytes(8) + mac + bytes(10 + 192) + b"\x63\x82\x53\x63"
    dhcp += bytes([53, 1, kind])
    dhcp += b"".join(bytes([code, len(value)]) + value for code, value in options.items()) + b"\xff"
    udp = struct.pack("!HHHH", port, 68, 8 + len(dhcp), 0) + dhcp
    addresses = socket.inet_aton(SERVER) + b"\xff" * 4
    packet = struct.pack("!BBHHHBBH", 0x45, 0, 20 + len(udp), 0, 0, 64, protocol, 0) + addresses + udp
    tag = struct.pack("!HH", 0x8100, vlan) if vlan else b""
    return b"\xff" * 6 + bytes.fromhex("020000000001") + tag + b"\x08\x00" + packet


def read_request(frame):
    """Decode a frame sent by the client, on purpose without using the code under test."""
    dhcp, options = frame[46:], []
    rest = dhcp[240:]
    while rest[0] != 255:
        options.append((rest[0], rest[2 : 2 + rest[1]]))
        rest = rest[2 + rest[1] :]
    return types.SimpleNamespace(
        source=socket.inet_ntoa(frame[30:34]),
        xid=struct.unpack("!I", dhcp[4:8])[0],
        ciaddr=socket.inet_ntoa(dhcp[12:16]),
        order=[code for code, _ in options],
        options=dict(options),
        kind={1: "DISCOVER", 3: "REQUEST"}[dict(options)[53][0]],
    )


class Clock:
    """Replaces the time module, so that hours pass at once."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def time(self):
        return 1_800_000_000 + self.now

    def strftime(self, _format):
        return "test"

    def sleep(self, seconds):
        self.now += seconds


class FakeLine(Clock):
    """Replaces the raw socket: answer(request, number) returns the frame to send back, or None."""

    def __init__(self, answer):
        super().__init__()
        self.answer, self.requests, self.replies = answer, [], []

    def send(self, frame):
        self.requests.append(read_request(frame))
        reply = self.answer(self.requests[-1], len(self.requests))
        if reply:
            self.replies.append(reply)

    def settimeout(self, seconds):
        self.timeout = seconds

    def recv(self, _size):
        if self.replies:
            return self.replies.pop(0)
        self.now += self.timeout
        raise socket.timeout

    def close(self):
        pass

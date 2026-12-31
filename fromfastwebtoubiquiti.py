#!/usr/bin/env python3
"""
FromFastwebToUbiquiti
=====================

Configurable DHCP client/watchdog for Ubiquiti gateways used as a replacement
for a Fastweb router on FTTH deployments where the DHCP server expects the
client fingerprint observed on the original CPE.

Python 3.9+, standard library only.

This software deliberately does NOT hard-code subscriber-specific values.
Everything that depends on the original CPE or on the local Ubiquiti layout is
read from an INI file.
"""

import argparse
import configparser
import ctypes
import ipaddress
import json
import os
import re
import secrets
import signal
import socket
import struct
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

DEFAULT_CONFIG = "/data/fromfastwebtoubiquiti/config.ini"
DHCP_MAGIC_COOKIE = b"\x63\x82\x53\x63"
ETH_P_ALL = 0x0003
ETH_P_8021Q = 0x8100
ETH_P_IP = 0x0800
DHCP_CLIENT_PORT = 68
DHCP_SERVER_PORT = 67
MIN_RENEW_RETRY_SECONDS = 60
SO_ATTACH_FILTER = 26
EXAMPLE_MAC = "02:11:22:33:44:55"
EXAMPLE_VENDOR_CLASS = "SERCOMM_HW_EXAMPLE_SW_EXAMPLE/dslforum.org/https"


class ConfigError(RuntimeError):
    pass


class LeaseRefused(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    # WAN
    parent_interface: str
    wan_interface: str
    vlan_id: int
    pcp: int
    mac_str: str
    mac: bytes

    # DHCP fingerprint
    vendor_class: bytes
    max_message_size: int
    parameter_request_list: bytes
    ip_tos: int
    initial_ip_hint: Optional[str]
    client_id_mode: str
    bootp_broadcast_flag: bool

    # Ubiquiti / kernel integration
    routing_table: str
    source_rule_priority: int
    manage_source_rule: bool
    freeze_native_udhcpc: bool
    data_dir: Path

    # Watchdog
    health_target: str
    health_interval_seconds: int
    health_failures_before_redora: int
    renew_before_t1_seconds: int
    interface_poll_seconds: float
    dora_retry_seconds: int
    offer_timeout_seconds: float
    ack_timeout_seconds: float

    @property
    def lease_file(self) -> Path:
        return self.data_dir / "lease.json"


RUNNING = True
STOPPED_UDHCPC: Set[int] = set()


def log(message: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), message, flush=True)


def run_cmd(args: Sequence[str], check: bool = False, capture: bool = False):
    try:
        return subprocess.run(
            list(args),
            check=check,
            text=True,
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
            stderr=subprocess.PIPE if capture else subprocess.DEVNULL,
        )
    except Exception:
        if check:
            raise
        return None


def pause(seconds: float) -> None:
    """Sleep in short slices so that a stop request is honoured at once."""
    deadline = time.monotonic() + seconds
    while RUNNING:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.5, remaining))


def read_text(path: Path, default: str = "") -> str:
    try:
        return path.read_text().strip()
    except Exception:
        return default


def parse_bool(cfg: configparser.ConfigParser, section: str, key: str, default: bool) -> bool:
    if not cfg.has_option(section, key):
        return default
    try:
        return cfg.getboolean(section, key)
    except ValueError as exc:
        raise ConfigError(f"[{section}] {key}: expected true/false") from exc


def parse_int_auto(value: str, label: str) -> int:
    value = value.strip().lower()
    try:
        return int(value, 0)
    except ValueError as exc:
        raise ConfigError(f"{label}: invalid integer value {value!r}") from exc


def parse_mac(value: str) -> Tuple[str, bytes]:
    value = value.strip().lower().replace("-", ":")
    if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", value):
        raise ConfigError(f"Invalid MAC address: {value!r}")
    return value, bytes.fromhex(value.replace(":", ""))


def parse_prl(value: str) -> bytes:
    parts = [x.strip() for x in value.split(",") if x.strip()]
    if not parts:
        raise ConfigError("[dhcp] parameter_request_list cannot be empty")
    out: List[int] = []
    for part in parts:
        try:
            number = int(part, 10)
        except ValueError as exc:
            raise ConfigError(f"Invalid DHCP option in PRL: {part!r}") from exc
        if not 0 <= number <= 255:
            raise ConfigError(f"DHCP option out of range in PRL: {number}")
        out.append(number)
    return bytes(out)


def require(cfg: configparser.ConfigParser, section: str, key: str) -> str:
    if not cfg.has_section(section):
        raise ConfigError(f"Missing section [{section}]")
    if not cfg.has_option(section, key):
        raise ConfigError(f"Missing [{section}] {key}")
    value = cfg.get(section, key).strip()
    if value == "":
        raise ConfigError(f"[{section}] {key} cannot be empty")
    return value


def load_settings(config_path: str) -> Settings:
    path = Path(config_path)
    if not path.is_file():
        raise ConfigError(f"Configuration file not found: {path}")

    cfg = configparser.ConfigParser(interpolation=None)
    try:
        with path.open("r", encoding="utf-8-sig") as fh:
            cfg.read_file(fh)
    except (configparser.Error, UnicodeDecodeError) as exc:
        raise ConfigError(f"Cannot parse {path}: {exc}") from exc

    parent_interface = require(cfg, "wan", "parent_interface")
    wan_interface = require(cfg, "wan", "wan_interface")
    vlan_id = parse_int_auto(require(cfg, "wan", "vlan_id"), "[wan] vlan_id")
    pcp = parse_int_auto(cfg.get("wan", "pcp", fallback="0"), "[wan] pcp")
    mac_str, mac = parse_mac(require(cfg, "wan", "mac"))

    if not 1 <= vlan_id <= 4094:
        raise ConfigError("[wan] vlan_id must be between 1 and 4094")
    if not 0 <= pcp <= 7:
        raise ConfigError("[wan] pcp must be between 0 and 7")

    vendor_class_text = require(cfg, "dhcp", "vendor_class")
    if re.search(r"""^["']|["']$|\s[;#]""", vendor_class_text):
        raise ConfigError(
            "[dhcp] vendor_class must be the bare captured string, without quotes or comments"
        )
    if mac_str == EXAMPLE_MAC or vendor_class_text == EXAMPLE_VENDOR_CLASS:
        raise ConfigError(
            "[wan] mac and [dhcp] vendor_class still hold the example values: "
            "replace them with the ones captured from your own Fastweb router"
        )
    try:
        vendor_class = vendor_class_text.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ConfigError("[dhcp] vendor_class must be ASCII") from exc
    if len(vendor_class) > 255:
        raise ConfigError("[dhcp] vendor_class is longer than 255 bytes")

    max_message_size = parse_int_auto(
        require(cfg, "dhcp", "max_message_size"), "[dhcp] max_message_size"
    )
    if not 576 <= max_message_size <= 65535:
        raise ConfigError("[dhcp] max_message_size must be between 576 and 65535")

    prl = parse_prl(require(cfg, "dhcp", "parameter_request_list"))
    ip_tos = parse_int_auto(cfg.get("dhcp", "ip_tos", fallback="0x00"), "[dhcp] ip_tos")
    if not 0 <= ip_tos <= 255:
        raise ConfigError("[dhcp] ip_tos must be between 0x00 and 0xff")

    initial_ip_hint = cfg.get("dhcp", "initial_ip_hint", fallback="").strip() or None
    if initial_ip_hint:
        try:
            ipaddress.IPv4Address(initial_ip_hint)
        except ValueError as exc:
            raise ConfigError(f"[dhcp] initial_ip_hint is not a valid IPv4 address: {initial_ip_hint}") from exc

    client_id_mode = cfg.get("dhcp", "client_id_mode", fallback="mac").strip().lower()
    if client_id_mode not in {"mac", "none"}:
        raise ConfigError("[dhcp] client_id_mode must be 'mac' or 'none'")
    bootp_broadcast_flag = parse_bool(cfg, "dhcp", "bootp_broadcast_flag", False)

    routing_table = require(cfg, "ubiquiti", "routing_table")
    source_rule_priority = parse_int_auto(
        cfg.get("ubiquiti", "source_rule_priority", fallback="32502"),
        "[ubiquiti] source_rule_priority",
    )
    if not 1 <= source_rule_priority <= 32765:
        raise ConfigError("[ubiquiti] source_rule_priority must be between 1 and 32765")

    manage_source_rule = parse_bool(cfg, "ubiquiti", "manage_source_rule", True)
    freeze_native_udhcpc = parse_bool(cfg, "ubiquiti", "freeze_native_udhcpc", True)
    data_dir_text = cfg.get("ubiquiti", "data_dir", fallback="/data/fromfastwebtoubiquiti").strip()
    if not data_dir_text.startswith("/"):
        raise ConfigError("[ubiquiti] data_dir must be an absolute path")
    data_dir = Path(data_dir_text)

    health_target = cfg.get("watchdog", "health_target", fallback="1.1.1.1").strip()
    health_interval_seconds = parse_int_auto(
        cfg.get("watchdog", "health_interval_seconds", fallback="20"),
        "[watchdog] health_interval_seconds",
    )
    health_failures_before_redora = parse_int_auto(
        cfg.get("watchdog", "health_failures_before_redora", fallback="3"),
        "[watchdog] health_failures_before_redora",
    )
    renew_before_t1_seconds = parse_int_auto(
        cfg.get("watchdog", "renew_before_t1_seconds", fallback="60"),
        "[watchdog] renew_before_t1_seconds",
    )
    try:
        interface_poll_seconds = float(cfg.get("watchdog", "interface_poll_seconds", fallback="1"))
        offer_timeout_seconds = float(cfg.get("watchdog", "offer_timeout_seconds", fallback="4"))
        ack_timeout_seconds = float(cfg.get("watchdog", "ack_timeout_seconds", fallback="5"))
    except ValueError as exc:
        raise ConfigError("Watchdog timeout values must be numeric") from exc
    dora_retry_seconds = parse_int_auto(
        cfg.get("watchdog", "dora_retry_seconds", fallback="5"),
        "[watchdog] dora_retry_seconds",
    )

    if health_interval_seconds < 1:
        raise ConfigError("[watchdog] health_interval_seconds must be >= 1")
    if health_failures_before_redora < 1:
        raise ConfigError("[watchdog] health_failures_before_redora must be >= 1")
    if renew_before_t1_seconds < 0:
        raise ConfigError("[watchdog] renew_before_t1_seconds must be >= 0")
    if interface_poll_seconds <= 0 or offer_timeout_seconds <= 0 or ack_timeout_seconds <= 0:
        raise ConfigError("Watchdog poll/timeout values must be > 0")
    if dora_retry_seconds < 1:
        raise ConfigError("[watchdog] dora_retry_seconds must be >= 1")

    return Settings(
        parent_interface=parent_interface,
        wan_interface=wan_interface,
        vlan_id=vlan_id,
        pcp=pcp,
        mac_str=mac_str,
        mac=mac,
        vendor_class=vendor_class,
        max_message_size=max_message_size,
        parameter_request_list=prl,
        ip_tos=ip_tos,
        initial_ip_hint=initial_ip_hint,
        client_id_mode=client_id_mode,
        bootp_broadcast_flag=bootp_broadcast_flag,
        routing_table=routing_table,
        source_rule_priority=source_rule_priority,
        manage_source_rule=manage_source_rule,
        freeze_native_udhcpc=freeze_native_udhcpc,
        data_dir=data_dir,
        health_target=health_target,
        health_interval_seconds=health_interval_seconds,
        health_failures_before_redora=health_failures_before_redora,
        renew_before_t1_seconds=renew_before_t1_seconds,
        interface_poll_seconds=interface_poll_seconds,
        dora_retry_seconds=dora_retry_seconds,
        offer_timeout_seconds=offer_timeout_seconds,
        ack_timeout_seconds=ack_timeout_seconds,
    )


def print_config_summary(settings: Settings, config_path: str) -> None:
    print(f"Configuration OK: {config_path}")
    print(f"  parent_interface        = {settings.parent_interface}")
    print(f"  wan_interface           = {settings.wan_interface}")
    print(f"  vlan_id / pcp           = {settings.vlan_id} / {settings.pcp}")
    print(f"  mac                     = {settings.mac_str}")
    print(f"  vendor_class            = {settings.vendor_class.decode('ascii')}")
    print(f"  max_message_size        = {settings.max_message_size}")
    print(f"  parameter_request_list  = {','.join(str(x) for x in settings.parameter_request_list)}")
    print(f"  ip_tos                  = 0x{settings.ip_tos:02x}")
    print(f"  initial_ip_hint         = {settings.initial_ip_hint or '<none>'}")
    print(f"  client_id_mode          = {settings.client_id_mode}")
    print(f"  routing_table           = {settings.routing_table}")
    print(f"  source_rule_priority    = {settings.source_rule_priority}")
    print(f"  manage_source_rule      = {settings.manage_source_rule}")
    print(f"  freeze_native_udhcpc    = {settings.freeze_native_udhcpc}")
    print(f"  data_dir                = {settings.data_dir}")
    print(f"  health_target           = {settings.health_target}")


def iface_exists(name: str) -> bool:
    return Path(f"/sys/class/net/{name}").exists()


def iface_carrier(name: str) -> bool:
    return read_text(Path(f"/sys/class/net/{name}/carrier"), "0") == "1"


def find_udhcpc_pids(settings: Settings) -> List[int]:
    found: List[int] = []
    proc = Path("/proc")
    if not proc.exists():
        return found

    for p in proc.iterdir():
        if not p.name.isdigit():
            continue
        try:
            cmd = (p / "cmdline").read_bytes().replace(b"\x00", b" ").decode(errors="ignore")
        except Exception:
            continue
        if "udhcpc" in cmd and settings.wan_interface in cmd:
            found.append(int(p.name))
    return found


def proc_state(pid: int) -> str:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("State:"):
                return line.split()[1]
    except Exception:
        pass
    return "?"


def freeze_unifi_dhcp(settings: Settings) -> bool:
    if not settings.freeze_native_udhcpc:
        return False

    newly_stopped = False
    for pid in find_udhcpc_pids(settings):
        try:
            state = proc_state(pid)
            if state != "T":
                os.kill(pid, signal.SIGSTOP)
                newly_stopped = True
                log(f"Frozen native UniFi udhcpc PID {pid}")
            STOPPED_UDHCPC.add(pid)
        except ProcessLookupError:
            pass
        except Exception as exc:
            log(f"Unable to freeze udhcpc PID {pid}: {exc}")
    return newly_stopped


def resume_stopped_udhcpc() -> None:
    for pid in list(STOPPED_UDHCPC):
        try:
            os.kill(pid, signal.SIGCONT)
        except Exception:
            pass


def signal_handler(signum, frame) -> None:
    del signum, frame
    global RUNNING
    RUNNING = False


def ensure_interface_and_mac(settings: Settings) -> Tuple[bool, bool]:
    if not iface_exists(settings.parent_interface) or not iface_exists(settings.wan_interface):
        return False, False

    run_cmd(["ip", "link", "set", "dev", settings.parent_interface, "up"])

    current = read_text(Path(f"/sys/class/net/{settings.wan_interface}/address")).lower()
    changed = False

    if current != settings.mac_str:
        log(f"WAN MAC {current or '?'} -> {settings.mac_str}")
        run_cmd(["ip", "link", "set", "dev", settings.wan_interface, "down"])
        run_cmd(
            ["ip", "link", "set", "dev", settings.wan_interface, "address", settings.mac_str],
            check=True,
        )
        changed = True

    run_cmd(["ip", "link", "set", "dev", settings.wan_interface, "up"], check=True)
    return True, changed


def checksum(data: bytes) -> int:
    if len(data) & 1:
        data += b"\x00"
    total = sum(struct.unpack("!%dH" % (len(data) // 2), data))
    total = (total & 0xFFFF) + (total >> 16)
    total = (total & 0xFFFF) + (total >> 16)
    return (~total) & 0xFFFF


def dhcp_opt(code: int, value: bytes) -> bytes:
    if len(value) > 255:
        raise ValueError(f"DHCP option {code} is longer than 255 bytes")
    return bytes([code, len(value)]) + value


def client_id_option(settings: Settings) -> bytes:
    if settings.client_id_mode == "none":
        return b""
    return dhcp_opt(61, b"\x01" + settings.mac)


def bootp(settings: Settings, xid: int, client_ip: str = "0.0.0.0") -> bytes:
    flags = 0x8000 if settings.bootp_broadcast_flag else 0x0000
    return struct.pack(
        "!BBBBIHH4s4s4s4s16s64s128s",
        1,  # BOOTREQUEST
        1,  # Ethernet
        6,  # hlen
        0,
        xid,
        0,  # secs
        flags,
        socket.inet_aton(client_ip),  # ciaddr
        b"\x00" * 4,  # yiaddr
        b"\x00" * 4,  # siaddr
        b"\x00" * 4,  # giaddr
        settings.mac + b"\x00" * 10,
        b"\x00" * 64,
        b"\x00" * 128,
    )


def build_discover(settings: Settings, xid: int, ip_hint: Optional[str]) -> bytes:
    options = DHCP_MAGIC_COOKIE
    options += dhcp_opt(53, b"\x01")
    options += client_id_option(settings)
    options += dhcp_opt(60, settings.vendor_class)
    options += dhcp_opt(57, struct.pack("!H", settings.max_message_size))
    if ip_hint:
        options += dhcp_opt(50, socket.inet_aton(ip_hint))
    options += dhcp_opt(55, settings.parameter_request_list)
    options += b"\xff\x00"
    return bootp(settings, xid) + options


def build_request_selecting(settings: Settings, xid: int, offered_ip: str, server_id: str) -> bytes:
    options = DHCP_MAGIC_COOKIE
    options += dhcp_opt(53, b"\x03")
    options += client_id_option(settings)
    options += dhcp_opt(60, settings.vendor_class)
    options += dhcp_opt(57, struct.pack("!H", settings.max_message_size))
    options += dhcp_opt(50, socket.inet_aton(offered_ip))
    options += dhcp_opt(54, socket.inet_aton(server_id))
    options += dhcp_opt(55, settings.parameter_request_list)
    options += b"\xff\x00"
    return bootp(settings, xid) + options


def build_request_renewing(settings: Settings, xid: int, ip: str) -> bytes:
    # RFC 2131 4.3.6: the address goes in ciaddr, Options 50 and 54 are absent.
    options = DHCP_MAGIC_COOKIE
    options += dhcp_opt(53, b"\x03")
    options += client_id_option(settings)
    options += dhcp_opt(60, settings.vendor_class)
    options += dhcp_opt(57, struct.pack("!H", settings.max_message_size))
    options += dhcp_opt(55, settings.parameter_request_list)
    options += b"\xff\x00"
    return bootp(settings, xid, ip) + options


def make_frame(settings: Settings, payload: bytes, source_ip: str = "0.0.0.0") -> bytes:
    src_ip = socket.inet_aton(source_ip)
    dst_ip = socket.inet_aton("255.255.255.255")

    udp_len = 8 + len(payload)
    udp0 = struct.pack("!HHHH", DHCP_CLIENT_PORT, DHCP_SERVER_PORT, udp_len, 0)
    pseudo = src_ip + dst_ip + struct.pack("!BBH", 0, socket.IPPROTO_UDP, udp_len)
    udp_sum = checksum(pseudo + udp0 + payload) or 0xFFFF
    udp = struct.pack("!HHHH", DHCP_CLIENT_PORT, DHCP_SERVER_PORT, udp_len, udp_sum)

    ip_len = 20 + udp_len
    ip0 = struct.pack(
        "!BBHHHBBH4s4s",
        0x45,
        settings.ip_tos,
        ip_len,
        0,
        0,
        64,
        socket.IPPROTO_UDP,
        0,
        src_ip,
        dst_ip,
    )
    ip_sum = checksum(ip0)
    ip_header = struct.pack(
        "!BBHHHBBH4s4s",
        0x45,
        settings.ip_tos,
        ip_len,
        0,
        0,
        64,
        socket.IPPROTO_UDP,
        ip_sum,
        src_ip,
        dst_ip,
    )

    vlan_tci = ((settings.pcp & 0x7) << 13) | (settings.vlan_id & 0x0FFF)
    ethernet = (
        b"\xff" * 6
        + settings.mac
        + struct.pack("!HHH", ETH_P_8021Q, vlan_tci, ETH_P_IP)
    )
    return ethernet + ip_header + udp + payload


def parse_options(dhcp: bytes) -> Dict[int, bytes]:
    result: Dict[int, bytes] = {}
    pos = 240
    while pos < len(dhcp):
        code = dhcp[pos]
        pos += 1
        if code == 0:
            continue
        if code == 255:
            break
        if pos >= len(dhcp):
            break
        length = dhcp[pos]
        pos += 1
        value = dhcp[pos : pos + length]
        pos += length
        result[code] = value
    return result


def parse_reply(settings: Settings, frame: bytes, expected_xid: int):
    if len(frame) < 42:
        return None

    ether_type = struct.unpack("!H", frame[12:14])[0]
    if ether_type == ETH_P_8021Q:
        if len(frame) < 46:
            return None
        vlan_tci = struct.unpack("!H", frame[14:16])[0]
        if (vlan_tci & 0x0FFF) != settings.vlan_id:
            return None
        if struct.unpack("!H", frame[16:18])[0] != ETH_P_IP:
            return None
        ip_offset = 18
    elif ether_type == ETH_P_IP:
        # Some NIC/kernel paths can present RX packets with the VLAN header stripped.
        ip_offset = 14
    else:
        return None

    if len(frame) < ip_offset + 20:
        return None
    ihl = (frame[ip_offset] & 0x0F) * 4
    if frame[ip_offset + 9] != socket.IPPROTO_UDP:
        return None

    udp_offset = ip_offset + ihl
    if len(frame) < udp_offset + 8:
        return None
    sport, dport = struct.unpack("!HH", frame[udp_offset : udp_offset + 4])
    if sport != DHCP_SERVER_PORT or dport != DHCP_CLIENT_PORT:
        return None

    dhcp = frame[udp_offset + 8 :]
    if len(dhcp) < 240 or dhcp[0] != 2:
        return None
    if struct.unpack("!I", dhcp[4:8])[0] != expected_xid:
        return None
    if dhcp[236:240] != DHCP_MAGIC_COOKIE:
        return None
    if dhcp[28:34] != settings.mac:
        return None

    options = parse_options(dhcp)
    if 53 not in options or not options[53]:
        return None
    message_type = options[53][0]
    yiaddr = socket.inet_ntoa(dhcp[16:20])
    return message_type, yiaddr, options


def open_dhcp_socket(settings: Settings) -> socket.socket:
    """Open a raw socket on the WAN parent that receives only DHCP replies.

    A lease is renewed while traffic is flowing. On a fast line Python cannot read
    every packet, so the kernel has to drop the others or the reply may get lost.
    """
    program = (
        (0x20, 0, 0, 0xFFFFF004),  # 0  load the packet type
        (0x15, 9, 0, 4),  # 1  outgoing: drop
        (0x28, 0, 0, 12),  # 2  load the EtherType
        (0x15, 6, 0, ETH_P_8021Q),  # 3  VLAN tag still in the frame: accept, parse_reply() checks it
        (0x15, 0, 6, ETH_P_IP),  # 4  not IPv4: drop
        (0x30, 0, 0, 23),  # 5  load the IP protocol
        (0x15, 0, 4, socket.IPPROTO_UDP),  # 6  not UDP: drop
        (0xB1, 0, 0, 14),  # 7  X = IP header length
        (0x48, 0, 0, 14),  # 8  load the UDP source port
        (0x15, 0, 1, DHCP_SERVER_PORT),  # 9  not from a DHCP server: drop
        (0x06, 0, 0, 65535),  # 10 accept
        (0x06, 0, 0, 0),  # 11 drop
    )
    code = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *step) for step in program))
    sock = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(ETH_P_ALL))
    try:
        sock.setsockopt(
            socket.SOL_SOCKET, SO_ATTACH_FILTER, struct.pack("HP", len(program), ctypes.addressof(code))
        )
    except OSError as exc:
        log(f"DHCP packet filter not available, continuing without it: {exc}")
    sock.bind((settings.parent_interface, 0))
    return sock


def wait_reply(settings: Settings, sock: socket.socket, xid: int, wanted: int, timeout: float):
    deadline = time.monotonic() + timeout
    while RUNNING and time.monotonic() < deadline:
        sock.settimeout(min(0.5, max(0.1, deadline - time.monotonic())))
        try:
            frame = sock.recv(65535)
        except socket.timeout:
            continue
        reply = parse_reply(settings, frame, xid)
        if not reply:
            continue
        if reply[0] == 6:  # DHCPNAK
            return "NAK", reply[1], reply[2]
        if reply[0] == wanted:
            return reply
    return None


def decode_ipv4_list(raw: bytes) -> List[str]:
    return [
        socket.inet_ntoa(raw[i : i + 4])
        for i in range(0, len(raw), 4)
        if len(raw[i : i + 4]) == 4
    ]


def ipv4_or_none(raw: Optional[bytes]) -> Optional[str]:
    if raw is not None and len(raw) == 4:
        return socket.inet_ntoa(raw)
    return None


def lease_from_ack(ip: str, options: Dict[int, bytes]) -> Dict[str, object]:
    if 1 not in options or len(options[1]) != 4:
        raise RuntimeError("DHCPACK does not contain a valid subnet mask (Option 1)")
    if 3 not in options or len(options[3]) < 4:
        raise RuntimeError("DHCPACK does not contain a valid gateway (Option 3)")
    if 54 not in options or len(options[54]) != 4:
        raise RuntimeError("DHCPACK does not contain a valid server identifier (Option 54)")

    netmask = socket.inet_ntoa(options[1])
    prefix = ipaddress.IPv4Network(f"0.0.0.0/{netmask}").prefixlen
    network = str(ipaddress.IPv4Network(f"{ip}/{prefix}", strict=False))
    gateway = socket.inet_ntoa(options[3][:4])
    server = socket.inet_ntoa(options[54])
    dns = decode_ipv4_list(options.get(6, b""))

    lease_time = (
        struct.unpack("!I", options[51])[0]
        if 51 in options and len(options[51]) == 4
        else 3600
    )
    t1 = (
        struct.unpack("!I", options[58])[0]
        if 58 in options and len(options[58]) == 4
        else max(300, lease_time // 2)
    )
    t2 = (
        struct.unpack("!I", options[59])[0]
        if 59 in options and len(options[59]) == 4
        else int(lease_time * 0.875)
    )

    domain_name = None
    if 15 in options:
        domain_name = options[15].decode("ascii", errors="replace")

    time_offset = None
    if 2 in options and len(options[2]) == 4:
        time_offset = struct.unpack("!i", options[2])[0]

    return {
        "ip": ip,
        "netmask": netmask,
        "prefix": prefix,
        "network": network,
        "gateway": gateway,
        "server": server,
        "dns": dns,
        "broadcast": ipv4_or_none(options.get(28)),
        "domain_name": domain_name,
        "time_offset": time_offset,
        "lease_time": lease_time,
        "t1": t1,
        "t2": t2,
        "option_43_hex": options.get(43, b"").hex() or None,
        "option_120_hex": options.get(120, b"").hex() or None,
        "option_121_hex": options.get(121, b"").hex() or None,
        "option_249_hex": options.get(249, b"").hex() or None,
        "option_212_6rd_hex": options.get(212, b"").hex() or None,
        "acquired_at": int(time.time()),
    }


def save_lease(settings: Settings, lease: Dict[str, object]) -> None:
    tmp = settings.lease_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(lease, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, settings.lease_file)


def load_lease(settings: Settings) -> Optional[Dict[str, object]]:
    try:
        lease = json.loads(settings.lease_file.read_text(encoding="utf-8"))
        return lease if "ip" in lease else None
    except Exception:
        return None


def renew_lease(settings: Settings, lease: Dict[str, object]) -> Optional[Dict[str, object]]:
    """Extend the current lease without interrupting traffic.

    On the line studied a DISCOVER makes Fastweb close the running session, so a
    full DORA stops traffic for some seconds. A broadcast REQUEST for the address
    in use (RFC 2131 REBINDING) is acknowledged with the session left untouched;
    the same request sent to the server's own address is not answered.

    Returns None when nobody answers, raises LeaseRefused when the server says no.
    """
    ip = str(lease["ip"])
    sock = open_dhcp_socket(settings)
    try:
        for attempt in range(1, 4):
            if not RUNNING:
                return None
            xid = secrets.randbits(32)
            log(f"DHCPREQUEST renewal attempt {attempt} ip={ip} xid=0x{xid:08x}")
            sock.send(make_frame(settings, build_request_renewing(settings, xid, ip), ip))
            reply = wait_reply(settings, sock, xid, 5, settings.ack_timeout_seconds)
            if not reply:
                continue
            kind, leased_ip, options = reply
            if kind == "NAK" or leased_ip != ip:
                raise LeaseRefused("the server refused to renew the current address")
            renewed = lease_from_ack(leased_ip, options)
            save_lease(settings, renewed)
            return renewed
    finally:
        sock.close()
    return None


def acquire_lease(settings: Settings, ip_hint: Optional[str] = None) -> Dict[str, object]:
    hints: List[Optional[str]] = []
    if ip_hint:
        hints.append(ip_hint)
    hints.append(None)

    # Remove duplicate entries while preserving order.
    unique_hints: List[Optional[str]] = []
    for item in hints:
        if item not in unique_hints:
            unique_hints.append(item)

    sock = open_dhcp_socket(settings)

    try:
        for hint in unique_hints:
            for attempt in range(1, 4):
                if not RUNNING:
                    raise RuntimeError("stop requested")
                xid = secrets.randbits(32)
                log(
                    f"DHCPDISCOVER attempt {attempt} "
                    f"hint={hint or '-'} xid=0x{xid:08x}"
                )
                sock.send(make_frame(settings, build_discover(settings, xid, hint)))

                offer = wait_reply(
                    settings,
                    sock,
                    xid,
                    2,
                    settings.offer_timeout_seconds,
                )
                if not offer or offer[0] == "NAK":
                    continue

                _, offered_ip, offer_options = offer
                if 54 not in offer_options or len(offer_options[54]) != 4:
                    log("Ignoring DHCPOFFER without a valid Server-ID")
                    continue
                server_id = socket.inet_ntoa(offer_options[54])
                log(f"DHCPOFFER {offered_ip} from {server_id}")

                sock.send(
                    make_frame(
                        settings,
                        build_request_selecting(settings, xid, offered_ip, server_id),
                    )
                )
                ack = wait_reply(
                    settings,
                    sock,
                    xid,
                    5,
                    settings.ack_timeout_seconds,
                )
                if not ack or ack[0] == "NAK":
                    log("No DHCPACK; retrying")
                    continue

                _, leased_ip, ack_options = ack
                lease = lease_from_ack(leased_ip, ack_options)
                save_lease(settings, lease)
                log(
                    f"DHCPACK {lease['ip']}/{lease['prefix']} "
                    f"gw {lease['gateway']} lease {lease['lease_time']}s "
                    f"T1 {lease['t1']}s T2 {lease['t2']}s"
                )
                return lease
    finally:
        sock.close()

    raise RuntimeError("Unable to obtain a DHCP lease")


def current_ipv4_cidr(settings: Settings) -> Optional[str]:
    result = run_cmd(
        ["ip", "-4", "-o", "addr", "show", "dev", settings.wan_interface, "scope", "global"],
        capture=True,
    )
    if not result or result.returncode != 0 or not result.stdout:
        return None
    parts = result.stdout.split()
    try:
        return parts[parts.index("inet") + 1]
    except Exception:
        return None


def routing_table_aliases(settings: Settings) -> Set[str]:
    aliases: Set[str] = {str(settings.routing_table)}
    try:
        numeric = int(settings.routing_table, 10)
    except ValueError:
        numeric = None

    paths = [Path("/etc/iproute2/rt_tables")]
    directory = Path("/etc/iproute2/rt_tables.d")
    if directory.is_dir():
        paths.extend(sorted(directory.glob("*.conf")))

    for path in paths:
        try:
            for raw_line in path.read_text().splitlines():
                line = raw_line.split("#", 1)[0].strip()
                if not line:
                    continue
                fields = line.split()
                if len(fields) < 2:
                    continue
                table_id, table_name = fields[0], fields[1]
                if table_id == settings.routing_table or table_name == settings.routing_table:
                    aliases.update({table_id, table_name})
                if numeric is not None and table_id.isdigit() and int(table_id) == numeric:
                    aliases.update({table_id, table_name})
        except Exception:
            continue
    return aliases


def source_rule_exists(settings: Settings, ip: str) -> bool:
    result = run_cmd(["ip", "rule", "show"], capture=True)
    if not result or result.returncode != 0:
        return False
    aliases = routing_table_aliases(settings)
    for line in result.stdout.splitlines():
        rule = parse_source_rule(line)
        if rule and rule[1] == ip and rule[2] in aliases:
            return True
    return False


def parse_source_rule(line: str) -> Optional[Tuple[int, str, str]]:
    """Return (priority, source, table) for a plain "from X lookup T" rule."""
    fields = line.replace(":", " ", 1).split()
    if len(fields) != 5 or fields[1] != "from" or fields[3] != "lookup":
        return None
    return int(fields[0]), fields[2], fields[4]


def delete_stale_source_rules(settings: Settings, ip: str) -> None:
    # Remove only what this project may have installed for a previous address: a
    # plain source rule, at our priority, towards our table. UniFi's own rules
    # can share the same priority and must be left alone.
    result = run_cmd(["ip", "rule", "show"], capture=True)
    if not result or result.returncode != 0:
        return
    aliases = routing_table_aliases(settings)
    for line in result.stdout.splitlines():
        rule = parse_source_rule(line)
        if not rule:
            continue
        priority, source, table = rule
        single_address = source != "all" and "/" not in source
        if priority == settings.source_rule_priority and single_address and source != ip and table in aliases:
            log(f"Removing stale source rule for {source}")
            run_cmd(["ip", "rule", "del", "priority", str(priority), "from", source, "lookup", table])


def ensure_source_rule(settings: Settings, ip: str) -> None:
    if not settings.manage_source_rule:
        return
    if source_rule_exists(settings, ip):
        return
    delete_stale_source_rules(settings, ip)
    run_cmd(
        [
            "ip",
            "rule",
            "add",
            "priority",
            str(settings.source_rule_priority),
            "from",
            ip,
            "lookup",
            settings.routing_table,
        ],
        check=True,
    )


def apply_lease(settings: Settings, lease: Dict[str, object]) -> None:
    ip = str(lease["ip"])
    prefix = int(lease["prefix"])
    desired = f"{ip}/{prefix}"

    if current_ipv4_cidr(settings) != desired:
        log(f"Configuring {settings.wan_interface}: {desired}")
        run_cmd(["ip", "addr", "flush", "dev", settings.wan_interface, "scope", "global"])
        run_cmd(["ip", "addr", "add", desired, "dev", settings.wan_interface], check=True)

    run_cmd(["ip", "route", "flush", "table", settings.routing_table])
    run_cmd(
        [
            "ip",
            "route",
            "replace",
            str(lease["network"]),
            "dev",
            settings.wan_interface,
            "src",
            ip,
            "table",
            settings.routing_table,
        ],
        check=True,
    )
    run_cmd(
        [
            "ip",
            "route",
            "replace",
            "default",
            "via",
            str(lease["gateway"]),
            "dev",
            settings.wan_interface,
            "table",
            settings.routing_table,
        ],
        check=True,
    )
    ensure_source_rule(settings, ip)


def kernel_state_ok(settings: Settings, lease: Dict[str, object]) -> bool:
    ip = str(lease["ip"])
    prefix = int(lease["prefix"])
    if current_ipv4_cidr(settings) != f"{ip}/{prefix}":
        return False

    result = run_cmd(["ip", "route", "show", "table", settings.routing_table], capture=True)
    text = result.stdout if result and result.returncode == 0 else ""
    if f"default via {lease['gateway']} dev {settings.wan_interface}" not in text:
        return False
    if str(lease["network"]) not in text:
        return False
    if settings.manage_source_rule and not source_rule_exists(settings, ip):
        return False
    return True


def ping_ok(settings: Settings, ip: str) -> bool:
    result = run_cmd(
        ["ping", "-I", ip, "-c", "1", "-W", "2", settings.health_target]
    )
    return bool(result and result.returncode == 0)


def renewal_times(settings: Settings, lease: Dict[str, object], now: float) -> Tuple[float, float]:
    """Return when to start renewing and until when renewing alone is enough (7/8 of the lease)."""
    start = max(300, int(lease["t1"]) - settings.renew_before_t1_seconds)
    return now + start, now + int(lease["lease_time"]) * 0.875


def watchdog(settings: Settings) -> None:
    log("FromFastwebToUbiquiti watchdog started")
    lease = load_lease(settings)
    ip_hint = str(lease["ip"]) if lease else settings.initial_ip_hint
    need_dora = True
    next_renew = 0.0
    renew_until = 0.0
    next_health = 0.0
    health_failures = 0
    waiting_for_interface = False

    while RUNNING:
        if not iface_exists(settings.wan_interface) or not iface_exists(settings.parent_interface):
            if not waiting_for_interface:
                waiting_for_interface = True
                log(
                    f"Waiting for {settings.wan_interface} (parent {settings.parent_interface}): "
                    f"set VLAN ID {settings.vlan_id} on this WAN in UniFi, or fix [wan] in the configuration"
                )
            pause(settings.interface_poll_seconds)
            continue
        waiting_for_interface = False

        new_udhcpc = freeze_unifi_dhcp(settings)

        try:
            ready, mac_changed = ensure_interface_and_mac(settings)
        except Exception as exc:
            log(f"Interface configuration error: {exc}")
            pause(settings.dora_retry_seconds)
            continue

        if not ready:
            pause(settings.interface_poll_seconds)
            continue

        if new_udhcpc:
            need_dora = True
            log("New native UniFi udhcpc detected: scheduling a new DORA")
        if mac_changed:
            need_dora = True

        if lease and not kernel_state_ok(settings, lease):
            try:
                log("Restoring WAN address/routing from the last lease")
                apply_lease(settings, lease)
            except Exception as exc:
                log(f"Lease restore failed: {exc}")
                need_dora = True

        now = time.monotonic()
        if lease and not need_dora and now >= next_renew and iface_carrier(settings.parent_interface):
            try:
                renewed = renew_lease(settings, lease)
            except Exception as exc:
                log(f"Renewal failed: {exc}")
                need_dora = True
                continue
            if not RUNNING:
                break
            now = time.monotonic()
            if renewed:
                lease = renewed
                next_renew, renew_until = renewal_times(settings, lease, now)
                log(f"Lease renewed: {lease['ip']}/{lease['prefix']} for {lease['lease_time']}s")
            elif now < renew_until:
                # The lease is still valid: asking again later is better than a
                # DISCOVER, which would stop traffic. Wait half of the time left,
                # as RFC 2131 4.4.5 suggests.
                next_renew = min(renew_until, now + max(MIN_RENEW_RETRY_SECONDS, (renew_until - now) / 2))
                log(f"Renewal not answered; the lease is still valid, retrying in {next_renew - now:.0f}s")
            else:
                need_dora = True
                log("Lease about to expire without a renewal: scheduling a new DORA")
            continue

        if need_dora or not lease or now >= next_renew:
            if not iface_carrier(settings.parent_interface):
                log("WAN parent interface has no carrier; waiting")
                pause(settings.dora_retry_seconds)
                continue

            try:
                lease = acquire_lease(settings, ip_hint)
                ip_hint = str(lease["ip"])
                apply_lease(settings, lease)
                next_renew, renew_until = renewal_times(settings, lease, time.monotonic())
                next_health = time.monotonic() + min(10, settings.health_interval_seconds)
                health_failures = 0
                need_dora = False
                dns_text = ",".join(str(x) for x in lease.get("dns", [])) or "-"
                log(
                    f"WAN ONLINE: {lease['ip']}/{lease['prefix']} -> {lease['gateway']} "
                    f"DNS {dns_text}"
                )
            except Exception as exc:
                log(f"DORA failed: {exc}")
                pause(settings.dora_retry_seconds)
                continue

        now = time.monotonic()
        if lease and now >= next_health:
            next_health = now + settings.health_interval_seconds
            if ping_ok(settings, str(lease["ip"])):
                health_failures = 0
            else:
                health_failures += 1
                log(
                    f"Health-check failed "
                    f"({health_failures}/{settings.health_failures_before_redora})"
                )
                if health_failures >= settings.health_failures_before_redora:
                    need_dora = True
                    health_failures = 0
                    log("Connectivity considered lost: scheduling a new DORA")

        pause(settings.interface_poll_seconds)

    log("Watchdog stopping; resuming native udhcpc processes frozen by this instance")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Configurable DHCP fingerprint client/watchdog for Fastweb on Ubiquiti gateways"
    )
    parser.add_argument(
        "--config",
        default=DEFAULT_CONFIG,
        help=f"INI configuration file (default: {DEFAULT_CONFIG})",
    )
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="validate the configuration and exit without touching the network",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        settings = load_settings(args.config)
    except ConfigError as exc:
        print(f"CONFIG ERROR: {exc}", file=sys.stderr)
        return 2

    if args.check_config:
        print_config_summary(settings, args.config)
        return 0

    if os.geteuid() != 0:
        print("ERROR: this program must run as root", file=sys.stderr)
        return 1

    settings.data_dir.mkdir(parents=True, exist_ok=True)

    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)

    try:
        watchdog(settings)
        return 0
    finally:
        resume_stopped_udhcpc()


if __name__ == "__main__":
    raise SystemExit(main())

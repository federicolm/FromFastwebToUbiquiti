"""Reading and checking config.ini."""

import configparser
import contextlib
import dataclasses
import io
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

import fromfastwebtoubiquiti as ff
from tests.common import MAC, MAC_BYTES, ROOT, VENDOR, config_text, load


class ConfigTest(unittest.TestCase):
    def test_example_must_be_filled_in(self):
        with self.assertRaisesRegex(ff.ConfigError, "example values"):
            ff.load_settings(str(ROOT / "config.example.ini"))
        with self.assertRaisesRegex(ff.ConfigError, "example values"):
            load(config_text(mac=ff.EXAMPLE_MAC))

    def test_filled_in_example(self):
        settings = load(config_text(initial_ip_hint="203.0.113.42"))
        self.assertEqual((settings.parent_interface, settings.wan_interface), ("eth4", "eth4.835"))
        self.assertEqual((settings.vlan_id, settings.pcp, settings.mac), (835, 0, MAC_BYTES))
        self.assertEqual(settings.vendor_class, VENDOR.encode())
        self.assertEqual(list(settings.parameter_request_list), [1, 2, 3, 6, 28, 33, 43, 120, 121, 249, 212])
        self.assertEqual((settings.max_message_size, settings.ip_tos), (1472, 0xA0))
        self.assertEqual((settings.initial_ip_hint, settings.client_id_mode), ("203.0.113.42", "mac"))
        self.assertFalse(settings.bootp_broadcast_flag)
        self.assertEqual((settings.routing_table, settings.source_rule_priority), ("201", 32502))

    def test_example_documents_every_setting(self):
        example = configparser.ConfigParser(interpolation=None)
        example.read(ROOT / "config.example.ini", encoding="utf-8")
        documented = {key for section in example.sections() for key in example[section]}
        self.assertEqual(documented, {field.name for field in dataclasses.fields(ff.Settings)} - {"mac_str"})

    def test_missing_lines(self):
        mandatory = set()
        for field in dataclasses.fields(ff.Settings):
            if field.name == "mac_str":
                continue
            # The defaults are the values shown in the example. The exception is ip_tos,
            # which without its line is 0x00 and not the 0xa0 of the original router.
            expected = load(config_text(**({"ip_tos": "0x00"} if field.name == "ip_tos" else {})))
            try:
                self.assertEqual(load(config_text(**{field.name: None})), expected, field.name)
            except ff.ConfigError:
                mandatory.add(field.name)
        self.assertEqual(
            mandatory,
            {"parent_interface", "wan_interface", "vlan_id", "mac", "vendor_class", "max_message_size"}
            | {"parameter_request_list", "routing_table"},
        )

    def test_files_saved_on_windows(self):
        windows = config_text().replace("\n", "\r\n").encode("utf-8")
        self.assertEqual(load(windows), load(config_text()))
        self.assertEqual(load(b"\xef\xbb\xbf" + windows), load(config_text()))

    def test_mac_notations(self):
        for text in (MAC.upper(), MAC.replace(":", "-")):
            self.assertEqual(load(config_text(mac=text)).mac, MAC_BYTES)

    def test_wrong_values_name_the_field(self):
        wrong = [
            ("vendor_class", f'"{VENDOR}"'),
            ("vendor_class", f"{VENDOR}  # my router"),
            ("vendor_class", "SERCOMM_è"),
            ("vlan_id", "835   # fastweb"),
            ("vlan_id", "4095"),
            ("pcp", "8"),
            ("mac", "02:aa:bb:cc:dd"),
            ("max_message_size", "100"),
            ("parameter_request_list", "1,2,x"),
            ("parameter_request_list", "1,2,300"),
            ("ip_tos", "0x100"),
            ("initial_ip_hint", "203.0.113.42/25"),
            ("client_id_mode", "duid"),
            ("bootp_broadcast_flag", "maybe"),
            ("routing_table", ""),
            ("source_rule_priority", "40000"),
            ("data_dir", "relative/path"),
            ("health_interval_seconds", "0"),
            ("health_failures_before_redora", "0"),
            ("renew_before_t1_seconds", "-1"),
            ("dora_retry_seconds", "0"),
        ]
        labels = {"mac": "MAC address", "parameter_request_list": "PRL"}
        for key, value in wrong:
            with self.subTest(key=key, value=value):
                with self.assertRaisesRegex(ff.ConfigError, labels.get(key, key)):
                    load(config_text(**{key: value}))
        for key in ("interface_poll_seconds", "offer_timeout_seconds", "ack_timeout_seconds"):
            for value in ("0", "soon"):
                with self.subTest(key=key, value=value), self.assertRaises(ff.ConfigError):
                    load(config_text(**{key: value}))

    def test_unreadable_files(self):
        with self.assertRaisesRegex(ff.ConfigError, "not found"):
            ff.load_settings("no-such-file.ini")
        for content in (b"", b"mac = 1\n", "[wan]\n# è\n".encode("latin-1")):
            with self.subTest(content=content), self.assertRaises(ff.ConfigError):
                load(content)

    def test_check_config_command(self):
        def check(text):
            out, err = io.StringIO(), io.StringIO()
            with tempfile.TemporaryDirectory() as folder:
                path = pathlib.Path(folder, "config.ini")
                path.write_text(text, encoding="utf-8")
                with mock.patch.object(sys, "argv", ["ff", "--config", str(path), "--check-config"]):
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        return ff.main(), out.getvalue(), err.getvalue()

        data_dir = "/fromfastwebtoubiquiti-test/must-not-be-created"
        code, out, _ = check(config_text(data_dir=data_dir))
        self.assertEqual(code, 0)
        self.assertIn("Configuration OK", out)
        self.assertFalse(pathlib.Path(data_dir).parent.exists())
        code, _, err = check(config_text(vlan_id="0"))
        self.assertEqual(code, 2)  # the systemd unit does not restart the service on this code
        self.assertIn("CONFIG ERROR: [wan] vlan_id", err)


if __name__ == "__main__":
    unittest.main()

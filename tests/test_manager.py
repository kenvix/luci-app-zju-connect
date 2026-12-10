import importlib.util
from importlib.machinery import SourceFileLoader
import contextlib
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "root" / "usr" / "libexec" / "zju-connect-manager"

try:
    import fcntl  # noqa: F401
except ImportError:
    sys.modules["fcntl"] = types.ModuleType("fcntl")

loader = SourceFileLoader("zju_connect_manager", str(MODULE_PATH))
spec = importlib.util.spec_from_loader(loader.name, loader)
manager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manager)
manager.SHARE = ROOT / "root" / "usr" / "share" / "zju-connect"


class ManagerTests(unittest.TestCase):
    def test_retry_settings_defaults_custom_values_and_upstream_toml(self):
        main = {"server_address": "vpn.example.edu", "routing_mode": "upstream"}
        cfg, plan = manager.settings(main, [], require_server=True)

        self.assertEqual(
            {name: plan[name] for name in ("retry_interval", "max_failures", "failure_reset_after")},
            {"retry_interval": 30, "max_failures": 3, "failure_reset_after": 300},
        )

        custom_main = {
            **main,
            "retry_interval": "1",
            "max_failures": "0",
            "failure_reset_after": "0",
        }
        custom_cfg, custom_plan = manager.settings(custom_main, [], require_server=True)
        self.assertEqual(
            {name: custom_plan[name] for name in ("retry_interval", "max_failures", "failure_reset_after")},
            {"retry_interval": 1, "max_failures": 0, "failure_reset_after": 0},
        )

        retry_names = ("retry_interval", "max_failures", "failure_reset_after")
        for upstream_cfg in (cfg, custom_cfg):
            upstream_toml = manager.toml(upstream_cfg)
            for name in retry_names:
                self.assertNotIn(name, upstream_cfg)
                self.assertNotIn(name, upstream_toml)

    def test_retry_settings_accept_inclusive_boundaries(self):
        main = {"server_address": "vpn.example.edu", "routing_mode": "upstream"}
        cases = (
            ({"retry_interval": "1", "max_failures": "0", "failure_reset_after": "0"},
             {"retry_interval": 1, "max_failures": 0, "failure_reset_after": 0}),
            ({"retry_interval": "3600", "max_failures": "1000", "failure_reset_after": "86400"},
             {"retry_interval": 3600, "max_failures": 1000, "failure_reset_after": 86400}),
        )
        for overrides, expected in cases:
            with self.subTest(overrides=overrides):
                _, plan = manager.settings({**main, **overrides}, [], require_server=True)
                self.assertEqual(
                    {name: plan[name] for name in expected},
                    expected,
                )

    def test_retry_settings_reject_values_outside_boundaries(self):
        main = {"server_address": "vpn.example.edu", "routing_mode": "upstream"}
        invalid_values = (
            ("retry_interval", "0"),
            ("retry_interval", "3601"),
            ("retry_interval", "1.5"),
            ("max_failures", "-1"),
            ("max_failures", "1001"),
            ("failure_reset_after", "-1"),
            ("failure_reset_after", "86401"),
        )
        for name, value in invalid_values:
            with self.subTest(name=name, value=value), self.assertRaisesRegex(ValueError, name):
                manager.settings({**main, name: value}, [], require_server=True)

    def test_load_uci_parses_export_through_mocked_command(self):
        exported = """package zju-connect
config client 'main'
	option enabled '1'
	option server_address 'vpn.example.edu'
	option username 'alice smith'
	option password ''
	list networks '10.20.0.0/16'
	list networks '192.168.20.0/24'
config forward 'ssh'
	option enabled '1'
	option bind_address '127.0.0.1:2222'
"""
        with patch.object(manager, "command", return_value=SimpleNamespace(stdout=exported)) as command:
            main, sections = manager.load_uci()

        command.assert_called_once_with(["uci", "-q", "-n", "export", "zju-connect"])
        self.assertEqual(main[".type"], "client")
        self.assertEqual(main[".name"], "main")
        self.assertEqual(main["server_address"], "vpn.example.edu")
        self.assertEqual(main["username"], "alice smith")
        self.assertEqual(main["password"], "")
        self.assertEqual(main["networks"], ["10.20.0.0/16", "192.168.20.0/24"])
        self.assertEqual(sections[1][".name"], "ssh")

    def test_custom_routing_forces_unsafe_upstream_options_off(self):
        main = {
            "server_address": "vpn.example.edu",
            "routing_mode": "custom",
            "tcp_tunnel_mode": "1",
            "tun_mode": "0",
            "add_route": "1",
            "disable_zju_config": "0",
            "disable_remote_dns": "0",
            "secondary_dns_server": "1.1.1.1",
            "remote_dns_server": "8.8.8.8",
            "dns_hijack": "1",
            "fake_ip": "1",
            "dns_server_bind": "0.0.0.0:53",
        }

        config, plan = manager.settings(main, [], require_server=True)

        self.assertTrue(config["tun_mode"])
        for field in ("tcp_tunnel_mode", "add_route", "dns_hijack", "fake_ip"):
            self.assertFalse(config[field], field)
        self.assertTrue(config["disable_zju_config"])
        self.assertTrue(config["disable_remote_dns"])
        for field in ("secondary_dns_server", "remote_dns_server", "dns_server_bind"):
            self.assertEqual(config[field], "", field)
        self.assertEqual(plan["mode"], "custom")

    def test_network_list_accepts_only_strict_allowed_ipv4_cidrs(self):
        self.assertEqual(
            manager.network_list(["10.8.0.0/16", "192.168.40.0/24", "10.8.0.0/16"]),
            ["10.8.0.0/16", "192.168.40.0/24"],
        )
        for invalid in (
            "10.8.0.1/16",  # host bits set
            "2001:db8::/32",
            "0.0.0.0/0",
            "127.0.0.0/8",
            "169.254.0.0/16",
            "224.0.0.0/4",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                manager.network_list([invalid])

    def test_toml_serialization_roundtrips_through_tomllib(self):
        import tomllib

        config = {
            "server_address": "vpn.example.edu",
            "username": 'Alice "A"\\Smith\nsecondary line',
            "tun_mode": True,
            "server_port": 443,
            "networks": ["10.20.0.0/16", "192.168.5.0/24"],
            "port_forwarding": [
                {"network_type": "tcp", "bind_address": "127.0.0.1:22", "remote_address": "10.20.0.8:22"}
            ],
        }

        self.assertEqual(tomllib.loads(manager.toml(config)), config)

    def test_redact_removes_configured_secrets_and_sensitive_assignments(self):
        config = {
            "password": "pw-value-991",
            "sign_key": "key-value-772",
            "cas_ticket": "ticket-value-663",
        }

        redacted = manager.redact(
            "password=pw-value-991 sign_key=key-value-772 "
            "cas_ticket=ticket-value-663 token: session-token-554",
            config,
        )

        for secret in (*config.values(), "session-token-554"):
            self.assertNotIn(secret, redacted)
        self.assertGreaterEqual(redacted.count("[redacted]"), 4)

    def test_supported_config_omits_missing_optional_capabilities_and_rejects_used_ones(self):
        capabilities = {"installed": True, "flags": ["server", "port", "tun-mode"]}
        config = {
            "server_address": "vpn.example.edu",
            "server_port": 443,
            "tun_mode": True,
            "username": "",
            "debug_dump": False,
            "custom_dns": [],
        }

        self.assertEqual(
            manager.supported_config(config, capabilities),
            {"server_address": "vpn.example.edu", "server_port": 443, "tun_mode": True},
        )
        config["debug_dump"] = True
        with self.assertRaisesRegex(ValueError, "does not support debug_dump"):
            manager.supported_config(config, capabilities)

    def test_policy_generates_expected_ip_and_nft_commands(self):
        plan = {
            "mode": "custom",
            "enabled": True,
            "kill_switch": True,
            "masquerade": True,
            "tun_device": "ZJU-Connect0",
            "networks": ["10.20.0.0/24"],
            "bypass": ["10.20.0.128/25"],
            "lan": ["br-lan"],
        }
        calls = []

        def fake_command(argv, *, check=True, timeout=15, data=None):
            calls.append((argv, data))
            if argv[:5] == ["ip", "-j", "-4", "rule", "show"]:
                return SimpleNamespace(stdout="[]", stderr="", returncode=0)
            if argv[:6] == ["ip", "-j", "-4", "route", "show", "table"]:
                return SimpleNamespace(stdout="[]", stderr="", returncode=0)
            if argv[:4] == ["nft", "list", "table", "inet"]:
                return SimpleNamespace(stdout="", stderr="", returncode=1)
            if argv[:5] == ["nft", "-j", "list", "table", "inet"]:
                return SimpleNamespace(stdout='{"nftables": []}', stderr="", returncode=0)
            return SimpleNamespace(stdout="", stderr="", returncode=0)

        with contextlib.nullcontext(tempfile.mkdtemp(prefix="zju-manager-test-")) as temp_dir:
            with patch.object(manager, "RUN", Path(temp_dir)), \
                    patch.object(manager, "command", side_effect=fake_command), \
                    patch.object(manager, "nft_json", return_value=[]), \
                    patch.object(manager.os, "O_NOFOLLOW", 0, create=True):
                manager.Policy(plan).update(True)

            argv_calls = [argv for argv, _ in calls]
            self.assertIn(["ip", "-4", "route", "add", "10.20.0.0/25", "dev", "ZJU-Connect0", "table", "20220"], argv_calls)
            self.assertFalse(any("10.20.0.128/25" in argv for argv in argv_calls))
            self.assertIn(["ip", "-4", "rule", "add", "pref", "100", "lookup", "20220"], argv_calls)
            nft_scripts = [data for argv, data in calls if argv == ["nft", "-f", "-"]]
            self.assertEqual(len(nft_scripts), 2)
            self.assertIn("ip daddr { 10.20.0.128/25 } return", nft_scripts[0])
            self.assertIn('ip daddr { 10.20.0.0/25 } oifname != "ZJU-Connect0" reject', nft_scripts[0])
            self.assertIn('ip daddr { 10.20.0.0/25 } oifname "ZJU-Connect0" iifname != { "br-lan" } reject', nft_scripts[0])
            self.assertIn('oifname "ZJU-Connect0" ip daddr { 10.20.0.0/25 } masquerade', nft_scripts[0])
            self.assertIn('insert rule inet fw4 forward iifname { "br-lan" } oifname "ZJU-Connect0" ip daddr { 10.20.0.0/25 } counter accept', nft_scripts[1])
            self.assertIn('comment "luci-zju-connect"', nft_scripts[1])
            self.assertTrue((Path(temp_dir) / "forward-managed.nft").read_text(encoding="utf-8"))

    def test_capture_records_upstream_tun_interface_name(self):
        plan = {"mode": "custom"}
        supervisor = manager.Supervisor({}, plan, {"installed": True, "flags": []})

        with patch.object(manager, "atomic"):
            supervisor.capture("Interface Name: ZJU-")
            self.assertNotIn("tun_device", plan)
            supervisor.capture("Connect0\n")

        self.assertEqual(plan["tun_device"], "ZJU-Connect0")

    def test_policy_resets_only_selected_network_conntrack_when_fw4_has_flowtable(self):
        plan = {
            "mode": "custom",
            "enabled": True,
            "kill_switch": True,
            "masquerade": False,
            "networks": ["10.40.0.0/16"],
            "bypass": [],
            "lan": [],
        }
        calls = []

        def fake_command(argv, *, check=True, timeout=15, data=None):
            calls.append((argv, check))
            if argv[:5] == ["ip", "-j", "-4", "rule", "show"]:
                return SimpleNamespace(stdout="[]", stderr="", returncode=0)
            if argv[:6] == ["ip", "-j", "-4", "route", "show", "table"]:
                return SimpleNamespace(stdout="[]", stderr="", returncode=0)
            if argv[:4] == ["nft", "list", "table", "inet"]:
                return SimpleNamespace(stdout="", stderr="", returncode=1)
            if argv == ["nft", "-j", "list", "table", "inet", "fw4"]:
                return SimpleNamespace(
                    stdout='{"nftables": [{"flowtable": {"name": "wan_ft"}}]}',
                    stderr="",
                    returncode=0,
                )
            if argv[:5] == ["nft", "-j", "list", "table", "inet"]:
                return SimpleNamespace(stdout='{"nftables": []}', stderr="", returncode=0)
            if argv[0] == "conntrack":
                return SimpleNamespace(stdout="", stderr="", returncode=1)
            return SimpleNamespace(stdout="", stderr="", returncode=0)

        with contextlib.nullcontext(tempfile.mkdtemp(prefix="zju-manager-test-")) as temp_dir:
            with patch.object(manager, "RUN", Path(temp_dir)), \
                    patch.object(manager, "command", side_effect=fake_command), \
                    patch.object(manager, "nft_json", return_value=[]), \
                    patch.object(manager.os, "O_NOFOLLOW", 0, create=True):
                manager.Policy(plan).update(True)

        self.assertEqual(
            [(argv, check) for argv, check in calls if argv[0] == "conntrack"],
            [(["conntrack", "-D", "-f", "ipv4", "-d", "10.40.0.0/16"], False)],
        )
        self.assertFalse(any(argv[:3] == ["nft", "flush", "flowtable"] for argv, _ in calls))
        self.assertFalse(any(argv[:2] == ["conntrack", "-F"] for argv, _ in calls))

    def test_online_interface_checks_explicit_tun_name(self):
        result = SimpleNamespace(stdout='[{"addr_info": [{"local": "10.0.0.2"}]}]', returncode=0)
        with patch.object(manager, "command", return_value=result) as command:
            self.assertTrue(manager.online_interface("ZJU-Connect0"))

        command.assert_called_once_with(
            ["ip", "-j", "-4", "address", "show", "dev", "ZJU-Connect0"], check=False
        )

    def test_empty_lan_list_disables_forwarding_rule(self):
        plan = {"lan": [], "networks": ["10.20.0.0/16"]}
        self.assertEqual(manager.forward_rules(plan), "")

    def test_broad_bypass_exceptions_win_regardless_of_order(self):
        network = ["10.0.0.0/8"]
        for bypass in (
            ["10.0.0.0/8", "10.10.0.0/16"],
            ["10.10.0.0/16", "10.0.0.0/8"],
        ):
            with self.subTest(bypass=bypass):
                self.assertEqual(manager.exclude_networks(network, bypass), [])

    def test_socket_rejects_authentication_responses_with_line_breaks(self):
        class Child:
            def __init__(self):
                self.stdin = io.BytesIO()

            @staticmethod
            def poll():
                return None

        child = Child()
        supervisor = manager.Supervisor({}, {"mode": "custom"}, {"installed": True, "flags": []})
        supervisor.child = child

        class MockConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def settimeout(self, _timeout):
                pass

            def connect(self, _path):
                pass

            def sendall(self, data):
                request = json.loads(data)
                try:
                    response = supervisor.respond(request)
                except ValueError as exc:
                    response = {"error": str(exc)}
                self.response = json.dumps(response).encode()

            def recv(self, _size):
                return self.response

        with contextlib.nullcontext(tempfile.mkdtemp(prefix="zju-manager-test-")) as temp_dir:
            with patch.object(manager, "RUN", Path(temp_dir)), \
                    patch.object(manager.socket, "AF_UNIX", 1, create=True), \
                    patch.object(manager.socket, "socket", side_effect=lambda *_args: MockConnection()):
                reply = manager.rpc_call("respond", {"value": "accepted-code\nforged-command"})

        self.assertIn("error", reply)
        self.assertEqual(child.stdin.getvalue(), b"")
        self.assertEqual(supervisor.transient_secrets, [])


if __name__ == "__main__":
    unittest.main()

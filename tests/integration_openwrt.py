#!/usr/bin/env python3
"""Exercise policy routing and nftables inside the dedicated OpenWrt test netns."""

import importlib.util
from importlib.machinery import SourceFileLoader
import json
import multiprocessing
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest


EXPECTED_NETNS = "zju-luci-test-20261210"
MANAGER_PATH = Path("/usr/libexec/zju-connect-manager")
TEST_NETWORK = "198.18.10.0/24"
TEST_BYPASS = "198.18.10.42/32"
TEST_TARGET = "198.18.10.50"
TEST_TUN_ADDRESS = "192.0.2.1/24"
TEST_LINKS = ("dummywan", "br-lan", "ZJU-Connect")


def command(argv, *, data=None, check=True):
    result = subprocess.run(argv, input=data, text=True, capture_output=True)
    if check and result.returncode:
        raise AssertionError(
            f"Command failed ({result.returncode}): {argv}\n{result.stdout}{result.stderr}"
        )
    return result


def load_manager():
    loader = SourceFileLoader("zju_connect_manager", str(MANAGER_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def run_supervisor(manager, cfg, plan, caps, run_dir, binary):
    manager.RUN = Path(run_dir)
    manager.BINARY = binary
    manager.load_uci = lambda: ({"enabled": "0", "routing_mode": "custom"}, [])
    manager.Supervisor(cfg, plan, caps).run()


def wait_for(predicate, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return bool(predicate())


def process_exists(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class OpenWrtPolicyIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        namespace = command(["ip", "netns", "identify", str(os.getpid())]).stdout.strip()
        if namespace != EXPECTED_NETNS:
            raise RuntimeError(f"Refusing network changes in namespace {namespace!r}")
        if os.geteuid() != 0:
            raise RuntimeError("Run this test as root inside the dedicated test namespace")
        if not MANAGER_PATH.is_file():
            raise RuntimeError(f"Manager not found at {MANAGER_PATH}")

        for name in TEST_LINKS:
            if command(["ip", "link", "show", "dev", name], check=False).returncode == 0:
                raise RuntimeError(f"Test interface already exists: {name}")
        if command(["ip", "-4", "route", "show", "default"]).stdout.strip():
            raise RuntimeError("Test namespace already has an IPv4 default route")
        for argv in (
            ["nft", "list", "table", "inet", "fw4"],
            ["nft", "list", "table", "inet", "zju_connect"],
        ):
            if command(argv, check=False).returncode == 0:
                raise RuntimeError(f"Test namespace already has nft table: {argv[-1]}")
        rules = json.loads(command(["ip", "-j", "-4", "rule", "show"]).stdout)
        if any(item.get("priority") == int("100") for item in rules):
            raise RuntimeError("Test namespace already uses policy rule priority 100")
        routes = json.loads(command(["ip", "-j", "-4", "route", "show", "table", "20220"], check=False).stdout or '[]')
        if routes:
            raise RuntimeError("Test namespace already has routes in table 20220")

        cls.manager = load_manager()
        cls.manager.RUN = Path(tempfile.mkdtemp(prefix="zju-openwrt-integration-"))
        cls.plan = {
            "mode": "custom",
            "enabled": True,
            "kill_switch": True,
            "masquerade": True,
            "networks": [TEST_NETWORK],
            "bypass": [TEST_BYPASS],
            "lan": ["br-lan"],
        }
        cls.policy = cls.manager.Policy(cls.plan)
        cls.created_links = []
        cls.created_fw4 = False
        try:
            for name in TEST_LINKS:
                command(["ip", "link", "add", name, "type", "dummy"])
                cls.created_links.append(name)
                command(["ip", "link", "set", "dev", name, "up"])
            command(["ip", "addr", "add", TEST_TUN_ADDRESS, "dev", "ZJU-Connect"])
            command(["ip", "route", "add", "default", "dev", "dummywan"])
            command(
                ["nft", "-f", "-"],
                data=(
                    "table inet fw4 {\n"
                    " chain forward { type filter hook forward priority filter; policy accept; }\n"
                    "}\n"
                ),
            )
            cls.created_fw4 = True
        except Exception:
            cls.cleanup()
            raise

    @classmethod
    def cleanup(cls):
        if getattr(cls, "policy", None) is not None:
            try:
                disabled = dict(cls.plan)
                disabled["enabled"] = False
                cls.manager.Policy(disabled).update(False, force=True)
            except Exception:
                pass
        command(["ip", "-4", "rule", "del", "pref", "100", "lookup", "20220"], check=False)
        command(["ip", "-4", "route", "flush", "table", "20220"], check=False)
        command(["nft", "delete", "table", "inet", "zju_connect"], check=False)
        if getattr(cls, "created_fw4", False):
            command(["nft", "delete", "table", "inet", "fw4"], check=False)
            cls.created_fw4 = False
        for name in reversed(getattr(cls, "created_links", [])):
            command(["ip", "link", "delete", "dev", name], check=False)
        cls.created_links = []

    @classmethod
    def tearDownClass(cls):
        cls.cleanup()
        run_dir = getattr(cls, "manager", None)
        if run_dir is not None:
            print(f"Manager test data left in {cls.manager.RUN}")

    def route_get(self, address):
        return command(["ip", "-4", "route", "get", address], check=False)

    def test_policy_transitions_and_firewall_recovery(self):
        self.policy.update(False, force=True)
        offline = self.route_get(TEST_TARGET)
        self.assertIn("unreachable", (offline.stdout + offline.stderr).lower())

        self.policy.update(True, force=True)
        online = self.route_get(TEST_TARGET)
        self.assertEqual(online.returncode, 0, online.stderr)
        self.assertIn("dev ZJU-Connect", online.stdout)
        bypass = self.route_get("198.18.10.42")
        self.assertEqual(bypass.returncode, 0, bypass.stderr)
        self.assertIn("dev dummywan", bypass.stdout)

        guards = command(["nft", "list", "table", "inet", "zju_connect"]).stdout
        self.assertIn("return", guards)
        self.assertIn("reject", guards)
        self.assertIn("masquerade", guards)
        fw4 = command(["nft", "-a", "list", "chain", "inet", "fw4", "forward"]).stdout
        self.assertIn('comment "luci-zju-connect"', fw4)

        command(["nft", "flush", "chain", "inet", "fw4", "forward"])
        self.policy.update(True)
        restored = command(["nft", "-a", "list", "chain", "inet", "fw4", "forward"]).stdout
        self.assertIn('comment "luci-zju-connect"', restored)

        self.policy.update(False, force=True)
        offline_again = self.route_get(TEST_TARGET)
        self.assertIn("unreachable", (offline_again.stdout + offline_again.stderr).lower())

        disabled = dict(self.plan)
        disabled["enabled"] = False
        self.manager.Policy(disabled).update(False, force=True)
        rules = json.loads(command(["ip", "-j", "-4", "rule", "show"]).stdout)
        self.assertFalse(any(item.get("priority") == 100 and item.get("table") == 20220 for item in rules))
        self.assertNotEqual(command(["nft", "list", "table", "inet", "zju_connect"], check=False).returncode, 0)

    def test_supervisor_socket_redacts_authentication_and_stops_fake_client(self):
        caps = self.manager.capabilities()
        cfg, plan = self.manager.settings(
            {
                "server_address": "127.0.0.1",
                "routing_mode": "upstream",
                "enabled": "0",
                "socks_bind": "",
            },
            [],
            require_server=True,
        )
        run_dir = Path(tempfile.mkdtemp(prefix="zju-supervisor-integration-"))
        fake_binary = run_dir / "fake-zju-connect"
        fake_pid_file = run_dir / "fake-client.pid"
        fake_source = f'''#!{sys.executable}
import os
import signal
import subprocess
import sys
import time

def stop(_signum, _frame):
    subprocess.run(["ip", "link", "delete", "dev", "ZJU-Connect"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    raise SystemExit(0)

signal.signal(signal.SIGTERM, stop)
with open({str(fake_pid_file)!r}, "w", encoding="utf-8") as stream:
    stream.write(str(os.getpid()))
print("Authentication code: ", end="", flush=True)
submitted = sys.stdin.readline().rstrip("\\r\\n")
print("\\nsubmitted=" + submitted, flush=True)
subprocess.run(["ip", "link", "add", "ZJU-Connect", "type", "dummy"], check=True,
               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
subprocess.run(["ip", "addr", "add", "192.0.2.10/24", "dev", "ZJU-Connect"], check=True,
               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
subprocess.run(["ip", "link", "set", "dev", "ZJU-Connect", "up"], check=True,
               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
while True:
    time.sleep(1)
'''
        fake_binary.write_text(fake_source, encoding="utf-8")
        fake_binary.chmod(0o755)

        self.assertEqual(command(["ip", "link", "delete", "dev", "ZJU-Connect"]).returncode, 0)
        old_run, old_binary = self.manager.RUN, self.manager.BINARY
        self.manager.RUN = run_dir
        self.manager.BINARY = str(fake_binary)
        context = multiprocessing.get_context("fork")
        process = context.Process(
            target=run_supervisor,
            args=(self.manager, cfg, plan, caps, str(run_dir), str(fake_binary)),
        )
        fake_pid = None
        try:
            process.start()
            logs_path = run_dir / "logs.json"
            self.assertTrue(
                wait_for(
                    lambda: fake_pid_file.is_file()
                    and logs_path.is_file()
                    and "Authentication code:" in "\n".join(
                        json.loads(logs_path.read_text(encoding="utf-8"))
                    )
                ),
                "fake client did not emit its prompt",
            )
            fake_pid = int(fake_pid_file.read_text(encoding="utf-8"))
            secret = "integration-auth-secret-4381"
            reply = self.manager.rpc_call("respond", {"value": secret})
            self.assertEqual(reply, {"ok": True})

            logs_contain_redacted_response = wait_for(
                lambda: logs_path.is_file()
                and "submitted=[redacted]" in "\n".join(
                    json.loads(logs_path.read_text(encoding="utf-8"))
                )
            )
            self.assertTrue(logs_contain_redacted_response, "fake client response was not logged")
            logs = json.loads(logs_path.read_text(encoding="utf-8"))
            self.assertNotIn(secret, "\n".join(logs))

            status_path = run_dir / "status.json"
            interface_ready = wait_for(
                lambda: status_path.is_file()
                and json.loads(status_path.read_text(encoding="utf-8")).get("interface_ready")
            )
            self.assertTrue(interface_ready, "Supervisor did not report the IPv4 interface as ready")

            os.kill(process.pid, signal.SIGTERM)
            process.join(timeout=15)
            self.assertFalse(process.is_alive(), "Supervisor did not stop after SIGTERM")
            self.assertEqual(process.exitcode, 0)
            self.assertTrue(wait_for(lambda: not process_exists(fake_pid), timeout=5))
            self.assertNotEqual(command(["ip", "link", "show", "dev", "ZJU-Connect"], check=False).returncode, 0)
            rules = json.loads(command(["ip", "-j", "-4", "rule", "show"]).stdout)
            self.assertFalse(
                any(item.get("priority") == 100 and str(item.get("table")) == "20220" for item in rules)
            )
            routes = json.loads(
                command(["ip", "-j", "-4", "route", "show", "table", "20220"], check=False).stdout or "[]"
            )
            self.assertEqual(routes, [])
            self.assertNotEqual(
                command(["nft", "list", "table", "inet", "zju_connect"], check=False).returncode,
                0,
            )
        finally:
            if process.pid is not None and process.is_alive():
                os.kill(process.pid, signal.SIGTERM)
                process.join(timeout=15)
            if process.pid is not None and process.is_alive():
                os.kill(process.pid, signal.SIGKILL)
                process.join(timeout=3)
            if fake_pid is not None and process_exists(fake_pid):
                os.kill(fake_pid, signal.SIGTERM)
                wait_for(lambda: not process_exists(fake_pid), timeout=5)
            self.manager.RUN, self.manager.BINARY = old_run, old_binary
            if command(["ip", "link", "show", "dev", "ZJU-Connect"], check=False).returncode == 0:
                command(["ip", "link", "delete", "dev", "ZJU-Connect"], check=False)

    def test_supervisor_stops_after_configured_retry_limit(self):
        caps = self.manager.capabilities()
        cfg, plan = self.manager.settings(
            {
                "server_address": "127.0.0.1",
                "routing_mode": "upstream",
                "enabled": "0",
                "retry_interval": "1",
                "max_failures": "2",
                "failure_reset_after": "0",
            },
            [],
            require_server=True,
        )
        run_dir = Path(tempfile.mkdtemp(prefix="zju-supervisor-retry-integration-"))
        fake_binary = run_dir / "fake-zju-connect"
        launch_file = run_dir / "launches.txt"
        fake_source = f'''#!{sys.executable}
from pathlib import Path

with Path({str(launch_file)!r}).open("a", encoding="utf-8") as stream:
    stream.write("launch\\n")
raise SystemExit(1)
'''
        fake_binary.write_text(fake_source, encoding="utf-8")
        fake_binary.chmod(0o755)

        old_run, old_binary = self.manager.RUN, self.manager.BINARY
        self.manager.RUN = run_dir
        self.manager.BINARY = str(fake_binary)
        context = multiprocessing.get_context("fork")
        process = context.Process(
            target=run_supervisor,
            args=(self.manager, cfg, plan, caps, str(run_dir), str(fake_binary)),
        )
        try:
            process.start()
            status_path = run_dir / "status.json"
            exhausted = wait_for(
                lambda: status_path.is_file()
                and json.loads(status_path.read_text(encoding="utf-8")).get("exhausted") is True,
                timeout=15,
            )
            self.assertTrue(exhausted, "Supervisor did not report the configured retry limit")
            process.join(timeout=5)
            self.assertFalse(process.is_alive(), "Supervisor did not stop after reaching the retry limit")
            self.assertEqual(process.exitcode, 0)

            launches = launch_file.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(launches), 2)
            final_status = json.loads(status_path.read_text(encoding="utf-8"))
            self.assertEqual(final_status.get("retry_count"), 2)
            self.assertTrue(final_status.get("exhausted"))
            self.assertFalse(final_status.get("running"))
            self.assertEqual(
                final_status.get("error"),
                "Automatic retry limit reached. Start the service to retry.",
            )
        finally:
            if process.pid is not None and process.is_alive():
                os.kill(process.pid, signal.SIGTERM)
                process.join(timeout=15)
            if process.pid is not None and process.is_alive():
                os.kill(process.pid, signal.SIGKILL)
                process.join(timeout=3)
            self.manager.RUN, self.manager.BINARY = old_run, old_binary


if __name__ == "__main__":
    unittest.main(verbosity=2)

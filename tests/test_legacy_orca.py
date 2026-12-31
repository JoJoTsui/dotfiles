"""Linux notebook Orca startup with a disposable profile and loopback listener."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HELPER = Path(__file__).resolve().parents[1] / "deployment/legacy/orca-up.py"
LAUNCHER = """#!/usr/bin/env python3
import json, os, socket, sys, time
from pathlib import Path

home = Path.home()
assert os.environ["XDG_CONFIG_HOME"] == str(home / ".config")
assert os.environ["ORCA_USER_DATA_PATH"] == str(home / ".config/orca")
pidfile = home / "pid"
if sys.argv[1:] == ["status", "--environment", "local", "--json"]:
    pid = int(pidfile.read_text()) if pidfile.exists() else None
    if not pid and (home / "cold.json").exists():
        print((home / "cold.json").read_text())
        sys.exit(0)
    print(json.dumps({"ok": True, "result": {
        "app": {"running": bool(pid), "pid": pid},
        "runtime": {"reachable": bool(pid), "state": "ready" if pid else "not_running",
                    **({"connectionState": "connected"} if pid else {})}}}))
    sys.exit(0)

with (home / "starts").open("a") as log:
    print(*sys.argv[1:], file=log)
assert os.getsid(0) == os.getpid()
time.sleep(1 if (home / "slow").exists() else 0.2)
with socket.socket() as server:
    server.bind((sys.argv[3], int(sys.argv[5])))
    server.listen()
    pidfile.write_text(str(os.getpid()))
    end = time.monotonic() + 25
    while home.exists() and time.monotonic() < end:
        time.sleep(0.05)
"""


@unittest.skipUnless(sys.platform == "linux", "Linux listener ownership")
class OrcaStartupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.profile = self.home / ".config/orca"
        self.profile.mkdir(parents=True)
        (self.profile / "orchestration.db").touch()
        self.launcher = self.home / ".local/bin/orca-ide"
        self.launcher.parent.mkdir(parents=True)
        self.launcher.write_text(LAUNCHER)
        self.launcher.chmod(0o755)
        self.env = {
            "PATH": os.environ["PATH"], "HOME": str(self.home),
            "ORCA_USER_DATA_PATH": str(self.home / "foreign"), "XDG_CONFIG_HOME": str(self.home / "foreign"),
        }

    def run_helper(self, port):
        return subprocess.run([sys.executable, str(HELPER), "--port", str(port)],
                              env=self.env, text=True, capture_output=True, timeout=10, check=False)

    def free_port(self):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            return reservation.getsockname()[1]

    def test_cold_start_survives_relink_and_reuses_the_verified_server(self):
        port = self.free_port()
        with ThreadPoolExecutor(max_workers=2) as pool:
            concurrent = list(pool.map(self.run_helper, [port, port]))
        for result in [*concurrent, self.run_helper(port)]:
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / "starts").read_text().splitlines(),
                         [f"serve --bind 127.0.0.1 --port {port} --no-pairing --supervise"])

    def test_stale_bootstrap_leaves_lock_recovery_to_orca(self):
        lock = self.profile / "orcad.lock"
        lock.write_text("prior boot")
        (self.home / "cold.json").write_text(json.dumps({"ok": True, "result": {
            "app": {"running": False, "pid": None},
            "runtime": {"state": "stale_bootstrap", "reachable": False},
        }}))
        port = self.free_port()
        result = self.run_helper(port)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(lock.read_text(), "prior boot")
        self.assertEqual((self.home / "starts").read_text().splitlines(),
                         [f"serve --bind 127.0.0.1 --port {port} --no-pairing --supervise"])

    def test_interrupted_relink_does_not_duplicate_a_slow_supervisor(self):
        port = self.free_port()
        starts = self.home / "starts"
        (self.home / "slow").touch()
        with subprocess.Popen([sys.executable, str(HELPER), "--port", str(port)], env=self.env) as relink:
            try:
                deadline = time.monotonic() + 5
                while not starts.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(starts.exists())
            finally:
                relink.terminate()  # Simulate losing the SSH session during startup.
        result = self.run_helper(port)
        self.assertEqual(len(starts.read_text().splitlines()), 1)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unknown_or_contradictory_status_never_starts_a_supervisor(self):
        port = self.free_port()
        for state in ("stale_bootstrap", "not_running"):
            for app, runtime in [
                ({"running": True}, {}), ({"pid": os.getpid()}, {}),
                ({}, {"reachable": True}), ({}, {"connectionState": "connected"}),
                ({}, {"reachable": 0}), ({}, {"state": "unknown"}),
            ]:
                (self.home / "cold.json").write_text(json.dumps({"ok": True, "result": {
                    "app": {"running": False, "pid": None, **app},
                    "runtime": {"state": state, "reachable": False, "connectionState": None, **runtime},
                }}))
                self.assertNotEqual(self.run_helper(port).returncode, 0)
        for invalid in ("{", "null", '{"ok":true,"result":{"app":{"running":false},"runtime":{"state":"not_running"}}}'):
            (self.home / "cold.json").write_text(invalid)
            self.assertNotEqual(self.run_helper(port).returncode, 0)
        self.assertFalse((self.home / "starts").exists())

    def test_foreign_listener_and_wrong_pid_never_start_or_replace_orca(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            pidfile = self.home / "pid"
            for pid in (None, os.getppid()):
                if pid is not None:
                    pidfile.write_text(str(pid))
                result = self.run_helper(port)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.home / "starts").exists())
            pidfile.write_text(str(os.getpid()))
            self.assertEqual(self.run_helper(port).returncode, 0)
            self.assertFalse((self.home / "starts").exists())

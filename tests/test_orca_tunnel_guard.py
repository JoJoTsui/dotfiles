"""Native Windows tests for the standalone Orca SSH guard. No live pairing is used."""

import os
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parents[1] / "deployment/orca/tunnel-guard.ps1"
WINDOWS = Path(os.environ.get("SystemRoot", r"C:\Windows"))
POWERSHELL = WINDOWS / "System32/WindowsPowerShell/v1.0/powershell.exe"
CSC = WINDOWS / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


@unittest.skipUnless(
    os.name == "nt" and POWERSHELL.is_file() and CSC.is_file(),
    "requires Windows PowerShell and .NET",
)
class TunnelGuardTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory(prefix="orca guard ")
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)
        self.env = dict(
            os.environ,
            HOME=str(self.root),
            USERPROFILE=str(self.root),
            LOCALAPPDATA=str(self.root / "local"),
            APPDATA=str(self.root / "roaming"),
        )
        self.blocker = socket.socket()
        self.addCleanup(self.blocker.close)
        self.blocker.bind(("127.0.0.1", 0))
        self.blocker.listen()
        self.port = self.blocker.getsockname()[1]

    def command(self, action, *args):
        return [
            POWERSHELL,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(GUARD),
            action,
            "-Port",
            str(self.port),
            *map(str, args),
        ]

    def invoke(self, action, *args, success=True):
        result = subprocess.run(
            self.command(action, *args),
            check=False,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result.stdout.strip()

    def wait_for(self, expected):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            state = self.invoke("Status")
            if state == expected:
                return
            time.sleep(0.15)
        self.fail(f"Expected {expected}, last state was {state}")

    def test_guard_respects_foreign_listener_recovers_and_stops(self):
        # Fail the first connection. On the next one lose the socket while the
        # process stays alive. The third one exits when it receives a connection.
        fixture = self.root / "fixture.cs"
        fixture.write_text(
            r"""
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
class Fixture {
    static int Main(string[] args) {
        Directory.SetCurrentDirectory(AppDomain.CurrentDomain.BaseDirectory);
        File.AppendAllText("attempts", string.Join(" ", args) + Environment.NewLine);
        int attempt = File.ReadAllLines("attempts").Length;
        if (attempt == 1) return 255;
        string[] mapping = args[Array.IndexOf(args, "-L") + 1].Split(':');
        var server = new TcpListener(IPAddress.Loopback, int.Parse(mapping[1]));
        server.Start();
        if (server.AcceptTcpClientAsync().Wait(45000)) {
            server.Stop();
            if (attempt == 2) System.Threading.Thread.Sleep(45000);
        }
        return 0;
    }
}
""",
            encoding="ascii",
        )
        ssh = self.root / "ssh.exe"
        subprocess.run([CSC, "/nologo", f"/out:{ssh}", fixture], check=True, timeout=30)
        args = ("-SshPath", ssh)
        attempts = self.root / "attempts"
        self.assertEqual(self.invoke("Status"), "stopped")
        owner = subprocess.Popen(
            self.command("Run", *args),
            env=self.env,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            self.wait_for("occupied")
            self.invoke("Run", *args)
            self.assertFalse(attempts.exists())
            self.blocker.settimeout(0.15)
            with self.assertRaises(socket.timeout):
                self.blocker.accept()
            self.blocker.close()
            self.wait_for("listening")
            for expected in (3, 4):
                with socket.create_connection(("127.0.0.1", self.port), timeout=3):
                    pass
                deadline = time.monotonic() + 15
                while (
                    len(attempts.read_text().splitlines()) < expected
                    and time.monotonic() < deadline
                ):
                    time.sleep(0.1)
                self.assertEqual(len(attempts.read_text().splitlines()), expected)
                self.wait_for("listening")
            flags = attempts.read_text().splitlines()[0].split()
            for required in (
                "-n",
                "-N",
                "-T",
                "StrictHostKeyChecking=yes",
                "BatchMode=yes",
                "ExitOnForwardFailure=yes",
                "UpdateHostKeys=no",
                "ForwardAgent=no",
                "ServerAliveInterval=30",
                "ServerAliveCountMax=3",
                "ControlPath=none",
            ):
                self.assertIn(required, flags)
            self.assertEqual(
                flags[-3:],
                ["-L", f"127.0.0.1:{self.port}:127.0.0.1:{self.port}", "workhorse"],
            )
        finally:
            self.invoke("Stop")
            self.assertEqual(owner.wait(timeout=8), 0)
        self.assertEqual(self.invoke("Status"), "stopped")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", self.port))

    def test_startup_uses_verified_copy_and_preserves_foreign_files(self):
        options = ("-TargetHome", self.root)
        startup = (
            self.root / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup"
        )
        installed = self.root / "AppData/Local/dotfiles/orca-t9k/tunnel-guard.ps1"
        link = startup / f"Orca T9K tunnel {self.port}.lnk"
        self.invoke("Register", *options)
        self.assertEqual(installed.read_bytes(), GUARD.read_bytes())
        shortcut = subprocess.run(
            [
                POWERSHELL,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                (
                    "$link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK); "
                    "$link.TargetPath; $link.Arguments; $link.WorkingDirectory"
                ),
            ],
            env=dict(self.env, LINK=str(link)),
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        )
        target, arguments, directory = shortcut.stdout.splitlines()
        self.assertEqual(Path(target), POWERSHELL)
        self.assertEqual(
            arguments,
            f'-NoProfile -NonInteractive -WindowStyle Hidden -File "{installed}" Run -Port {self.port}',
        )
        self.assertEqual(Path(directory), installed.parent)
        original = link.read_bytes()
        self.invoke("Register", *options)
        self.assertEqual(list(startup.iterdir()), [link])
        self.assertEqual(link.read_bytes(), original)
        self.assertEqual(self.invoke("Status"), "stopped")
        self.invoke("Unregister", *options)
        self.assertFalse(link.exists())
        self.invoke("Unregister", *options)
        installed.write_bytes(b"device-owned")
        self.invoke("Register", *options, success=False)
        self.assertEqual(installed.read_bytes(), b"device-owned")
        self.assertFalse(link.exists())
        installed.write_bytes(GUARD.read_bytes())
        link.write_bytes(b"another application's shortcut")
        for action in ("Register", "Unregister"):
            self.invoke(action, *options, success=False)
            self.assertEqual(link.read_bytes(), b"another application's shortcut")

    def test_stopping_during_an_outage_preserves_the_codex_writer_lock(self):
        import msvcrt

        lock = self.root / ".codex/thread-writer-locks/existing.lock"
        lock.parent.mkdir(parents=True)
        lock.write_bytes(b"held by another client")
        with lock.open("r+b") as active:
            msvcrt.locking(active.fileno(), msvcrt.LK_NBLCK, 1)
            owner = subprocess.Popen(
                self.command("Run", "-SshPath", self.root / "missing.exe"),
                env=self.env,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            try:
                self.wait_for("occupied")
                self.invoke("Stop", "-TargetHome", self.root, success=False)
                self.assertEqual(self.invoke("Status"), "occupied")
                self.blocker.close()
                self.wait_for("waiting")
            finally:
                self.invoke("Stop")
                self.assertEqual(owner.wait(timeout=8), 0)
            msvcrt.locking(active.fileno(), msvcrt.LK_UNLCK, 1)
            self.assertEqual(active.read(), b"held by another client")
            self.assertEqual(lock.read_bytes(), b"held by another client")

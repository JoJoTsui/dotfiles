"""Exercise native Ego Lite discovery and installation without a browser or network."""

import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(SOURCE), *sys.path]):
    from dot_local.lib.dotfiles import ego_native as ego


class NativeTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = root / "test user"
        self.home.mkdir()
        self.temp = root / "downloads"
        self.temp.mkdir()
        self.windows = self.home / "Citro Labs/ego lite/Application"
        self.apps = self.home / "Applications"
        self.urls = []
        self.reject = None
        self.cpu = "arm64"
        self.enterContext(patch.object(tempfile, "tempdir", str(self.temp)))

        def sandbox(path):
            return root / "system" if path == "/Applications" else Path(path)

        paths = self.enterContext(patch.object(ego, "Path", side_effect=sandbox))
        paths.home.side_effect = lambda: self.home
        self.enterContext(
            patch.object(ego, "_windows_dirs", return_value=[self.windows])
        )
        self.enterContext(patch.dict(os.environ, SystemRoot=str(root / "system")))
        self.host = self.enterContext(patch.object(ego, "sys"))
        self.host.platform = "darwin"
        self.enterContext(
            patch.object(ego.platform, "machine", side_effect=lambda: self.cpu)
        )
        self.enterContext(patch.object(subprocess, "run", side_effect=self.command))

    def command(self, args, **options):
        tool = Path(args[0]).stem
        output = ""
        if tool == "curl":
            self.urls.append(args[-1])
            target = Path(args[args.index("--output") + 1])
            if self.reject in ("partial", "stalled"):
                if not target.exists():
                    target.write_bytes(b"partial")
                    return subprocess.CompletedProcess(args, 18)
                self.assertEqual(target.read_bytes(), b"partial")
                self.assertEqual(args[args.index("--continue-at") + 1], "-")
                if self.reject == "stalled":
                    self.assertLessEqual(len(self.urls), 2)
                    return subprocess.CompletedProcess(args, 18)
            target.write_bytes(b"fixture")
        elif tool == "powershell":
            script = args[-1]
            if "Get-AuthenticodeSignature" in script:
                tool = "signature"
            elif "Start-Process" in script:
                (self.windows / "99.1.2.3").mkdir(parents=True)
                (self.windows / "ego.exe").touch()
                (self.windows / "99.1.2.3/ego-browser.exe").touch()
            elif "FileVersionInfo" in script:
                output = "99.1.2.3"
            else:
                self.fail("Unexpected Windows command")
        elif tool == "hdiutil":
            if args[1] == "attach":
                self.assertIn("-readonly", args)
                self.mount = args[-2]
            else:
                self.assertEqual(args[1:], ("detach", self.mount))
                self.mount = None
        elif tool == "ditto":
            contents = args[-1] / "Contents"
            (contents / "MacOS").mkdir(parents=True)
            (contents / "Info.plist").write_bytes(
                plistlib.dumps(
                    {
                        "CFBundleIdentifier": "com.citrolabs.ego.lite",
                        "CFBundleShortVersionString": "99.1.2.3",
                        "CFBundleExecutable": "ego lite",
                    }
                )
            )
            helper = "Frameworks/ego Framework.framework/Versions/Current/Helpers/ego-browser"
            for name in ("MacOS/ego lite", helper):
                if self.reject == "missing helper" and name == helper:
                    continue
                binary = contents / name
                binary.parent.mkdir(parents=True, exist_ok=True)
                binary.write_bytes(b"fixture")
                binary.chmod(0o755)
        elif tool == "file":
            cpu = "x86_64" if self.reject == "wrong architecture" else self.cpu
            output = "Mach-O 64-bit executable " + cpu
        elif tool == "codesign":
            if any("JGQLC6YQYJ" in str(arg) for arg in args):
                tool = "publisher"
        elif tool != "spctl":
            self.fail(f"Unexpected external tool {tool}")
        return subprocess.CompletedProcess(args, int(tool == self.reject), output, "")

    def test_mac_installs_matching_architecture_and_reuses_apps(self):
        base = self.home
        for self.cpu, target in (("x86_64", "x64"), ("arm64", "arm64")):
            with self.subTest(cpu=self.cpu):
                self.home = base / target
                self.home.mkdir()
                self.urls.clear()
                app = ego.install()
                self.assertEqual(
                    app.gui,
                    self.home / "Applications/ego lite.app/Contents/MacOS/ego lite",
                )
                self.assertEqual(app.version, "99.1.2.3")
                self.assertTrue(app.cli.is_file())
                self.assertEqual(ego.install(), app)
                self.assertEqual(
                    self.urls, [f"https://cdn.ego.app/setup/macos/{target}/egolite.dmg"]
                )
                self.assertIsNone(self.mount)
                self.assertEqual(list(self.temp.iterdir()), [])

    def test_mac_failures_detach_and_leave_no_app_or_staging_files(self):
        for self.reject in (
            "ditto",
            "codesign",
            "publisher",
            "spctl",
            "missing helper",
            "wrong architecture",
        ):
            with self.subTest(command=self.reject):
                with self.assertRaises(RuntimeError):
                    ego.install()
                self.assertIsNone(self.mount)
                self.assertEqual(list(self.apps.iterdir()), [])
                self.assertEqual(list(self.temp.iterdir()), [])

    def test_windows_verifies_before_install_and_preserves_missing_helper(self):
        self.host.platform = "win32"
        self.cpu = "AMD64"
        self.reject = "signature"
        with self.assertRaises(RuntimeError):
            ego.install()
        self.assertFalse(self.windows.exists())
        self.assertEqual(list(self.temp.iterdir()), [])
        self.urls.clear()
        self.reject = None
        app = ego.install()
        self.assertEqual(app.gui, self.windows / "ego.exe")
        self.assertEqual(app.cli, self.windows / "99.1.2.3/ego-browser.exe")
        app.cli.unlink()
        self.assertEqual(ego.discover(), app)
        self.assertEqual(ego.install(), app)
        self.assertFalse(app.cli.exists())
        self.assertEqual(
            self.urls, ["https://cdn.ego.app/setup/windows/x64/egoliteSetup.exe"]
        )

    def test_interrupted_download_resumes_but_stalled_transfer_stops_before_mount(self):
        self.reject = "stalled"
        with self.assertRaises(RuntimeError):
            ego.install()
        self.assertFalse(self.apps.exists())
        self.assertEqual(list(self.temp.iterdir()), [])
        self.urls.clear()
        self.reject = "partial"
        self.assertTrue(ego.install().gui.is_file())
        self.assertEqual(len(self.urls), 2)

    def test_unsupported_platform_fails_before_downloading(self):
        for platform, cpu in (("linux", "x86_64"), ("win32", "ARM64")):
            self.host.platform, self.cpu = platform, cpu
            with self.assertRaises(RuntimeError):
                ego.install()
        self.assertEqual(self.urls, [])
        self.assertEqual(list(self.home.iterdir()), [])

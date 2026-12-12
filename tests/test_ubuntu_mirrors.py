"""Exercise the APT adapter through its public CLI in a disposable root."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ADAPTER = Path(__file__).resolve().parents[1] / "deployment/mirrors/ubuntu.py"
TUNA = "https://mirrors.tuna.tsinghua.edu.cn"


@unittest.skipUnless(os.name == "posix", "Ubuntu APT needs POSIX file modes")
class UbuntuMirrorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.apt = self.root / "etc/apt"
        self.parts = self.apt / "sources.list.d"
        self.parts.mkdir(parents=True)
        self.legacy = self.apt / "sources.list"
        self.sources = self.parts / "ubuntu.sources"
        self.backup = self.apt / ".dotfiles-ubuntu-mirrors.json"

    def adapter(self, *args, success=True):
        result = subprocess.run([sys.executable, str(ADAPTER), "--root", str(self.root), *args],
                                check=False, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result.stdout + result.stderr

    def test_preview_apply_reapply_restore(self):
        line = "deb [arch=amd64 signed-by=/etc/apt/key.gpg] http://us.archive.ubuntu.com/ubuntu/ jammy main # ok\n"
        keep = ("# deb http://archive.ubuntu.com/ubuntu jammy main\n"
                "deb https://security.ubuntu.com/ubuntu jammy-security main\n"
                "deb http://archive.ubuntu.com/ubuntu jammy-security universe\n"
                "deb https://device.example/ubuntu jammy main\n")
        self.legacy.write_text(line + keep)
        self.legacy.chmod(0o640)
        extra = self.parts / "ports.list"
        extra.write_text("deb-src https://ports.ubuntu.com/ubuntu-ports noble-updates main")
        self.assertIn("sources.list", self.adapter())
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.legacy.read_text(), line + keep)
        self.adapter("apply")
        self.assertEqual(self.legacy.read_text(),
                         line.replace("http://us.archive.ubuntu.com/ubuntu/", TUNA + "/ubuntu") + keep)
        self.assertEqual(extra.read_text(), f"deb-src {TUNA}/ubuntu-ports noble-updates main")
        self.assertEqual(self.legacy.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.backup.stat().st_mode & 0o777, 0o600)
        inode = self.legacy.stat().st_ino
        self.adapter("apply")
        self.assertEqual(inode, self.legacy.stat().st_ino)
        self.adapter("restore")
        self.assertEqual(self.legacy.read_text(), line + keep)
        self.assertEqual(extra.read_text(), "deb-src https://ports.ubuntu.com/ubuntu-ports noble-updates main")
        self.assertFalse(self.backup.exists())
        self.adapter("restore")

    def test_only_existing_docker_ce_source_uses_ubuntu_mirror(self):
        docker = self.parts / "docker.list"
        original = "deb [signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable\n"
        docker.write_text(original)
        self.adapter("apply")
        self.assertEqual(docker.read_text(), original.replace("https://download.docker.com", TUNA + "/docker-ce"))
        self.adapter("restore")
        self.assertEqual(docker.read_text(), original)

    def test_deb822_mixed_suites_keep_security_and_signature_policy(self):
        source = ("Types: deb deb-src\nURIs: http://ports.ubuntu.com/ubuntu-ports/\n"
                  "Suites: noble noble-updates\n noble-security\nComponents: main universe\n"
                  "Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n")
        disabled = "Enabled: no\n" + source
        device = source.replace("http://ports.ubuntu.com/ubuntu-ports/", "https://device.example/ubuntu")
        original = source + "\n" + disabled + "\n" + device
        self.sources.write_text(original)
        self.adapter("apply")
        regional = source.replace("http://ports.ubuntu.com/ubuntu-ports/", TUNA + "/ubuntu-ports").replace("\n noble-security", "")
        security = source.replace("noble noble-updates\n ", "")
        self.assertEqual(self.sources.read_text(), f"{regional}\n{security}\n{disabled}\n{device}")
        self.adapter("restore")
        self.assertEqual(self.sources.read_text(), original)

    def test_commented_suite_does_not_mask_active_mixed_suites(self):
        source = ("# Suites: noble noble-security\r\nSuites: noble noble-security\r\n"
                  "Types: deb\r\nURIs: https://archive.ubuntu.com/ubuntu\r\nComponents: main\r\n")
        self.sources.write_bytes(source.encode())
        self.adapter("apply")
        self.assertEqual(self.sources.read_text().count("# Suites: noble noble-security"), 2)
        self.assertIn(f"\nSuites: noble\nTypes: deb\nURIs: {TUNA}/ubuntu", self.sources.read_text())
        self.assertIn("\nSuites: noble-security\nTypes: deb\nURIs: https://archive.ubuntu.com", self.sources.read_text())
        self.adapter("restore")
        self.assertEqual(self.sources.read_bytes(), source.encode())

    def test_drift_stops_restore_before_any_source_is_changed(self):
        self.legacy.write_text("deb http://archive.ubuntu.com/ubuntu noble main\n")
        self.sources.write_text("Types: deb\nURIs: http://archive.ubuntu.com/ubuntu\nSuites: noble\n")
        self.adapter("apply")
        mirrored = self.legacy.read_bytes()
        self.sources.write_text("device edit")
        for action in ("apply", "restore"):
            self.assertIn("drift", self.adapter(action, success=False))
            self.assertEqual(self.legacy.read_bytes(), mirrored)
            self.assertEqual(self.sources.read_text(), "device edit")
            self.assertTrue(self.backup.exists())

    def test_symlinks_and_non_ubuntu_sources_are_never_written(self):
        other = self.root / "device"
        other.write_text("deb https://archive.ubuntu.com.other.example/ubuntu noble main\n")
        self.legacy.write_bytes(other.read_bytes())
        self.adapter("apply")
        self.assertFalse(self.backup.exists())
        for path in (self.sources, self.backup):
            path.symlink_to(other)
            self.assertIn("symlink", self.adapter("apply", success=False))
            path.unlink()
        self.assertEqual(self.legacy.read_bytes(), other.read_bytes())

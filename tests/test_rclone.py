"""Rclone deployment, managed PVC remote, and shell shortcuts."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from pins import common_pin

SOURCE = Path(__file__).resolve().parents[1]


def catalog_rows(name):
    return [line.split("|") for line in (SOURCE / name).read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")]


class RcloneCatalogTests(unittest.TestCase):
    def test_rclone_is_a_default_tool_with_macos_homebrew_adoption(self):
        common = {row[0]: row for row in catalog_rows("deployment/common-tools.tsv")}
        self.assertEqual(common["rclone"],
                         ["rclone", "rclone==1.76.0", "rclone=rclone", "all", "no", "", "yes", "no"])
        installer = {row[0]: row for row in catalog_rows("deployment/installer-tools.tsv")}
        self.assertEqual(installer["rclone"],
                         ["rclone", "homebrew", "formula", "rclone", "1.76.0", "common", "macos"])

        with tempfile.TemporaryDirectory(prefix="dotfiles-rclone-plan-") as temporary:
            home = Path(temporary) / "absent"
            result = subprocess.run(
                ["/bin/bash", str(SOURCE / "bootstrap.sh"), "--home", str(home),
                 "--platform", "macos", "--role", "workstation", "--plan"],
                cwd=SOURCE, env={"HOME": temporary, "PATH": "/usr/bin:/bin"},
                capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(result.stdout)
            self.assertIn("rclone", plan["tools"])
            self.assertIn("rclone", {entry["environment"] for entry in plan["packages"]})
            self.assertIn("rclone", {entry["name"] for entry in plan["installerTools"]})
            self.assertFalse(home.exists())

    def test_the_t9k_profile_never_plans_rclone(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-rclone-t9k-") as temporary:
            home = Path(temporary) / "absent"
            result = subprocess.run(
                ["/bin/bash", str(SOURCE / "bootstrap.sh"), "--home", str(home),
                 "--class", "t9k", "--plan"],
                cwd=SOURCE, env={"HOME": temporary, "PATH": "/usr/bin:/bin"},
                capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(result.stdout)
            self.assertTrue(plan["t9kJobs"])
            self.assertNotIn("rclone", plan["tools"])
            self.assertNotIn("rclone", {entry["environment"] for entry in plan["packages"]})
            self.assertFalse(home.exists())


@unittest.skipUnless(os.name == "posix", "cross-platform source rendering runs on the POSIX controller")
class RcloneRemoteRenderTests(unittest.TestCase):
    def test_the_t9k_profile_renders_no_rclone_surface(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual source application requires chezmoi")
        with tempfile.TemporaryDirectory(prefix="dotfiles-rclone-t9k-render-") as temporary:
            home = Path(temporary) / "device"
            result = subprocess.run(
                ["/bin/bash", str(SOURCE / "bootstrap.sh"), "--source", str(SOURCE),
                 "--home", str(home), "--class", "t9k", "--apply-only"],
                cwd=SOURCE,
                env={"HOME": temporary, "PATH": "/usr/bin:/bin",
                     "DOTFILES_CHEZMOI_BIN": chezmoi,
                     "DOTFILES_SKILLS_DIR": str(SOURCE / "tests/fixtures/skill-library")},
                capture_output=True, text=True, timeout=180)
            self.assertEqual(result.returncode, 0, result.stderr)
            for relative in (".local/bin/pvc-pull", ".local/bin/pvc-push", ".local/bin/pvc-ls",
                             ".local/lib/dotfiles/pvc.sh"):
                with self.subTest(path=relative):
                    self.assertFalse((home / relative).exists(), relative)
            module = (home / ".config/nushell/rclone.nu").read_text()
            self.assertNotIn("export def --wrapped pvc-", module)
            for name in (".env_core", ".config/nushell/env.nu"):
                with self.subTest(file=name):
                    self.assertNotIn("RCLONE_CONFIG_PVC", (home / name).read_text())
            self.assertIn("use rclone.nu", (home / ".config/nushell/config.nu").read_text())
            nu = shutil.which("nu")
            if nu:
                probe = subprocess.run(
                    [nu, "--config", str(home / ".config/nushell/config.nu"),
                     "--env-config", str(home / ".config/nushell/env.nu"), "-c", 'print "ok"'],
                    env={"HOME": str(home), "PATH": "/usr/bin:/bin", "TERM": "xterm-256color"},
                    capture_output=True, text=True, timeout=60)
                self.assertEqual(probe.returncode, 0, probe.stderr)
                self.assertIn("ok", probe.stdout)

    def test_macos_and_windows_render_the_pvc_remote_without_replacing_device_config(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual source application requires chezmoi")
        for platform in ("macos", "windows"):
            with self.subTest(platform=platform), tempfile.TemporaryDirectory(prefix="dotfiles-rclone-render-") as temporary:
                home = Path(temporary) / "device with spaces"
                config = home / ".config/rclone/rclone.conf"
                config.parent.mkdir(parents=True)
                original = b"[device]\ntype = local\nnounc = true\n"
                config.write_bytes(original)
                config.chmod(0o600)
                result = subprocess.run(
                    ["/bin/bash", str(SOURCE / "bootstrap.sh"), "--source", str(SOURCE),
                     "--home", str(home), "--platform", platform, "--arch", "x86_64",
                     "--role", "workstation", "--apply-only"],
                    cwd=SOURCE,
                    env={"HOME": temporary, "PATH": "/usr/bin:/bin",
                         "DOTFILES_CHEZMOI_BIN": chezmoi,
                         "DOTFILES_SKILLS_DIR": str(SOURCE / "tests/fixtures/skill-library")},
                    capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(config.read_bytes(), original)
                self.assertEqual(config.stat().st_mode & 0o777, 0o600)

                posix = (home / ".env_core").read_text(encoding="utf-8")
                nu = (home / ".config/nushell/env.nu").read_text(encoding="utf-8")
                for rendered in (posix, nu):
                    self.assertIn("RCLONE_CONFIG_PVC_TYPE", rendered)
                    self.assertIn("sftp", rendered)
                    self.assertIn("127.0.0.1", rendered)
                    self.assertIn("t9kuser", rendered)
                    self.assertIn("23331", rendered)
                    self.assertIn("RCLONE_CONFIG_PVC_KEY_FILE", rendered)
                    self.assertIn(".ssh/id_ed25519", rendered)
                    self.assertIn("RCLONE_CONFIG_PVC_KNOWN_HOSTS_FILE", rendered)
                    self.assertIn(".ssh/known_hosts", rendered)
                    self.assertNotIn("RCLONE_CONFIG_PVC_PASS", rendered)
                if platform == "macos":
                    native = home / "Library/Application Support/nushell/rclone.nu"
                    self.assertEqual(native.read_bytes(), (home / ".config/nushell/rclone.nu").read_bytes())

    def test_real_rclone_sees_the_managed_remote_without_reading_device_config(self):
        rclone = shutil.which("rclone")
        nu = shutil.which("nu")
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not rclone or not nu or not chezmoi:
            self.skipTest("real rclone, Nu, and Chezmoi are required for the remote recognition check")
        # The connection-string probe needs the release the catalog pins: an older
        # rclone has no `config string` subcommand and cannot answer it at all.
        reported = subprocess.run([rclone, "version"], capture_output=True, text=True).stdout
        found = re.search(r"rclone v(\d+)\.(\d+)\.(\d+)", reported)
        pinned = tuple(int(part) for part in common_pin("rclone").split("."))
        if not found or tuple(int(part) for part in found.groups()) < pinned:
            self.skipTest("the real rclone predates the pinned release that reports a connection string")
        with tempfile.TemporaryDirectory(prefix="dotfiles-rclone-live-") as temporary:
            home = Path(temporary) / "device"
            empty_config = Path(temporary) / "empty.conf"
            empty_config.write_text("", encoding="utf-8")
            result = subprocess.run(
                ["/bin/bash", str(SOURCE / "bootstrap.sh"), "--source", str(SOURCE),
                 "--home", str(home), "--platform", "macos", "--arch", "aarch64",
                 "--role", "workstation", "--apply-only"],
                cwd=SOURCE,
                env={"HOME": temporary, "PATH": "/usr/bin:/bin",
                     "DOTFILES_CHEZMOI_BIN": chezmoi,
                     "DOTFILES_SKILLS_DIR": str(SOURCE / "tests/fixtures/skill-library")},
                capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            env = {"HOME": str(home), "PATH": str(Path(rclone).parent) + ":/usr/bin:/bin",
                   "RCLONE_CONFIG": str(empty_config), "TERM": "xterm-256color",
                   "XDG_CONFIG_HOME": str(home / ".config"),
                   "XDG_DATA_HOME": str(home / ".local/share"),
                   "XDG_STATE_HOME": str(home / ".local/state"),
                   "XDG_CACHE_HOME": str(home / ".cache")}
            commands = (
                (["/bin/sh", "-c", '. "$HOME/.env_core"; rclone listremotes'], "pvc:\n"),
                ([nu, "--config", str(home / ".config/nushell/config.nu"),
                  "--env-config", str(home / ".config/nushell/env.nu"),
                  "-c", "rclone listremotes"], "pvc:\n"),
                (["/bin/sh", "-c", '. "$HOME/.env_core"; rclone config string pvc:'], None),
            )
            for command, expected in commands:
                with self.subTest(command=command):
                    probe = subprocess.run(command, env=env, cwd=home, capture_output=True, text=True, timeout=20)
                    self.assertEqual(probe.returncode, 0, probe.stderr)
                    if expected is not None:
                        self.assertEqual(probe.stdout, expected)
                    else:
                        self.assertIn("host=127.0.0.1", probe.stdout)
                        self.assertIn("user=t9kuser", probe.stdout)
                        self.assertIn("port=23331", probe.stdout)
                        self.assertIn(str(home / ".ssh/id_ed25519"), probe.stdout)
                        self.assertIn(str(home / ".ssh/known_hosts"), probe.stdout)


@unittest.skipUnless(os.name == "posix", "managed POSIX and Nu shell execution")
class RcloneShortcutTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-rclone-shortcuts-")
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name) / "device with spaces"
        self.chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not self.chezmoi:
            self.skipTest("actual source application requires chezmoi")
        result = subprocess.run(
            ["/bin/bash", str(SOURCE / "bootstrap.sh"), "--source", str(SOURCE),
             "--home", str(self.home), "--platform", "macos", "--arch", "aarch64",
             "--role", "workstation", "--apply-only"],
            cwd=SOURCE,
            env={"HOME": self.temporary.name, "PATH": "/usr/bin:/bin",
                 "DOTFILES_CHEZMOI_BIN": self.chezmoi,
                 "DOTFILES_SKILLS_DIR": str(SOURCE / "tests/fixtures/skill-library")},
            capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        fake = self.home / ".local/bin/rclone"
        fake.parent.mkdir(parents=True, exist_ok=True)
        fake.write_text('#!/bin/sh\nprintf \'%s\\n\' "$@"\n', encoding="utf-8")
        fake.chmod(0o755)
        self.env = {
            "HOME": str(self.home), "PATH": "/usr/bin:/bin", "TERM": "xterm-256color",
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_DATA_HOME": str(self.home / ".local/share"),
            "XDG_STATE_HOME": str(self.home / ".local/state"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
        }

    def test_pull_push_and_list_forward_paths_and_flags_in_each_shell(self):
        shells = [("bash", "/bin/bash"), ("zsh", shutil.which("zsh")), ("nu", shutil.which("nu"))]
        cases = (
            ('pvc-pull "/t9k/mnt/path with spaces" "./local dir" --dry-run',
             ["copy", "--dry-run", "pvc:/t9k/mnt/path with spaces", "./local dir"]),
            ('pvc-pull "pvc:/t9k/mnt/WorkSpace/data" --progress',
             ["copy", "--progress", "pvc:/t9k/mnt/WorkSpace/data", "."]),
            ('pvc-push "./local dir" "/t9k/mnt/joey/downloads/" --progress',
             ["copy", "--progress", "./local dir", "pvc:/t9k/mnt/joey/downloads/"]),
            ('pvc-ls "/t9k/mnt" --max-depth 1',
             ["lsd", "--max-depth", "1", "pvc:/t9k/mnt"]),
            ('pvc-ls --max-depth 1',
             ["lsd", "--max-depth", "1", "pvc:/"]),
        )
        for name, executable in shells:
            if not executable:
                continue
            for command, expected in cases:
                with self.subTest(shell=name, command=command):
                    if name == "nu":
                        arguments = [executable, "--config", str(self.home / ".config/nushell/config.nu"),
                                     "--env-config", str(self.home / ".config/nushell/env.nu"), "-c", command]
                    else:
                        arguments = [executable, "-c", '. "$HOME/.env_core"; ' + command]
                    result = subprocess.run(arguments, env=self.env, cwd=self.home,
                                            capture_output=True, text=True, timeout=20)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.splitlines(), expected)


if __name__ == "__main__":
    unittest.main()

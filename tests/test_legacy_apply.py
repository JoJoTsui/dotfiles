"""Checks for the legacy repo-owned file adapter; all writes stay in temp roots."""
import os
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
SCRIPT = SOURCE / "deployment/legacy/apply.sh"


class LegacyApplyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-legacy-apply-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "home"
        self.live = self.root / "live"
        for directory in (self.home, self.live / ".local/bin", self.live / ".local/lib/dotfiles", self.live / ".config/herdr", self.live / ".codex"):
            directory.mkdir(parents=True)
        (self.home / ".local").symlink_to(self.live / ".local")
        (self.home / ".config").symlink_to(self.live / ".config")
        (self.home / ".codex").symlink_to(self.live / ".codex")

    def run_apply(self, *arguments):
        return subprocess.run(
            ["/bin/bash", str(SCRIPT), "--checkout", str(SOURCE),
             "--home", str(self.home), "--live-root", str(self.live), *arguments],
            cwd=SOURCE,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_check_reports_drift_and_dry_run_writes_nothing(self):
        check = self.run_apply("--check")
        self.assertNotEqual(check.returncode, 0)
        self.assertIn("MISSING .local/bin/dotfiles-host-up", check.stdout)
        dry = self.run_apply("--dry-run", "--groups", "agent")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("would create .local/bin/dotfiles-host-up", dry.stdout)
        self.assertFalse((self.live / ".local/bin/dotfiles-host-up").exists())

    def test_apply_is_idempotent_and_backs_up_an_existing_target(self):
        old = self.live / ".local/bin/nu-login"
        old.write_text("old wrapper\n", encoding="utf-8")
        result = self.run_apply("--apply", "--groups", "agent")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WRITE .local/bin/nu-login", result.stdout)
        backups = sorted((self.live / ".local/bin").glob("nu-login.bak.*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "old wrapper\n")
        self.assertIn("exec nu --login", old.read_text(encoding="utf-8"))
        self.assertTrue((self.live / ".local/bin/dotfiles-host-up").is_file())
        second = self.run_apply("--check", "--groups", "agent")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)

    def test_bioxai_commands_install_independently_and_skip_a_repeat(self):
        names = ("dotfiles-dev-check", "dotfiles-handoff")
        args = ("--targets", ",".join(".local/bin/" + name for name in names))
        preview = self.run_apply("--dry-run", *args)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertFalse(any((self.live / ".local/bin").iterdir()))
        first = self.run_apply("--apply", *args)
        self.assertEqual(first.returncode, 0, first.stderr)
        tools = [self.home / ".local/bin" / name for name in names]
        for tool in tools:
            self.assertEqual(tool.read_bytes(), (SOURCE / "dot_local/bin" / ("executable_" + tool.name)).read_bytes())
            self.assertTrue(os.access(tool, os.X_OK))
        before = [tool.stat().st_ctime_ns for tool in tools]
        second = self.run_apply("--apply", *args)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual([tool.stat().st_ctime_ns for tool in tools], before)
        self.assertCountEqual((self.live / ".local/bin").iterdir(),
                              [self.live / ".local/bin" / name for name in names])

    def test_mode_drift_is_reported_and_repaired(self):
        result = self.run_apply("--apply", "--groups", "agent")
        self.assertEqual(result.returncode, 0, result.stderr)
        target = self.live / ".local/bin/nu-login"
        target.chmod(0o644)
        check = self.run_apply("--check", "--groups", "agent")
        self.assertNotEqual(check.returncode, 0)
        self.assertIn("DRIFT .local/bin/nu-login (mode 644 -> 755)", check.stdout)
        repair = self.run_apply("--apply", "--groups", "agent")
        self.assertEqual(repair.returncode, 0, repair.stderr)
        self.assertEqual(target.stat().st_mode & 0o777, 0o755)

    def test_incremental_codex_launcher_upgrade_preserves_runtime_and_device_wrapper(self):
        (self.live / ".bun/bin").mkdir(parents=True)
        (self.home / ".bun").symlink_to(self.live / ".bun")
        managed = self.live / ".bun/bin/codex"
        device = self.live / ".local/bin/codex"
        original = ("#!/bin/sh\n# Managed by dotfiles; Bun installs the frozen project.\n"
                    "PATH='/custom node/bin':\"$PATH\"\nexport PATH\n"
                    "exec '/custom bun/managed/codex/node_modules/.bin/codex' \"$@\"\n")
        managed.write_text(original)
        device.write_text("#!/bin/sh\nexec /device/codex\n")
        targets = "--targets", ".bun/bin/codex,.local/bin/codex"
        for mode, status in (("--check", 1), ("--dry-run", 0), ("--apply", 0), ("--check", 0)):
            result = self.run_apply(*targets, mode)
            self.assertEqual(result.returncode, status, result.stderr)
            self.assertIn("device launcher preserved", result.stdout)
        fragment = (SOURCE / "deployment/agents/codex-herdr-terminal.sh").read_text()
        self.assertEqual(managed.read_text(), original.replace("export PATH\n", "export PATH\n" + fragment))
        self.assertEqual(next(managed.parent.glob("codex.bak.*")).read_text(), original)
        self.assertEqual(device.read_text(), "#!/bin/sh\nexec /device/codex\n")

    def test_only_a_recognized_previous_proxy_is_refreshed(self):
        checkout = self.root / "checkout"
        catalog = checkout / "deployment/agents/with-proxy-legacy.sha256"
        catalog.parent.mkdir(parents=True)
        old = b"previous stock launcher\n"
        catalog.write_text(hashlib.sha256(old).hexdigest() + "\n")
        (checkout / "dot_local").symlink_to(SOURCE / "dot_local")
        target = self.live / ".local/bin/with-proxy"
        args = "--checkout", str(checkout), "--targets", ".local/bin/with-proxy"
        target.write_text("device proxy\n")
        self.assertIn("device launcher preserved", self.run_apply(*args, "--apply").stdout)
        self.assertEqual(target.read_text(), "device proxy\n")
        target.write_bytes(old)
        result = self.run_apply(*args, "--apply")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_bytes(), (SOURCE / "dot_local/bin/executable_with-proxy").read_bytes())
        self.assertEqual(next(target.parent.glob("with-proxy.bak.*")).read_bytes(), old)

    def test_atuin_device_config_is_preserved_without_showing_a_diff(self):
        target = self.live / ".config/atuin/config.toml"
        target.parent.mkdir()
        target.write_text('sync_address = "http://private-fixture.invalid"\n')
        target.chmod(0o600)
        before = target.stat()
        for mode in ("--dry-run", "--apply", "--check"):
            result = self.run_apply(mode, "--targets", ".config/atuin/config.toml")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("device config preserved", result.stdout)
            self.assertNotIn("private-fixture", result.stdout + result.stderr)
        self.assertEqual(target.stat().st_ctime_ns, before.st_ctime_ns)
        self.assertEqual(list(target.parent.iterdir()), [target])

    def test_config_group_does_not_install_agent_files(self):
        result = self.run_apply("--apply", "--groups", "config")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.live / ".config/herdr/config.toml").is_file())
        self.assertFalse((self.live / ".local/bin/nu-login").exists())

    def test_target_selection_preserves_unselected_legacy_shell(self):
        shell = self.live / ".local/bin/nu-login"
        shell.write_text("legacy shell\n")
        selected = ".local/bin/dotfiles-host-up,.local/bin/dotfiles-agent-health,.config/herdr/config.toml"
        applied = self.run_apply("--apply", "--targets", selected)
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertEqual(shell.read_text(), "legacy shell\n")
        checked = self.run_apply("--check", "--targets", selected)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_unknown_target_fails_before_any_write(self):
        result = self.run_apply("--apply", "--targets", ".local/bin/dotfiles-host-up,typo")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown manifest target", result.stderr)
        self.assertFalse((self.live / ".local/bin/dotfiles-host-up").exists())

    def test_unknown_group_fails_before_any_write(self):
        known = self.run_apply("--apply", "--groups", "agent,config")
        self.assertEqual(known.returncode, 0, known.stderr)
        self.assertTrue((self.live / ".local/bin/dotfiles-host-up").is_file())
        self.assertTrue((self.live / ".config/herdr/config.toml").is_file())
        self.live_root = self.root / "live2"
        self.home2 = self.root / "home2"
        for directory in (self.home2, self.live_root / ".local/bin", self.live_root / ".local/lib/dotfiles", self.live_root / ".config/herdr", self.live_root / ".codex"):
            directory.mkdir(parents=True)
        (self.home2 / ".local").symlink_to(self.live_root / ".local")
        (self.home2 / ".config").symlink_to(self.live_root / ".config")
        (self.home2 / ".codex").symlink_to(self.live_root / ".codex")
        mistyped = subprocess.run(
            ["/bin/bash", str(SCRIPT), "--checkout", str(SOURCE),
             "--home", str(self.home2), "--live-root", str(self.live_root),
             "--apply", "--groups", "agent,agnt"],
            cwd=SOURCE, capture_output=True, text=True, timeout=60,
        )
        self.assertNotEqual(mistyped.returncode, 0)
        self.assertIn("unknown manifest group: agnt", mistyped.stderr)
        self.assertFalse((self.live_root / ".local/bin/dotfiles-host-up").exists())
        self.assertFalse((self.live_root / ".config/herdr/config.toml").exists())
        # The manifest comment header is not a group; naming it must fail
        # like any other unknown group instead of selecting nothing.
        comment = subprocess.run(
            ["/bin/bash", str(SCRIPT), "--checkout", str(SOURCE),
             "--home", str(self.home2), "--live-root", str(self.live_root),
             "--apply", "--groups", "# group"],
            cwd=SOURCE, capture_output=True, text=True, timeout=60,
        )
        self.assertNotEqual(comment.returncode, 0)
        self.assertIn("unknown manifest group: # group", comment.stderr)
        self.assertFalse((self.live_root / ".local/bin/dotfiles-host-up").exists())
        self.assertFalse((self.live_root / ".config/herdr/config.toml").exists())
        every = subprocess.run(
            ["/bin/bash", str(SCRIPT), "--checkout", str(SOURCE),
             "--home", str(self.home2), "--live-root", str(self.live_root),
             "--apply", "--groups", "all"],
            cwd=SOURCE, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(every.returncode, 0, every.stderr)
        self.assertTrue((self.live_root / ".local/bin/dotfiles-host-up").is_file())
        self.assertTrue((self.live_root / ".config/herdr/config.toml").is_file())

    def test_group_name_is_compared_literally(self):
        # awk's -v unescapes its argument, so a group spelled "\141gent" used
        # to compare equal to the group "agent" and pass as a valid selection.
        result = self.run_apply("--apply", "--groups", "\\141gent")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown manifest group: \\141gent", result.stderr)
        self.assertFalse((self.live / ".local/bin/dotfiles-host-up").exists())
        self.assertFalse((self.live / ".config/herdr/config.toml").exists())

    def test_empty_group_selection_is_refused(self):
        for selection in ("", "all,", ",agent", "agent,,config"):
            with self.subTest(selection=selection):
                result = self.run_apply("--check", "--groups", selection)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("groups selection", result.stderr)
                self.assertFalse((self.live / ".local/bin/dotfiles-host-up").exists())
        # An absent flag still selects every group.
        every = self.run_apply("--check")
        self.assertNotEqual(every.returncode, 0)
        self.assertIn("MISSING .local/bin/dotfiles-host-up", every.stdout)
        self.assertIn("MISSING .config/herdr/config.toml", every.stdout)

    def test_empty_target_selection_is_refused(self):
        for selection in ("", ".local/bin/dotfiles-host-up,"):
            with self.subTest(selection=selection):
                result = self.run_apply("--check", "--targets", selection)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("targets selection", result.stderr)
                self.assertFalse((self.live / ".local/bin/dotfiles-host-up").exists())

    def test_symlink_target_is_refused(self):
        target = self.live / ".local/bin/codex-herdr"
        target.symlink_to(self.root / "elsewhere")
        result = self.run_apply("--apply", "--groups", "agent")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FOREIGN .local/bin/codex-herdr", result.stderr)
        self.assertTrue(target.is_symlink())

    def test_help_and_syntax(self):
        result = self.run_apply("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Usage: apply.sh", result.stdout)
        syntax = subprocess.run(["/bin/bash", "-n", str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(syntax.returncode, 0, syntax.stderr)


if __name__ == "__main__":
    unittest.main()

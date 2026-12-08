"""Checks for the DeepSomatic installer; every write stays in a temp root."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
SCRIPT = SOURCE / "dot_local/bin/executable_deepsomatic-install"


class DeepsomaticInstallTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-deepsomatic-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.prefix = self.root / "prefix"
        (self.source / "deepvariant/bin").mkdir(parents=True)
        (self.source / "models/deepsomatic/wgs").mkdir(parents=True)
        self.cli = self.source / "deepvariant/bin/run_deepsomatic"
        self.cli.write_text("#!/bin/sh\n", encoding="utf-8")
        self.cli.chmod(0o755)
        self.model = self.source / "models/deepsomatic/wgs/model.dat"
        self.model.write_text("model\n", encoding="utf-8")
        self.prefix.mkdir()

    def run_install(self, *arguments, env=None):
        environment = dict(os.environ)
        environment.pop("DEEPSOMATIC_SOURCE", None)
        environment.pop("DEEPSOMATIC_PREFIX", None)
        if env:
            environment.update(env)
        return subprocess.run(
            ["/bin/bash", str(SCRIPT), "--source", str(self.source), "--prefix", str(self.prefix), *arguments],
            capture_output=True, text=True, timeout=60, env=environment,
        )

    def test_default_installs_and_a_rerun_transfers_nothing(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        installed = self.prefix / "deepvariant/bin/run_deepsomatic"
        self.assertEqual(installed.read_text(encoding="utf-8"), "#!/bin/sh\n")
        self.assertTrue(os.access(installed, os.X_OK))
        self.assertEqual((self.prefix / "models/deepsomatic/wgs/model.dat").read_text(), "model\n")
        second = self.run_install()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("Number of regular files transferred: 0", second.stdout)

    def test_dry_run_writes_nothing(self):
        result = self.run_install("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("(DRY RUN)", result.stdout)
        self.assertFalse((self.prefix / "deepvariant").exists())

    def test_check_reports_drift_then_a_match(self):
        before = self.run_install("--check")
        self.assertNotEqual(before.returncode, 0)
        self.assertIn("does not match", before.stderr)
        self.assertEqual(self.run_install().returncode, 0)
        after = self.run_install("--check")
        self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
        self.assertIn("matches", after.stdout)
        self.model.write_text("updated model\n", encoding="utf-8")
        drift = self.run_install("--check")
        self.assertNotEqual(drift.returncode, 0)
        self.assertIn("model.dat", drift.stdout)

    def test_missing_source_fails_before_any_write(self):
        result = subprocess.run(
            ["/bin/bash", str(SCRIPT), "--source", str(self.root / "missing"), "--prefix", str(self.prefix)],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 66)
        self.assertIn("source directory not found", result.stderr)
        self.assertEqual(list(self.prefix.iterdir()), [])

    @unittest.skipIf(os.geteuid() == 0, "root can write any prefix, so no escalation happens")
    def test_unwritable_prefix_escalates_through_sudo(self):
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        log = self.root / "sudo.log"
        sudo = fake_bin / "sudo"
        sudo.write_text('#!/bin/sh\nprintf "%s\\n" "$*" > "$SUDO_LOG"\nexit 0\n', encoding="utf-8")
        sudo.chmod(0o755)
        self.prefix.chmod(0o555)
        self.addCleanup(self.prefix.chmod, 0o755)
        result = self.run_install(env={
            "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
            "SUDO_LOG": str(log),
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        # stdin is not a terminal here, so sudo must not wait for a password.
        self.assertTrue(log.read_text(encoding="utf-8").startswith("-n rsync "), log.read_text())

    def test_help(self):
        result = subprocess.run(["/bin/bash", str(SCRIPT), "--help"],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: deepsomatic-install", result.stdout)


if __name__ == "__main__":
    unittest.main()

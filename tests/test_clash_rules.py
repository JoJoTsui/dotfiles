"""The desktop Clash Verge fallback rule.

The artifact under test is the profile's Script enhancement, which Clash Verge
evaluates as JavaScript, so the regression itself is a Node test
(clash/tests/script-enhancement.test.mjs). This wrapper runs it from the
Python suite so the repository's standard check covers the desktop routing
policy as well.
"""
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
SCRIPT = SOURCE / "clash" / "script-enhancement.js"
REGRESSION = SOURCE / "clash" / "tests" / "script-enhancement.test.mjs"


def node_binary():
    """The Node runtime the regression needs, if the device has one."""
    return os.environ.get("DOTFILES_TEST_NODE") or shutil.which("node")


class ClashFallbackTest(unittest.TestCase):
    """The owned catch-all is the single final rule of the effective rules."""

    def test_the_script_enhancement_is_owned_by_the_repository(self):
        self.assertTrue(SCRIPT.is_file(), f"missing {SCRIPT.relative_to(SOURCE)}")
        self.assertTrue(
            REGRESSION.is_file(), f"missing {REGRESSION.relative_to(SOURCE)}"
        )

    def test_the_node_regression_passes(self):
        node = node_binary()
        if not node:
            self.skipTest("node runs the Clash Verge script regression")

        result = subprocess.run(
            [node, "--test", str(REGRESSION)],
            capture_output=True,
            text=True,
            cwd=SOURCE,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class ImportedRuleCheckTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-clash-rules-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        clash = self.root / "clash"
        clash.mkdir()
        self.script = clash / "generate-imported-rules.py"
        shutil.copyfile(SOURCE / "clash" / self.script.name, self.script)
        self.output = clash / "imported"
        self.config = self.root / "config"
        self.config.mkdir()
        self.profile = self.config / "sample.yaml"
        self.profile.write_text(
            "proxies:\n"
            "  - name: example\n"
            "    url: https://example.test/fixture-url\n"
            "rules:\n"
            "  - DOMAIN-SUFFIX,Sample.Example.,🤖AI网站\n",
            encoding="utf-8",
        )
        (self.config / "profiles.yaml").write_text(
            "- uid: backup-id\n"
            "  name: Backup\n"
            "  file: sample.yaml.bak\n"
            "- uid: fixture-id\n"
            "  name: Example\n"
            "  file: sample.yaml\n"
            "  url: https://example.test/fixture-config-url\n",
            encoding="utf-8",
        )

    def generate(self, *arguments):
        return subprocess.run(
            [sys.executable, str(self.script), "--profile", str(self.profile),
             "--config-dir", str(self.config), *arguments],
            cwd=self.root, env={"HOME": str(self.root), "PATH": os.defpath},
            capture_output=True, text=True, timeout=10,
        )

    def test_check_reports_missing_buckets_without_creating_output(self):
        result = self.generate("--check")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("stale buckets: ai, ads, media, proxy", result.stderr)
        self.assertFalse(self.output.exists())

    def test_check_ignores_only_the_generation_date(self):
        initial = self.generate()
        self.assertEqual(initial.returncode, 0, initial.stderr)
        self.assertEqual({path.name for path in self.output.iterdir()},
                         {"ai.yaml", "ads.yaml", "media.yaml", "proxy.yaml"})
        target = self.output / "ai.yaml"
        content = target.read_text(encoding="utf-8")
        self.assertIn('# Source: subscription "Example" (fixture-id), generated ', content)
        self.assertIn("  - '+.sample.example'\n", content)
        self.assertNotIn("fixture-url", content)
        self.assertNotIn("fixture-config-url", content)
        old_date = re.sub(r"generated [0-9]{4}-[0-9]{2}-[0-9]{2}\.", "generated 2000-01-01.", content)
        target.write_text(old_date, encoding="utf-8")

        unchanged = self.generate("--check")
        self.assertEqual(unchanged.returncode, 0, unchanged.stderr)
        self.assertEqual(target.read_text(encoding="utf-8"), old_date)

        for changed in (old_date.replace("2000-01-01", "<date>"),
                        old_date.replace("2000-01-01", "2000-02-30"),
                        old_date.replace("fixture-id", "other-id"),
                        old_date.replace("'+.sample.example'", "'+.different.example'"),
                        old_date.replace("payload:\n", "payload:\n\n")):
            with self.subTest(changed=changed):
                target.write_text(changed, encoding="utf-8")
                stale = self.generate("--check")
                self.assertEqual(stale.returncode, 1, stale.stdout)
                self.assertIn("stale buckets: ai", stale.stderr)
                self.assertEqual(target.read_text(encoding="utf-8"), changed)

        target.write_text(old_date, encoding="utf-8")
        self.profile.write_text(self.profile.read_text(encoding="utf-8").replace(
            "Sample.Example.", "New.Example."
        ), encoding="utf-8")
        stale_profile = self.generate("--check")
        self.assertEqual(stale_profile.returncode, 1, stale_profile.stdout)
        self.assertIn("stale buckets: ai", stale_profile.stderr)
        self.assertEqual(target.read_text(encoding="utf-8"), old_date)


if __name__ == "__main__":
    unittest.main()

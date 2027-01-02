"""Public contract for the opt-in offline skill review command."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCAN = Path(__file__).resolve().parents[1] / "deployment/scan_skill.py"


@unittest.skipUnless(os.name == "posix", "the Docker test double is a Unix executable")
class OfflineReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.skill = self.root / "staged skill"
        self.skill.mkdir()
        (self.skill / "SKILL.md").write_text("# Example\n")
        self.db = self.root / "snapshot"
        (self.db / "PyPI").mkdir(parents=True)
        self.archive = self.db / "PyPI/all.zip"
        with zipfile.ZipFile(self.archive, "w") as data:
            data.writestr("example.json", '{"id":"example","affected":[]}')
        self.docker = self.root / "docker"
        self.docker.write_text(
            f"#!{sys.executable}\n"
            "import json, pathlib, sys\n"
            "if sys.argv[1:3] == ['context', 'inspect']:\n"
            "    print('unix:///var/run/docker.sock')\n"
            "else:\n"
            "    pathlib.Path('arguments').write_text(json.dumps(sys.argv[1:]))\n"
            "    print('{\\\"complete\\\": false}')\n"
            "    sys.exit(1)\n"
        )
        self.docker.chmod(0o755)

    def invoke(self, *args, **settings):
        return subprocess.run([sys.executable, SCAN, *args], check=False, cwd=self.root,
                              env={"PATH": str(self.root), "HOME": str(self.root), **settings},
                              capture_output=True, text=True, timeout=15)

    def test_explicit_scan_preserves_report_and_status_and_blocks_network(self):
        result = self.invoke(self.skill, "--osv", self.db)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"complete": False})
        args = json.loads((self.root / "arguments").read_text())
        for option in ("--network=none", "--pull=never", "--read-only", "--no-llm",
                       "--fail-on-findings", "--fail-on-incomplete", "SKILLSPECTOR_OSV_DB_PATH=/osv"):
            self.assertIn(option, args)
        self.assertIn(f"type=bind,src={self.skill},dst=/skill,readonly", args)
        self.assertIn(f"type=bind,src={self.archive},dst=/osv/PyPI/all.zip,readonly", args)

    def test_missing_opt_in_or_remote_daemon_cannot_start_scanner(self):
        for result in (self.invoke(), self.invoke(self.skill),
                       self.invoke(self.skill, "--osv", self.db, DOCKER_HOST="ssh://example.invalid")):
            self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse((self.root / "arguments").exists())

    def test_missing_or_invalid_snapshot_cannot_start_scanner(self):
        self.archive.write_bytes(b"invalid")
        self.assertEqual(self.invoke(self.skill, "--osv", self.db).returncode, 2)
        self.archive.unlink()
        self.assertEqual(self.invoke(self.skill, "--osv", self.db).returncode, 2)
        self.assertFalse((self.root / "arguments").exists())

    def test_unavailable_runtime_does_not_fall_back_to_a_host_scan(self):
        self.docker.unlink()
        self.assertEqual(self.invoke(self.skill, "--osv", self.db).returncode, 2)
        self.assertFalse((self.root / "arguments").exists())


@unittest.skipUnless(os.environ.get("DOTFILES_TEST_SKILLSPECTOR") == "1", "explicit offline image test")
class LocalImageTests(unittest.TestCase):
    def test_local_advisory_and_incomplete_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            skill = root / "example"
            skill.mkdir()
            (skill / "SKILL.md").write_text(
                "---\nname: example\ndescription: Count words in a sentence.\n---\nCount the words.\n")
            snapshot = root / "osv/PyPI/all.zip"
            snapshot.parent.mkdir(parents=True)
            advisory = {"id": "OSV-TEST-123", "modified": "2026-01-01T00:00:00Z",
                        "summary": "Synthetic local advisory",
                        "affected": [{"package": {"ecosystem": "PyPI", "name": "demo-sample-package"},
                                      "versions": ["1.0.0"]}]}
            with zipfile.ZipFile(snapshot, "w") as archive:
                archive.writestr("example.json", json.dumps(advisory))
            command = [sys.executable, SCAN, skill, "--osv", root / "osv"]

            def scan(status):
                result = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
                self.assertEqual(result.returncode, status, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report["metadata"]["osv_lookup"]["source"], "local")
                return report

            self.assertTrue(scan(0)["analysis_completeness"]["is_complete"])
            (skill / "requirements.txt").write_text("demo-sample-package==1.0.0\n")
            report = scan(1)
            self.assertTrue(report["analysis_completeness"]["is_complete"])
            self.assertIn("OSV-TEST-123", json.dumps(report["issues"]))
            with zipfile.ZipFile(snapshot, "w") as archive:
                archive.writestr("example.json", "malformed")
            self.assertFalse(scan(1)["analysis_completeness"]["is_complete"])

"""The managed hooks file renders through the public bootstrap and stays put."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
BOOTSTRAP = SOURCE / "bootstrap.sh"
CHEZMOI = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
HOOKS = Path(".minimax/hooks.json")
RECORDER = Path(".local/bin/mcode-permission-record")
REPORTER = Path(".local/bin/mcode-herdr-report")
RECORDER_EVENTS = {"PermissionRequest", "PostToolUse", "Stop", "SessionEnd"}
REPORTER_EVENTS = {
    "SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop",
    "PermissionRequest", "SessionEnd", "SubagentStart", "SubagentStop"}


@unittest.skipUnless(CHEZMOI and os.name == "posix", "requires Chezmoi on a POSIX host")
class McodePermissionDeploymentTests(unittest.TestCase):
    """A simulated home renders both managed hooks and a repeat keeps them."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-mcode-deployment-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.env = {
            "HOME": str(self.home),
            "PATH": "/usr/bin:/bin",
            "TERM": "xterm-256color",
            "USER": "synthetic",
            "LOGNAME": "synthetic",
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_DATA_HOME": str(self.home / ".local/share"),
            "XDG_STATE_HOME": str(self.home / ".local/state"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "DOTFILES_CHEZMOI_BIN": CHEZMOI,
            "DOTFILES_SKILLS_DIR": str(SOURCE / "tests/fixtures/skill-library"),
        }

    def deploy(self):
        result = subprocess.run(
            ["/bin/bash", str(BOOTSTRAP), "--home", str(self.home),
             "--class", "linux", "--arch", "x86_64", "--apply-only"],
            env=self.env, capture_output=True, text=True, timeout=180, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def commands(self, event, document):
        return [handler["command"] for group in document["hooks"][event]
                for handler in group["hooks"]]

    def test_a_simulated_apply_renders_the_recorder_and_a_second_apply_keeps_it(self):
        self.deploy()
        hooks = self.home / HOOKS
        recorder = self.home / RECORDER
        reporter = self.home / REPORTER
        self.assertTrue(hooks.is_file())
        self.assertTrue(recorder.is_file())
        self.assertTrue(os.access(recorder, os.X_OK))
        document = json.loads(hooks.read_text(encoding="utf-8"))
        self.assertEqual(set(document["hooks"]), REPORTER_EVENTS)
        for event in REPORTER_EVENTS:
            self.assertIn(str(reporter), self.commands(event, document), event)
            if event in RECORDER_EVENTS:
                self.assertIn(str(recorder), self.commands(event, document), event)
            else:
                self.assertNotIn(str(recorder), self.commands(event, document), event)
        for event in RECORDER_EVENTS:
            for group in document["hooks"][event]:
                for handler in group["hooks"]:
                    if handler["command"] == str(recorder):
                        self.assertEqual(handler["timeout"], 5, event)

        before = hooks.read_bytes()
        before_mtime = hooks.stat().st_mtime_ns
        self.deploy()
        self.assertEqual(hooks.read_bytes(), before)
        self.assertEqual(hooks.stat().st_mtime_ns, before_mtime)


if __name__ == "__main__":
    unittest.main()

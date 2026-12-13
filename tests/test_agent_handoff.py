"""Cross-client coordination in a disposable account, without an agent or network."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HANDOFF = (
    Path(__file__).resolve().parents[1] / "dot_local/bin/executable_dotfiles-handoff"
)


@unittest.skipUnless(
    os.name == "posix", "the local mailbox requires Unix file permissions"
)
class HandoffTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "account"
        self.home.mkdir()
        self.state = self.home / ".local/state"
        self.env = {"HOME": str(self.home), "PATH": os.environ["PATH"]}
        self.scope = ("--project", "trial")

    def call(self, *args, body="", cwd=None, fail=False):
        proc = subprocess.run(
            [sys.executable, HANDOFF, *self.scope, *args],
            env=self.env,
            cwd=cwd or self.root,
            input=body,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if fail:
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(proc.stdout, "")
            return proc.stderr
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def test_two_way_exchange_is_private_and_preserves_every_update(self):
        self.assertEqual(json.loads(self.call("list")), [])
        self.assertFalse(self.state.exists())
        task = self.call("send", "codex-a", "dsh-tui", body="Check plots\nRead only.")
        self.assertRegex(task, r"^[0-9a-f]{16}$")
        (original,) = [p for p in self.state.rglob("*") if p.is_file()]
        for status in ("working", "blocked", "done"):
            self.call("reply", task, "dsh-tui", status, body=f"result {status}")
        files = [p for p in self.state.rglob("*") if p.is_file()]
        self.assertEqual(len(files), 4)
        self.assertIn(original, files)
        for p in files:
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(p.parent.stat().st_mode), 0o700)
        for role in ("codex-a", "dsh-tui"):
            rows = json.loads(self.call("list", role))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["id"], task)
            self.assertEqual(rows[0]["status"], "done")
            self.assertNotIn("body", rows[0])
        self.assertEqual(json.loads(self.call("list", "codex-b")), [])
        report = json.loads(self.call("read", task))
        self.assertEqual(report["body"], "Check plots\nRead only.")
        self.assertEqual(
            [r["body"] for r in report["replies"]],
            ["result working", "result blocked", "result done"],
        )
        self.scope = ("--project", "other")
        self.assertEqual(json.loads(self.call("list")), [])
        self.call("read", task, fail=True)

    def test_all_six_client_names_and_inert_text(self):
        following = "codex"
        for role in ("kimi", "mcode", "pi", "opencode", "dsh-tui", "codex"):
            payload = "$(touch unexpected)\n\u001b[31m中文"
            task = self.call("send", following, role, body=payload)
            text = self.call("read", task)
            self.assertNotIn("\x1b", text)
            self.assertEqual(json.loads(text)["body"], payload)
            self.assertFalse((self.root / "unexpected").exists())
            following = role

    def test_simultaneous_writers_keep_independent_requests_and_replies(self):
        def report(label):
            task = self.call("send", label, "kimi", body=label)
            self.call("reply", task, "kimi", "done", body=f"checked {label}")
            return task

        labels = ("codex-a", "codex-b", "mcode", "dsh-tui")
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = list(pool.map(report, labels))
        self.assertCountEqual(
            [item["id"] for item in json.loads(self.call("list", "kimi"))], tasks
        )
        for task, label in zip(tasks, labels):
            row = json.loads(self.call("read", task))
            self.assertEqual(row["body"], label)
            self.assertEqual(row["replies"][0]["body"], f"checked {label}")

    def test_bad_labels_unknown_id_wrong_recipient_or_empty_messages_fail(self):
        self.call("send", "../x", "kimi", body="test", fail=True)
        self.call("send", "pi", "kimi", body="   \n", fail=True)
        self.call("send", "pi", "kimi", body="a" * 65537, fail=True)
        self.call("read", "../outside", fail=True)
        self.call("reply", "a" * 16, "pi", "done", body="no thread", fail=True)
        task = self.call("send", "pi", "kimi", body="check")
        self.call("reply", task, "pi", "done", body="impersonation", fail=True)
        self.assertEqual(json.loads(self.call("read", task))["status"], "open")

    def test_unsafe_paths_and_permissions_fail_without_echoing_contents(self):
        task = self.call("send", "mcode", "codex", body="request")
        (message,) = [p for p in self.state.rglob("*") if p.is_file()]
        message.chmod(0o644)
        self.call("read", task, fail=True)
        outside = self.root / "outside"
        outside.write_text("private sentinel")
        message.unlink()
        message.symlink_to(outside)
        self.assertNotIn("private sentinel", self.call("read", task, fail=True))
        message.parent.chmod(0o755)
        self.call("send", "pi", "codex", body="more", fail=True)
        original = message.parent
        original.rename(self.root / "moved")
        original.symlink_to(self.root)
        self.call("send", "pi", "codex", body="more", fail=True)

    def test_linked_worktrees_share_a_mailbox_and_distinct_repositories_do_not(self):
        self.scope = ()
        self.call("list", fail=True)
        a, b, c = [self.root / name for name in ("source tree", "worktree", "other")]
        for path in (a, c):
            subprocess.run(["git", "init", "-q", path], env=self.env, check=True)
        subprocess.run(
            [
                "git",
                "-C",
                a,
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "-qm",
                "base",
                "--allow-empty",
            ],
            env=self.env,
            check=True,
        )
        subprocess.run(
            ["git", "-C", a, "worktree", "add", "-q", "--detach", b, "HEAD"],
            env=self.env,
            check=True,
        )
        task = self.call("send", "pi", "opencode", cwd=a, body="Test in your worktree")
        self.call("reply", task, "opencode", "done", cwd=b, body="Passed")
        self.assertEqual(json.loads(self.call("read", task, cwd=a))["status"], "done")
        self.assertEqual(json.loads(self.call("list", cwd=c)), [])
        self.env["XDG_STATE_HOME"] = str(a / "state")
        self.call("send", "pi", "kimi", cwd=a, body="never save here", fail=True)
        self.assertFalse((a / "state").exists())

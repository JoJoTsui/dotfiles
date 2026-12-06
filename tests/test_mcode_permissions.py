"""The managed MiniMax Code permission recorder and its device history."""
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
RECORDER = SOURCE / "dot_local/bin/executable_mcode-permission-record"
SESSION = "0199abcd-1111-2222-3333-444455556666"
TURN = "turn-0199abcd"
CWD = "/synthetic/project"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def request(**overrides):
    payload = {
        "hook_event_name": "PermissionRequest",
        "session_id": SESSION,
        "turn_id": TURN,
        "cwd": CWD,
        "model": "synthetic-model",
        "permission_mode": "auto",
        "tool_name": "Bash",
        "tool_use_id": "toolu_01",
        "tool_input": {"command": "git status"},
    }
    payload.update(overrides)
    return payload


class RecorderHarness(unittest.TestCase):
    """Drive the recorder as a subprocess in an isolated device root."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-mcode-permissions-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.state_home = self.root / "state"
        self.data = self.root / "data"
        self.env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(self.home),
            "XDG_STATE_HOME": str(self.state_home),
            "MINIMAX_DATA_DIR": str(self.data),
        }
        self.records = self.state_home / "dotfiles/mcode-permissions"
        self.history = self.records / "history.jsonl"
        self.pending = self.records / "pending"

    def run_hook(self, payload, raw=None, env=None):
        body = raw if raw is not None else json.dumps(payload)
        return subprocess.run([sys.executable, str(RECORDER)], input=body, text=True,
                              capture_output=True, env=env or self.env, timeout=15)

    def assert_hook_clean(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")

    def invoke(self, payload):
        result = self.run_hook(payload)
        self.assert_hook_clean(result)
        return result

    def history_records(self):
        if not self.history.exists():
            return []
        return [json.loads(line) for line in self.history.read_text(encoding="utf-8").splitlines()
                if line.strip()]

    def pending_prompts(self):
        prompts = {}
        if not self.pending.is_dir():
            return prompts
        for path in sorted(self.pending.glob("*.json")):
            document = json.loads(path.read_text(encoding="utf-8"))
            prompts.update(document["prompts"])
        return prompts

    def pending_files(self):
        return sorted(self.pending.glob("*.json")) if self.pending.is_dir() else []


class PermissionRequestTests(RecorderHarness):
    def test_a_permission_request_appends_one_request_record_and_pends_it(self):
        payload = request()
        self.invoke(payload)
        records = self.history_records()
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["kind"], "request")
        self.assertIsInstance(record["at"], str)
        self.assertTrue(record["at"])
        self.assertEqual(record["session_id"], SESSION)
        self.assertEqual(record["turn_id"], TURN)
        self.assertEqual(record["cwd"], CWD)
        self.assertEqual(record["model"], "synthetic-model")
        self.assertEqual(record["permission_mode"], "auto")
        self.assertEqual(record["tool_name"], "Bash")
        self.assertEqual(record["tool_use_id"], "toolu_01")
        self.assertEqual(record["subject"], "git status")
        self.assertEqual(record["subject_kind"], "command")
        self.assertEqual(record["input_sha256"], digest(payload["tool_input"]))
        self.assertNotIn("agent_id", record)
        self.assertNotIn("agent_type", record)
        self.assertNotIn("reason", record)
        self.assertNotIn("rule_contents", record)
        prompts = self.pending_prompts()
        self.assertEqual(set(prompts), {"toolu_01"})
        self.assertEqual(prompts["toolu_01"]["tool_use_id"], "toolu_01")
        self.assertEqual(len(self.pending_files()), 1)

    def test_the_subject_is_what_the_client_rule_matcher_compares(self):
        cases = (
            ({"command": "git status", "path": "/ignored"}, "git status", "command"),
            ({"path": "/synthetic/file.txt"}, "/synthetic/file.txt", "path"),
            ({"filePath": "/synthetic/file.txt"}, "/synthetic/file.txt", "file_path"),
            ({"file_path": "/synthetic/file.txt"}, "/synthetic/file.txt", "file_path"),
            ({"pattern": "*.py"}, "*.py", "pattern"),
            ({"url": "https://user:secret@example.test:8443/a?q=1"},
             "example.test", "url_host"),
            ({"cmd": "ls -la"}, "ls -la", "cmd"),
            ({"alpha": 1, "beta": [2, 3]}, canonical({"alpha": 1, "beta": [2, 3]}), "json"),
        )
        for index, (tool_input, subject, kind) in enumerate(cases):
            with self.subTest(kind=kind):
                self.invoke(request(tool_use_id=f"toolu_{index:02d}", tool_input=tool_input))
                record = self.history_records()[-1]
                self.assertEqual(record["subject"], subject)
                self.assertEqual(record["subject_kind"], kind)
                self.assertEqual(record["input_sha256"], digest(tool_input))

    def test_credential_patterns_are_redacted_in_the_stored_subject(self):
        cases = (
            ("curl -H 'Authorization: Bearer abcdef1234567890' https://user:secret@example.test/x",
             ("abcdef1234567890", "user:secret")),
            ("curl --api-key sk-synthetic-000000000000 https://example.test",
             ("sk-synthetic-000000000000",)),
            ("PASSWORD=hunter2 deplot", ("hunter2",)),
            ("run --password hunter2", ("hunter2",)),
            ("run --token=ghp_abcdefghijklmnopqrstuvwxyz0123456789", ("ghp_abcdefghijklmnopqrstuvwxyz0123456789",)),
            ("cat '-----BEGIN OPENSSH PRIVATE KEY----- synthbody -----END OPENSSH PRIVATE KEY-----'",
             ("synthbody", "BEGIN OPENSSH")),
            ("echo Qx7mK2pR9vT4wY8zL1nB6cD3fG5hJ0sA", ("Qx7mK2pR9vT4wY8zL1nB6cD3fG5hJ0sA",)),
        )
        for index, (command, secrets) in enumerate(cases):
            with self.subTest(command=command):
                tool_input = {"command": command}
                self.invoke(request(tool_use_id=f"toolu_{index:02d}", tool_input=tool_input))
                record = self.history_records()[-1]
                self.assertIn("<redacted>", record["subject"])
                for secret in secrets:
                    self.assertNotIn(secret, record["subject"])
                self.assertEqual(record["input_sha256"], digest(tool_input))

    def test_a_subject_that_still_looks_like_a_credential_is_not_recorded(self):
        # A truncated PEM block cannot be redacted as a unit, so the request is
        # refused instead of stored with a private-key header.
        payload = request(tool_input={"command": "cat <<'EOF' -----BEGIN OPENSSH PRIVATE KEY----- synth"})
        self.invoke(payload)
        self.assertEqual(self.history_records(), [])
        self.assertEqual(self.pending_prompts(), {})

    def test_subagent_prompts_record_agent_identity_and_the_client_reason(self):
        rules = ["Bash(git status)", "Read(/synthetic/**)"]
        self.invoke(request(agent_id="agent-7", agent_type="explore",
                            reason="no rule matched", rule_contents=rules))
        record = self.history_records()[0]
        self.assertEqual(record["agent_id"], "agent-7")
        self.assertEqual(record["agent_type"], "explore")
        self.assertEqual(record["reason"], "no rule matched")
        self.assertEqual(record["rule_contents"], rules)

    def test_the_hook_writes_nothing_and_exits_zero_on_every_path(self):
        result = self.run_hook(request())
        self.assert_hook_clean(result)
        self.assertTrue(self.history_records())
        before = self.history_records()

        result = self.run_hook(None, raw="{not json")
        self.assert_hook_clean(result)
        result = self.run_hook(None, raw="")
        self.assert_hook_clean(result)
        result = self.run_hook(None, raw="[]")
        self.assert_hook_clean(result)
        result = self.run_hook(None, raw='{"hook_event_name": "PermissionRequest", "session_id": 7}')
        self.assert_hook_clean(result)
        self.assertEqual(self.history_records(), before)

        # A file where the state root's parent must be a directory makes every
        # write fail; the hook still succeeds.
        blocked = self.root / "blocked"
        blocked.write_text("not a directory", encoding="utf-8")
        environment = dict(self.env, XDG_STATE_HOME=str(blocked / "state"))
        result = self.run_hook(request(session_id="blocked"), env=environment)
        self.assert_hook_clean(result)

        # A pending path that is a regular file fails the lock; the hook still
        # succeeds and writes nothing to stdout.
        broken = self.root / "broken-state/dotfiles/mcode-permissions"
        (broken / "pending").mkdir(parents=True)
        (broken / "pending").rmdir()
        (broken / "pending").write_text("not a directory", encoding="utf-8")
        environment = dict(self.env, XDG_STATE_HOME=str(self.root / "broken-state"))
        result = self.run_hook(request(session_id="broken", tool_use_id="toolu_broken"),
                               env=environment)
        self.assert_hook_clean(result)

    def test_nothing_is_written_outside_the_state_directory(self):
        before = {path for path in self.root.rglob("*")}
        self.invoke(request())
        after = {path for path in self.root.rglob("*")}
        for path in after - before:
            self.assertTrue(path.is_relative_to(self.state_home), path)
        self.assertFalse(self.data.exists())
        self.assertEqual(list(self.home.iterdir()), [])

    def test_the_history_is_append_only_and_pending_is_replaced_atomically(self):
        self.invoke(request(tool_use_id="toolu_01", tool_input={"command": "git status"}))
        first = self.history.read_bytes()
        self.invoke(request(tool_use_id="toolu_02", tool_input={"command": "git diff"}))
        second = self.history.read_bytes()
        self.assertTrue(second.startswith(first))
        self.assertEqual(len(self.history_records()), 2)
        self.assertEqual(stat.S_IMODE(self.history.stat().st_mode), 0o600)
        for path in self.pending_files():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.pending.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.records.stat().st_mode), 0o700)
        self.assertEqual(list(self.pending.glob("*.tmp")), [])
        self.assertEqual(set(self.pending_prompts()), {"toolu_01", "toolu_02"})

    def test_parallel_prompts_do_not_lose_a_pending_entry(self):
        processes = []
        for index in range(8):
            body = json.dumps(request(tool_use_id=f"toolu_{index:02d}",
                                      tool_input={"command": f"echo {index}"}))
            processes.append(subprocess.Popen([sys.executable, str(RECORDER)], stdin=subprocess.PIPE,
                                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                              text=True, env=self.env))
            processes[-1].stdin.write(body)
            processes[-1].stdin.close()
        for process in processes:
            process.wait(timeout=15)
            self.assertEqual(process.returncode, 0)
            self.assertEqual(process.stdout.read(), "")
            process.stdout.close()
            process.stderr.close()
        self.assertEqual(len(self.history_records()), 8)
        self.assertEqual(set(self.pending_prompts()), {f"toolu_{index:02d}" for index in range(8)})


if __name__ == "__main__":
    unittest.main()

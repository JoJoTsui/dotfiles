"""The managed MiniMax Code permission recorder and its device history."""
import base64
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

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
        "tool_input": {"command": "git status"},
    }
    payload.update(overrides)
    return payload


def tool_call(tool_use_id, status, result=None, name="Bash", arguments=None):
    call = {"tool_call_id": tool_use_id, "tool_call_status": status, "tool_name": name}
    if result is not None:
        call["tool_call_result_data"] = result
    if arguments is not None:
        call["tool_call_args"] = json.dumps(arguments)
    return call


def message_row(session_id, created_at_ms, *calls, turn_id=TURN):
    return (session_id, turn_id, created_at_ms,
            json.dumps({"tool_calls": list(calls)}))


def content_text(text):
    return json.dumps({"content": [{"type": "text", "text": text}]})


def load_recorder():
    loader = importlib.machinery.SourceFileLoader("mcode_permission_record", str(RECORDER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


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

    def request_records(self):
        return [record for record in self.history_records() if record["kind"] == "request"]

    def outcome_records(self):
        return [record for record in self.history_records() if record["kind"] == "outcome"]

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

    def outcomes(self):
        return {record["tool_use_id"]: record for record in self.history_records()
                if record["kind"] == "outcome"}

    @property
    def database(self):
        return self.data / "v2/sqlite/runtime-state.sqlite"

    def create_database(self, rows=(), table="local_runtime_message_rows",
                        schema="session_id TEXT, turn_id TEXT, created_at_ms INTEGER,"
                               " data_json TEXT"):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database)
        try:
            connection.execute(f"CREATE TABLE {table} ({schema})")
            if rows:
                placeholders = ",".join("?" for _ in rows[0])
                connection.executemany(f"INSERT INTO {table} VALUES ({placeholders})", rows)
            connection.commit()
        finally:
            connection.close()


class PermissionRequestTests(RecorderHarness):
    def test_a_permission_request_appends_one_request_record_and_pends_it(self):
        before_ms = int(time.time() * 1000)
        payload = request(tool_use_id="toolu_01")
        self.invoke(payload)
        after_ms = int(time.time() * 1000)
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
        self.assertIsInstance(prompts["toolu_01"]["prompt_ms"], int)
        self.assertGreaterEqual(prompts["toolu_01"]["prompt_ms"], before_ms)
        self.assertLessEqual(prompts["toolu_01"]["prompt_ms"], after_ms)
        self.assertEqual(len(self.pending_files()), 1)

    def test_an_ordinary_permission_request_without_a_tool_call_id_is_recorded(self):
        before_ms = int(time.time() * 1000)
        payload = request()
        self.assertNotIn("tool_use_id", payload)
        self.invoke(payload)
        after_ms = int(time.time() * 1000)
        records = self.history_records()
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["kind"], "request")
        self.assertNotIn("tool_use_id", record)
        self.assertEqual(record["turn_id"], TURN)
        self.assertEqual(record["tool_name"], "Bash")
        self.assertEqual(record["subject"], "git status")
        self.assertEqual(record["input_sha256"], digest(payload["tool_input"]))
        prompts = self.pending_prompts()
        self.assertEqual(len(prompts), 1)
        entry = next(iter(prompts.values()))
        self.assertNotIn("tool_use_id", entry)
        self.assertEqual(entry["turn_id"], TURN)
        self.assertEqual(entry["tool_name"], "Bash")
        self.assertEqual(entry["input_sha256"], digest(payload["tool_input"]))
        self.assertIsInstance(entry["prompt_ms"], int)
        self.assertGreaterEqual(entry["prompt_ms"], before_ms)
        self.assertLessEqual(entry["prompt_ms"], after_ms)
        self.assertEqual(len(self.pending_files()), 1)

    def test_ordinary_prompts_with_the_same_key_stay_distinct(self):
        self.invoke(request(tool_input={"command": "echo same"}))
        first = sorted(entry["prompt_ms"] for entry in self.pending_prompts().values())
        time.sleep(0.01)
        self.invoke(request(tool_input={"command": "echo same"}))
        second = sorted(entry["prompt_ms"] for entry in self.pending_prompts().values())
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 2)
        self.assertLess(first[0], second[1])
        self.assertEqual(len(self.request_records()), 2)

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

    def test_realistic_subjects_are_stored_unchanged(self):
        subjects = (
            "cd /synthetic/work/space/EvoSomatic_Pileup",
            "python /synthetic/work/space/EvoSomatic_Pileup/analysis/run_phase1_v2.py"
            " --config /synthetic/work/space/EvoSomatic_Pileup/config.yaml",
            "sed -n '1,120p' /synthetic/projects/cohort/config.yaml",
            "python - <<'PY'\n"
            "payload = {\n"
            "    \"keys\": [\"alpha\", \"beta\"],\n"
            "    \"sort_keys\": True,\n"
            "    \"key\": 42,\n"
            "    \"keyword\": \"synthetic\",\n"
            "}\n"
            "print(json.dumps(payload, sort_keys=True))\n"
            "PY",
            "tool --data '[{\"id\": 1, \"keys\": [\"alpha\", \"beta\"], \"sort_keys\": true}]'",
            "rg -n 'sort_keys|keys:' /synthetic/projects/cohort/src",
            "for p in $(pgrep -f \"build_phase1_v2.py\"); do kill -TERM $p 2>/dev/null; done",
            "awk -F',' '{print $1, $2}' /synthetic/projects/cohort/samples.tsv",
        )
        for index, command in enumerate(subjects):
            with self.subTest(subject=command.splitlines()[0]):
                self.invoke(request(tool_use_id=f"toolu_real_{index}",
                                    tool_input={"command": command}))
                record = self.history_records()[-1]
                self.assertEqual(record["subject"], command)
                self.assertNotIn("<redacted>", record["subject"])

    def test_synthetic_credentials_are_redacted_or_skipped(self):
        base64_token = base64.urlsafe_b64encode(
            hashlib.sha256(b"synthetic-permission-secret").digest()).decode()
        hex_token = hashlib.sha256(b"synthetic-permission-hex").hexdigest()
        jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJzeW50aGV0aWMifQ.c2lnbmF0dXJlLXN5bnRoZXRpYw"
        cases = (
            ("curl -H 'Authorization: Bearer abcdef1234567890' https://example.test/x",
             ("abcdef1234567890",)),
            ("curl --api-key sk-synthetic-000000000000 https://example.test",
             ("sk-synthetic-000000000000",)),
            ("PASSWORD=hunter2 deplot", ("hunter2",)),
            ("run --password hunter2", ("hunter2",)),
            ("run --token=ghp_abcdefghijklmnopqrstuvwxyz0123456789",
             ("ghp_abcdefghijklmnopqrstuvwxyz0123456789",)),
            (f"TOKEN={base64_token}", (base64_token,)),
            (f"echo {base64_token}", (base64_token,)),
            (f"echo {hex_token}", (hex_token,)),
            (f"curl -H 'Authorization: Bearer {jwt}'", (jwt,)),
            ("cat '-----BEGIN OPENSSH PRIVATE KEY----- synthbody"
             " -----END OPENSSH PRIVATE KEY-----'", ("synthbody",)),
            ("echo Qx7mK2pR9vT4wY8zL1nB6cD3fG5hJ0sA",
             ("Qx7mK2pR9vT4wY8zL1nB6cD3fG5hJ0sA",)),
        )
        for index, (command, secrets) in enumerate(cases):
            with self.subTest(command=command):
                tool_input = {"command": command}
                self.invoke(request(tool_use_id=f"toolu_secret_{index}", tool_input=tool_input))
                record = self.history_records()[-1]
                self.assertIn("<redacted>", record["subject"])
                for secret in secrets:
                    self.assertNotIn(secret, record["subject"])
                self.assertEqual(record["input_sha256"], digest(tool_input))

        self.invoke(request(tool_use_id="toolu_url",
                            tool_input={"command": "curl https://user:secret@example.test/x"}))
        subject = self.history_records()[-1]["subject"]
        self.assertNotIn("user:secret", subject)
        self.assertIn("https://example.test/x", subject)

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

    def test_the_pending_entry_exists_before_the_history_append(self):
        recorder = load_recorder()
        observed = {}

        def fail(record):
            observed["pending"] = os.path.exists(recorder.pending_path(SESSION))
            raise OSError("synthetic history failure")

        with mock.patch.dict(os.environ, self.env), \
                mock.patch.object(recorder, "append_history", fail):
            with self.assertRaises(OSError):
                recorder.remember_request(request())
        self.assertTrue(observed["pending"])
        self.assertEqual(self.pending_prompts(), {})
        self.assertFalse(self.history.exists())

    def test_a_failed_pending_write_does_not_append_a_history_record(self):
        self.records.mkdir(parents=True)
        (self.records / "pending").write_text("not a directory", encoding="utf-8")
        result = self.run_hook(request())
        self.assert_hook_clean(result)
        self.assertFalse(self.history.exists())

    def test_a_failed_history_append_removes_the_pending_entry(self):
        self.records.mkdir(parents=True)
        self.history.mkdir()
        result = self.run_hook(request())
        self.assert_hook_clean(result)
        self.assertEqual(self.pending_prompts(), {})
        self.assertEqual(self.pending_files(), [])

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


class PermissionOutcomeTests(RecorderHarness):
    def test_post_tool_use_approves_its_prompt_and_clears_it(self):
        self.invoke(request(tool_use_id="toolu_01"))
        self.invoke({"hook_event_name": "PostToolUse", "session_id": SESSION,
                     "tool_name": "Bash", "tool_use_id": "toolu_01"})
        records = self.history_records()
        self.assertEqual([record["kind"] for record in records], ["request", "outcome"])
        outcome = records[-1]
        self.assertEqual(outcome["session_id"], SESSION)
        self.assertEqual(outcome["tool_use_id"], "toolu_01")
        self.assertEqual(outcome["outcome"], "approved")
        self.assertEqual(outcome["source"], "post_tool_use")
        self.assertEqual(outcome["match"], "tool_use_id")
        self.assertNotIn("tool_call_status", outcome)
        self.assertEqual(self.pending_prompts(), {})
        self.assertEqual(self.pending_files(), [])

        before = len(self.history_records())
        self.invoke({"hook_event_name": "PostToolUse", "session_id": SESSION,
                     "tool_use_id": "toolu_other"})
        self.assertEqual(len(self.history_records()), before)
        self.assertEqual(self.pending_prompts(), {})

    def test_post_tool_use_binds_an_ordinary_prompt_by_tool_name_and_input_digest(self):
        self.invoke(request())
        now_ms = int(time.time() * 1000)
        self.create_database([
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_real", 2, "ok",
                                  arguments={"command": "git status"})),
        ])
        self.invoke({"hook_event_name": "PostToolUse", "session_id": SESSION,
                     "tool_name": "Bash", "tool_use_id": "toolu_real",
                     "tool_input": {"command": "git status"}})
        records = self.history_records()
        self.assertEqual([record["kind"] for record in records], ["request", "outcome"])
        outcome = records[-1]
        self.assertEqual(outcome["tool_use_id"], "toolu_real")
        self.assertEqual(outcome["outcome"], "approved")
        self.assertEqual(outcome["source"], "post_tool_use")
        self.assertEqual(outcome["match"], "input_digest")
        self.assertNotIn("tool_call_status", outcome)
        self.assertEqual(self.pending_prompts(), {})
        self.assertEqual(self.pending_files(), [])

    def test_post_tool_use_without_a_matching_prompt_writes_nothing(self):
        self.invoke(request())
        before = len(self.history_records())
        self.invoke({"hook_event_name": "PostToolUse", "session_id": SESSION,
                     "tool_name": "Bash", "tool_use_id": "toolu_other",
                     "tool_input": {"command": "git diff"}})
        self.assertEqual(len(self.history_records()), before)
        self.assertEqual(len(self.pending_prompts()), 1)

    def test_two_identical_ordinary_prompts_are_never_bound_to_one_call(self):
        now_ms = int(time.time() * 1000)
        self.invoke(request(tool_input={"command": "echo same"}))
        self.invoke(request(tool_input={"command": "echo same"}))
        self.create_database([
            message_row(SESSION, now_ms - 2000,
                        tool_call("toolu_approved", 2, content_text("ok"),
                                  arguments={"command": "echo same"})),
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_denied", 3,
                                  content_text("Permission denied by user"),
                                  arguments={"command": "echo same"})),
        ])
        before = len(self.history_records())
        self.invoke({"hook_event_name": "PostToolUse", "session_id": SESSION,
                     "tool_name": "Bash", "tool_use_id": "toolu_approved",
                     "tool_input": {"command": "echo same"}})
        self.assertEqual(len(self.history_records()), before)
        self.assertEqual(len(self.pending_prompts()), 2)
        self.invoke({"hook_event_name": "Stop", "session_id": SESSION})
        outcomes = self.outcome_records()
        self.assertEqual(len(outcomes), 2)
        for outcome in outcomes:
            self.assertEqual((outcome["tool_use_id"], outcome["outcome"],
                              outcome["source"], outcome["match"]),
                             (None, "unresolved", "runtime_db", "ambiguous"))
        self.assertFalse(any(outcome["outcome"] == "approved"
                             for outcome in outcomes))
        self.assertEqual(self.pending_prompts(), {})

    def test_two_agreeing_candidate_calls_share_one_outcome(self):
        now_ms = int(time.time() * 1000)
        self.invoke(request(tool_input={"command": "echo same"}))
        self.create_database([
            message_row(SESSION, now_ms - 2000,
                        tool_call("toolu_a", 2, content_text("ok"),
                                  arguments={"command": "echo same"})),
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_b", 2, content_text("ok"),
                                  arguments={"command": "echo same"})),
        ])
        before = len(self.history_records())
        self.invoke({"hook_event_name": "PostToolUse", "session_id": SESSION,
                     "tool_name": "Bash", "tool_use_id": "toolu_a",
                     "tool_input": {"command": "echo same"}})
        self.assertEqual(len(self.history_records()), before)
        self.assertEqual(len(self.pending_prompts()), 1)
        self.invoke({"hook_event_name": "Stop", "session_id": SESSION})
        outcomes = self.outcome_records()
        self.assertEqual(len(outcomes), 1)
        self.assertEqual((outcomes[0]["tool_use_id"], outcomes[0]["outcome"],
                          outcomes[0]["source"], outcomes[0]["match"]),
                         (None, "approved", "runtime_db", "input_digest"))
        self.assertEqual(outcomes[0]["tool_call_status"], 2)
        self.assertEqual(self.pending_prompts(), {})

    def test_post_tool_use_binds_only_the_call_the_event_names(self):
        now_ms = int(time.time() * 1000)
        self.invoke(request())
        self.create_database([
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_recorded", 2, "ok",
                                  arguments={"command": "git status"})),
        ])
        before = len(self.history_records())
        self.invoke({"hook_event_name": "PostToolUse", "session_id": SESSION,
                     "tool_name": "Bash", "tool_use_id": "toolu_event",
                     "tool_input": {"command": "git status"}})
        self.assertEqual(len(self.history_records()), before)
        self.assertEqual(len(self.pending_prompts()), 1)
        self.invoke({"hook_event_name": "Stop", "session_id": SESSION})
        outcome = self.outcome_records()[0]
        self.assertEqual((outcome["tool_use_id"], outcome["outcome"],
                          outcome["source"], outcome["match"]),
                         ("toolu_recorded", "approved", "runtime_db",
                          "input_digest"))

    def test_an_id_carrying_prompt_is_never_bound_by_another_id(self):
        now_ms = int(time.time() * 1000)
        self.invoke(request(tool_use_id="toolu_own"))
        self.create_database([
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_foreign", 2, "ok",
                                  arguments={"command": "git status"})),
        ])
        before = len(self.history_records())
        self.invoke({"hook_event_name": "PostToolUse", "session_id": SESSION,
                     "tool_name": "Bash", "tool_use_id": "toolu_foreign",
                     "tool_input": {"command": "git status"}})
        self.assertEqual(len(self.history_records()), before)
        self.assertEqual(set(self.pending_prompts()), {"toolu_own"})

    def test_post_tool_use_binds_nothing_without_a_readable_database(self):
        self.invoke(request(session_id="missing-db"))
        before = len(self.history_records())
        self.invoke({"hook_event_name": "PostToolUse", "session_id": "missing-db",
                     "tool_name": "Bash", "tool_use_id": "toolu_missing",
                     "tool_input": {"command": "git status"}})
        self.assertEqual(len(self.history_records()), before)
        self.assertEqual(len(self.pending_prompts()), 1)

        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.database.write_bytes(b"not a sqlite database\n")
        self.invoke(request(session_id="corrupt-db",
                            tool_input={"command": "git diff"}))
        before = len(self.history_records())
        self.invoke({"hook_event_name": "PostToolUse", "session_id": "corrupt-db",
                     "tool_name": "Bash", "tool_use_id": "toolu_corrupt",
                     "tool_input": {"command": "git diff"}})
        self.assertEqual(len(self.history_records()), before)
        self.assertEqual(len(self.pending_prompts()), 2)

    def test_stop_resolves_ordinary_prompts_from_the_database_by_turn_tool_and_input(self):
        now_ms = int(time.time() * 1000)
        cases = (
            ("approved", "git status", 2, content_text("ok")),
            ("denied", "rm -rf /synthetic/scratch", 3,
             content_text("Permission denied by user")),
            ("failed", "false", 3, content_text("Command failed: exit 1")),
            ("running", "sleep 60", 1, content_text("running")),
        )
        for _, command, _, _ in cases:
            self.invoke(request(tool_input={"command": command}))
        self.invoke(request(tool_input={"command": "echo missing"}))
        self.create_database([
            message_row(SESSION, now_ms - 1000,
                        tool_call(f"toolu_{label}", status, result,
                                  arguments={"command": command}))
            for label, command, status, result in cases])
        self.invoke({"hook_event_name": "Stop", "session_id": SESSION})
        outcomes = self.outcome_records()
        self.assertEqual(len(outcomes), 5)
        by_id = {outcome["tool_use_id"]: outcome for outcome in outcomes
                 if outcome["tool_use_id"] is not None}
        expected = {
            "toolu_approved": ("approved", "runtime_db", 2),
            "toolu_denied": ("denied", "runtime_db", 3),
            "toolu_failed": ("failed", "runtime_db", 3),
            "toolu_running": ("unresolved", "runtime_db", 1),
        }
        for tool_use_id, (outcome, source, status) in expected.items():
            self.assertEqual((by_id[tool_use_id]["outcome"],
                              by_id[tool_use_id]["source"],
                              by_id[tool_use_id]["tool_call_status"]),
                             (outcome, source, status))
            self.assertEqual(by_id[tool_use_id]["match"], "input_digest")
        missing = [outcome for outcome in outcomes
                   if outcome["tool_use_id"] is None]
        self.assertEqual(len(missing), 1)
        self.assertEqual((missing[0]["outcome"], missing[0]["source"],
                          missing[0]["match"]),
                         ("unresolved", "none", "input_digest"))
        self.assertNotIn("tool_call_status", missing[0])
        self.assertEqual(self.pending_prompts(), {})

    def test_database_resolution_prefers_the_prompt_turn_but_accepts_another_turn(self):
        now_ms = int(time.time() * 1000)
        self.invoke(request(turn_id=TURN,
                            tool_input={"command": "echo preferred"}))
        self.invoke(request(turn_id=TURN,
                            tool_input={"command": "echo fallback"}))
        self.create_database([
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_other_turn", 3,
                                  content_text("Permission denied by user"),
                                  arguments={"command": "echo preferred"}),
                        turn_id="turn-other"),
            message_row(SESSION, now_ms - 2000,
                        tool_call("toolu_own_turn", 2, "ok",
                                  arguments={"command": "echo preferred"}),
                        turn_id=TURN),
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_only_other", 3,
                                  content_text("Command failed"),
                                  arguments={"command": "echo fallback"}),
                        turn_id="turn-other"),
        ])
        self.invoke({"hook_event_name": "Stop", "session_id": SESSION})
        outcomes = {outcome["tool_use_id"]: outcome
                    for outcome in self.outcome_records()}
        self.assertEqual((outcomes["toolu_own_turn"]["outcome"],
                          outcomes["toolu_own_turn"]["source"],
                          outcomes["toolu_own_turn"]["match"]),
                         ("approved", "runtime_db", "input_digest"))
        self.assertNotIn("toolu_other_turn", outcomes)
        self.assertEqual((outcomes["toolu_only_other"]["outcome"],
                          outcomes["toolu_only_other"]["source"]),
                         ("failed", "runtime_db"))

    def test_an_ordinary_prompt_whose_input_changed_stays_unresolved(self):
        self.invoke(request(tool_input={"command": "git status"}))
        now_ms = int(time.time() * 1000)
        self.create_database([
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_changed", 2, "ok",
                                  arguments={"command": "git status --short"})),
        ])
        self.invoke({"hook_event_name": "SessionEnd", "session_id": SESSION,
                     "reason": "logout"})
        outcomes = self.outcome_records()
        self.assertEqual(len(outcomes), 1)
        self.assertEqual((outcomes[0]["tool_use_id"], outcomes[0]["outcome"],
                          outcomes[0]["source"], outcomes[0]["match"]),
                         (None, "unresolved", "none", "input_digest"))
        self.assertEqual(self.pending_prompts(), {})

    def test_stop_resolves_every_remaining_prompt_against_the_client_database(self):
        now_ms = int(time.time() * 1000)
        for tool_use_id in ("toolu_approved", "toolu_denied", "toolu_failed",
                            "toolu_running", "toolu_cancelled", "toolu_missing"):
            self.invoke(request(tool_use_id=tool_use_id))
        self.create_database([
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_approved", 2, content_text("ok"))),
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_denied", 3,
                                  content_text("Permission denied by user"))),
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_failed", 3,
                                  content_text("Command failed: exit 1"))),
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_running", 1, content_text("running"))),
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_cancelled", 4, content_text("cancelled"))),
        ])
        self.invoke({"hook_event_name": "Stop", "session_id": SESSION})
        outcomes = self.outcomes()
        self.assertEqual(set(outcomes),
                         {"toolu_approved", "toolu_denied", "toolu_failed",
                          "toolu_running", "toolu_cancelled", "toolu_missing"})
        self.assertEqual((outcomes["toolu_approved"]["outcome"],
                          outcomes["toolu_approved"]["source"],
                          outcomes["toolu_approved"]["tool_call_status"]),
                         ("approved", "runtime_db", 2))
        self.assertEqual((outcomes["toolu_denied"]["outcome"],
                          outcomes["toolu_denied"]["source"],
                          outcomes["toolu_denied"]["tool_call_status"]),
                         ("denied", "runtime_db", 3))
        self.assertEqual((outcomes["toolu_failed"]["outcome"],
                          outcomes["toolu_failed"]["source"],
                          outcomes["toolu_failed"]["tool_call_status"]),
                         ("failed", "runtime_db", 3))
        self.assertEqual((outcomes["toolu_running"]["outcome"],
                          outcomes["toolu_running"]["source"],
                          outcomes["toolu_running"]["tool_call_status"]),
                         ("unresolved", "runtime_db", 1))
        self.assertEqual((outcomes["toolu_cancelled"]["outcome"],
                          outcomes["toolu_cancelled"]["source"],
                          outcomes["toolu_cancelled"]["tool_call_status"]),
                         ("unresolved", "runtime_db", 4))
        self.assertEqual((outcomes["toolu_missing"]["outcome"],
                          outcomes["toolu_missing"]["source"]),
                         ("unresolved", "none"))
        self.assertNotIn("tool_call_status", outcomes["toolu_missing"])
        self.assertEqual(self.pending_prompts(), {})

    def test_stop_and_session_end_clear_only_their_own_session(self):
        now_ms = int(time.time() * 1000)
        self.invoke(request(session_id="session-a", tool_use_id="toolu_a"))
        self.invoke(request(session_id="session-b", tool_use_id="toolu_b"))
        self.create_database([
            message_row("session-a", now_ms - 1000, tool_call("toolu_a", 2, "ok")),
        ])
        self.invoke({"hook_event_name": "Stop", "session_id": "session-a"})
        self.assertEqual(set(self.outcomes()), {"toolu_a"})
        self.assertEqual(set(self.pending_prompts()), {"toolu_b"})
        self.invoke({"hook_event_name": "SessionEnd", "session_id": "session-b",
                     "reason": "logout"})
        self.assertEqual(self.outcomes()["toolu_b"]["outcome"], "unresolved")
        self.assertEqual(self.outcomes()["toolu_b"]["source"], "none")
        self.assertEqual(self.pending_prompts(), {})
        self.assertEqual(self.pending_files(), [])

    def test_a_missing_changed_or_corrupt_database_yields_unresolved(self):
        # A missing database file.
        self.invoke(request(session_id="missing", tool_use_id="toolu_missing"))
        self.invoke({"hook_event_name": "Stop", "session_id": "missing"})
        self.assertEqual(self.outcomes()["toolu_missing"]["outcome"], "unresolved")
        self.assertEqual(self.outcomes()["toolu_missing"]["source"], "none")

        # A database whose message-row table changed shape.
        self.create_database(table="local_runtime_message_rows",
                             schema="id INTEGER, payload TEXT")
        self.invoke(request(session_id="changed", tool_use_id="toolu_changed"))
        self.invoke({"hook_event_name": "Stop", "session_id": "changed"})
        self.assertEqual(self.outcomes()["toolu_changed"]["outcome"], "unresolved")
        self.assertEqual(self.outcomes()["toolu_changed"]["source"], "none")

        # A file that is not a SQLite database at all.
        self.database.unlink()
        self.database.write_bytes(b"not a sqlite database\n")
        self.invoke(request(session_id="corrupt", tool_use_id="toolu_corrupt"))
        self.invoke({"hook_event_name": "Stop", "session_id": "corrupt"})
        self.assertEqual(self.outcomes()["toolu_corrupt"]["outcome"], "unresolved")
        self.assertEqual(self.outcomes()["toolu_corrupt"]["source"], "none")
        self.assertEqual(self.pending_prompts(), {})

    def test_a_locked_database_yields_unresolved_and_the_hook_still_succeeds(self):
        now_ms = int(time.time() * 1000)
        self.create_database([
            message_row(SESSION, now_ms - 1000, tool_call("toolu_01", 2, "ok")),
        ])
        self.invoke(request(tool_use_id="toolu_01"))
        locker = sqlite3.connect(self.database)
        self.addCleanup(locker.close)
        locker.execute("BEGIN EXCLUSIVE")
        self.invoke({"hook_event_name": "Stop", "session_id": SESSION})
        locker.rollback()
        outcome = self.outcomes()["toolu_01"]
        self.assertEqual(outcome["outcome"], "unresolved")
        self.assertEqual(outcome["source"], "none")
        self.assertEqual(self.pending_prompts(), {})

    def test_the_database_is_opened_read_only(self):
        now_ms = int(time.time() * 1000)
        self.create_database([
            message_row(SESSION, now_ms - 1000, tool_call("toolu_01", 2, "ok")),
        ])
        before = self.database.read_bytes()
        self.database.chmod(0o400)
        self.database.parent.chmod(0o500)
        self.addCleanup(self.database.chmod, 0o600)
        self.addCleanup(self.database.parent.chmod, 0o700)
        self.invoke(request(tool_use_id="toolu_01"))
        self.invoke({"hook_event_name": "Stop", "session_id": SESSION})
        self.assertEqual(self.outcomes()["toolu_01"]["outcome"], "approved")
        self.assertEqual(self.database.read_bytes(), before)
        for suffix in ("-wal", "-shm", "-journal"):
            self.assertFalse(Path(str(self.database) + suffix).exists(), suffix)

    def test_two_pending_prompts_receive_only_their_own_outcome(self):
        now_ms = int(time.time() * 1000)
        self.invoke(request(tool_use_id="toolu_a"))
        self.invoke(request(tool_use_id="toolu_b"))
        self.invoke({"hook_event_name": "PostToolUse", "session_id": SESSION,
                     "tool_use_id": "toolu_a"})
        self.create_database([
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_b", 3,
                                  content_text("User rejected the request"))),
        ])
        self.invoke({"hook_event_name": "Stop", "session_id": SESSION})
        outcomes = self.outcomes()
        self.assertEqual((outcomes["toolu_a"]["outcome"], outcomes["toolu_a"]["source"]),
                         ("approved", "post_tool_use"))
        self.assertEqual((outcomes["toolu_b"]["outcome"], outcomes["toolu_b"]["source"],
                          outcomes["toolu_b"]["tool_call_status"]),
                         ("denied", "runtime_db", 3))
        self.assertNotIn("tool_call_status", outcomes["toolu_a"])

    def test_the_lookup_is_bounded_to_the_session_and_around_the_prompt(self):
        now_ms = int(time.time() * 1000)
        for tool_use_id in ("toolu_old", "toolu_other", "toolu_fresh"):
            self.invoke(request(tool_use_id=tool_use_id))
        self.create_database([
            # A day old, outside the window around the prompt.
            message_row(SESSION, now_ms - 24 * 60 * 60 * 1000,
                        tool_call("toolu_old", 2, "ok")),
            # Another session's row with the same id is not this session's call.
            message_row("session-other", now_ms - 1000,
                        tool_call("toolu_other", 2, "ok")),
            # Both rows precede the prompt; newest first must pick the newer.
            message_row(SESSION, now_ms - 2000,
                        tool_call("toolu_fresh", 1, "running")),
            message_row(SESSION, now_ms - 1000,
                        tool_call("toolu_fresh", 2, "ok")),
        ])
        self.invoke({"hook_event_name": "Stop", "session_id": SESSION})
        outcomes = self.outcomes()
        self.assertEqual((outcomes["toolu_old"]["outcome"], outcomes["toolu_old"]["source"]),
                         ("unresolved", "none"))
        self.assertEqual((outcomes["toolu_other"]["outcome"], outcomes["toolu_other"]["source"]),
                         ("unresolved", "none"))
        self.assertEqual((outcomes["toolu_fresh"]["outcome"],
                          outcomes["toolu_fresh"]["tool_call_status"]),
                         ("approved", 2))

    def test_the_recorder_sql_reads_the_real_message_rows(self):
        now_ms = int(time.time() * 1000)
        self.create_database([
            message_row(SESSION, now_ms - 1000, tool_call("toolu_01", 2, "ok")),
        ])
        recorder = load_recorder()
        self.assertIn("local_runtime_message_rows", recorder.LOOKUP_SQL)
        connection = sqlite3.connect(self.database)
        try:
            rows = connection.execute(
                recorder.LOOKUP_SQL,
                (SESSION, now_ms - recorder.LOOKUP_WINDOW_MS,
                 now_ms + recorder.LOOKUP_SLACK_MS, recorder.LOOKUP_ROW_LIMIT)).fetchall()
        finally:
            connection.close()
        self.assertEqual(len(rows), 1)
        document = json.loads(rows[0][2])
        self.assertEqual(document["tool_calls"][0]["tool_call_id"], "toolu_01")


if __name__ == "__main__":
    unittest.main()

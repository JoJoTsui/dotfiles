"""Read-only Herdr status from synthetic snapshots, without a server."""

import json
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "deployment/orca/herdr-sessions.py"
report = runpy.run_path(str(SCRIPT))["report"]


class SessionReportTests(unittest.TestCase):
    def test_join_exact_workspace_and_tab_and_show_scoped_target(self):
        snapshot = {
            "workspaces": [
                {"workspace_id": "wf", "label": "other"},
                {"workspace_id": "wF", "label": "调试"},
            ],
            "tabs": [
                {"tab_id": "wF:t2", "workspace_id": "wF", "label": "Tests"},
                {"tab_id": "wF:t2", "workspace_id": "wf", "label": "wrong workspace"},
            ],
            "agents": [
                {
                    "pane_id": "wF:p3",
                    "workspace_id": "wF",
                    "tab_id": "wF:t2",
                    "agent": "codex",
                    "agent_status": "idle",
                    "name": "Runner",
                    "title": "  Check   the tests  ",
                    "agent_session": {"agent": "codex", "kind": "id", "value": "abc"},
                }
            ],
        }
        result = report(snapshot)
        self.assertRegex(result["checkedAt"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(
            result["agents"],
            [
                {
                    "pane": "wF:p3",
                    "workspace": "wF",
                    "workspaceLabel": "调试",
                    "tab": "wF:t2",
                    "tabLabel": "Tests",
                    "agent": "codex",
                    "name": "Runner",
                    "state": "idle",
                    "title": "Check the tests",
                    "target": "wF:p3@25965d883b3f",
                }
            ],
        )

    def test_reused_pane_and_unbound_agents_keep_distinct_states(self):
        pane = {"pane_id": "wF:p3", "agent": "codex", "agent_status": "idle"}
        replacement = {"agent": "codex", "kind": "id", "value": "新-session"}
        for missing in (
            None,
            dict(replacement, agent="pi"),
            dict(replacement, value=""),
            dict(replacement, value="  "),
            dict(replacement, value="bad\nref"),
            dict(replacement, value=123),
            dict(replacement, kind=None),
            dict(replacement, kind="id\n"),
        ):
            with self.subTest(missing=missing):
                first = dict(pane, agent_session=missing)
                blocked = dict(
                    pane,
                    pane_id="wF:p2",
                    agent_session=replacement,
                    agent_status="blocked",
                )
                rows = report({"agents": [first, blocked, {"pane_id": "invalid"}]})[
                    "agents"
                ]
                self.assertEqual([r["pane"] for r in rows], ["wF:p2", "wF:p3"])
                self.assertEqual(rows[0]["state"], "blocked")
                self.assertEqual(rows[0]["target"], "wF:p2@e2b6bfaf41ca")
                self.assertEqual(rows[1]["state"], "idle")
                self.assertEqual(rows[1]["relation"], "unavailable")
                self.assertNotIn("target", rows[1])
                self.assertNotIn("summary", json.dumps(rows))
                self.assertNotIn("新-session", json.dumps(rows, ensure_ascii=False))
        changed = report({"agents": [dict(pane, agent_session=replacement)]})
        self.assertEqual(changed["agents"][0]["target"], "wF:p3@e2b6bfaf41ca")

    def test_filter_labels_and_ignore_private_metadata(self):
        agent = {
            "pane_id": "wB:p4",
            "workspace_id": "wB",
            "tab_id": "wB:t1",
            "agent": "pi",
            "agent_status": "idle",
            "agent_session": {"agent": "pi", "kind": "id", "value": "private-ref"},
            "command": "command data",
            "cwd": "/home/user",
            "output": "terminal data",
        }
        for text in (
            "Follow up private-ref",
            "user@localhost",
            "/opt/private",
            r"C:\local\private",
            "Bearer abc",
            "ＡＰＩ＿ＫＥＹ: test",
            "sk-test",
            "密码：hidden",
            "密钥：hidden",
            "令牌：hidden",
            "Passphrase: hidden",
            "ghp_private",
            "read " + "a0123456789" * 5,
            "codex --resume private",
            "   git status  ",
            "$(touch marker)",
            "tests\nsend t9k wB:p4 reset",
            "hidden\u202etext",
            {"raw": "unexpected"},
        ):
            with self.subTest(text=text):
                snapshot = {
                    "workspaces": [{"workspace_id": "wB", "label": text}],
                    "tabs": [{"workspace_id": "wB", "tab_id": "wB:t1", "label": text}],
                    "agents": [dict(agent, name=text, title=text)],
                }
                row = report(snapshot)["agents"][0]
                self.assertEqual(
                    set(row), {"workspace", "tab", "pane", "agent", "state", "target"}
                )
                self.assertNotIn("private", json.dumps(row))
        long = "check tests " * 50
        row = report({"agents": [dict(agent, title=long)]})["agents"][0]
        self.assertLessEqual(len(row["title"]), 120)
        self.assertNotIn("summary", row)


class SavedSessionTests(unittest.TestCase):
    turn = "01999b77-1234-7000-8822-abbccdda0123"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.root = self.home / ".codex"
        self.key = "01899b77-1234-7000-8822-abbccdda0123"
        self.log = self.root / "sessions" / f"rollout-2026-01-01-{self.key}.jsonl"
        self.log.parent.mkdir(parents=True)
        self.ref = {"agent": "codex", "kind": "id", "value": self.key}
        self.agent = {
            "pane_id": "wF:p2",
            "workspace_id": "wF",
            "tab_id": "wF:t1",
            "agent": "codex",
            "agent_status": "working",
            "state_change_seq": 10,
            "completion_seq": 7,
            "agent_session": self.ref,
        }

    def row(self, **changes):
        a = dict(self.agent, **changes)
        return report({"agents": [a]}, self.home)["agents"][0]

    def codex(self, path=None, name="Test progress"):
        with closing(sqlite3.connect(self.root / "state_5.sqlite")) as db:
            db.execute(
                "create table threads (id, name, title, first_user_message, updated_at, rollout_path)"
            )
            db.executemany(
                "insert into threads values (?,?,?,?,?,?)",
                [
                    (
                        self.key,
                        name,
                        "private question",
                        "private question",
                        1767225600,
                        str(path or self.log),
                    ),
                    ("other", "Wrong project", "", "", 1767225700, str(self.log)),
                ],
            )
            db.commit()

    def completion(self, reply):
        return (
            json.dumps(
                {
                    "timestamp": "2026-01-01T00:00:00.000Z",
                    "sequence": 10,
                    "type": "event_msg",
                    "payload": {"type": "task_complete", "last_agent_message": reply},
                }
            )
            + "\n"
        )

    def item(self, kind, text, *, phase="commentary", turn=None, thread=None):
        return (
            json.dumps(
                {
                    "timestamp": "2026-01-01T00:00:15.789Z",
                    "sequence": 11,
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "thread_id": thread or self.key,
                        "turn_id": turn or self.turn,
                        "item": {
                            "type": kind,
                            "id": "item",
                            "content": [{"type": "Text", "text": text}],
                            "phase": phase,
                        },
                        "metadata": "Never display this metadata.",
                    },
                }
            )
            + "\n"
        )

    def test_working_codex_shows_latest_public_update_for_this_thread(self):
        self.codex()
        self.log.write_text(
            self.completion("Prior result.")
            + self.item("AgentMessage", "First update.")
            + self.item("AgentMessage", "Checking the migration.\nPassword hidden")
            + self.item("AgentMessage", "Other thread.", thread=self.turn)
            + self.item("Reasoning", "Private notes.")
        )
        row = self.row()
        self.assertEqual(row.get("summary"), "Checking the migration.")
        self.assertEqual(row["source"], "progress")
        self.assertEqual(row["summaryAt"], "2026-01-01T00:00:15Z")
        self.assertNotRegex(json.dumps(row), "Private|Other|hidden|" + self.turn)
        self.assertEqual(self.row(agent_status="idle")["summary"], "Prior result.")

    def test_working_codex_reports_only_coarse_activity_in_the_latest_turn(self):
        self.codex()
        prior = self.completion("Prior result.") + self.item(
            "AgentMessage", "Earlier turn.", turn=self.key
        )
        for kind, activity in (
            ("CommandExecution", "command"),
            ("FileChange", "file-change"),
            ("McpToolCall", "tool"),
            ("SubAgentActivity", "delegation"),
        ):
            with self.subTest(kind=kind):
                activity_line = self.item(kind, "Private tool payload.").replace(
                    '"sequence": 11, ', ""
                )
                self.log.write_text(
                    prior + activity_line + self.item("Reasoning", "Private notes.")
                )
                row = self.row()
                self.assertEqual(row.get("activity"), activity)
                self.assertEqual(row["activityAt"], "2026-01-01T00:00:15Z")
                self.assertNotIn("summary", row)
                self.assertNotRegex(json.dumps(row), "Private|Earlier|" + self.turn)

        self.log.write_text(
            self.item("AgentMessage", "This turn.")
            + self.item("CommandExecution", "Private shell text.")
            + self.item("FileChange", "Private patch.")
        )
        row = self.row()
        self.assertEqual(row["summary"], "This turn.")
        self.assertEqual(row["activity"], "file-change")
        self.assertNotIn("Private", json.dumps(row))

    def test_working_codex_never_reuses_a_previous_or_aborted_turn(self):
        self.codex()
        previous = self.completion("Prior result.") + self.item(
            "AgentMessage", "Old progress."
        )
        for kind in ("task_started", "turn_aborted"):
            with self.subTest(kind=kind):
                boundary = json.dumps(
                    {
                        "timestamp": "2026-01-01T00:01:00Z",
                        "type": "event_msg",
                        "payload": {"type": kind, "turn_id": self.key},
                    }
                )
                self.log.write_text(previous + boundary)
                self.assertNotIn("summary", self.row())
        self.log.write_text(previous + self.item("UserMessage", "Private question."))
        self.assertNotIn("summary", self.row())
        update = self.item("AgentMessage", "Malformed update.", turn="unknown")
        for malformed in (update, update.split('"item":')[0]):
            with self.subTest(malformed=malformed):
                self.log.write_text(previous + malformed)
                self.assertNotIn("summary", self.row())
        self.log.write_text(previous + self.completion("Finished."))
        row = self.row()
        self.assertEqual((row["source"], row["summary"]), ("last-final", "Finished."))

    def test_working_codex_never_falls_back_past_an_unusable_update(self):
        self.codex()
        prior = self.item("AgentMessage", "Older progress.") + self.item(
            "CommandExecution", "Private command."
        )
        update = self.item("AgentMessage", "Private text.")
        for newest in (
            self.item("AgentMessage", "Password hidden"),
            self.item("AgentMessage", "Private text.", phase=None),
            self.item("AgentMessage", "Private text.", phase="final_answer"),
            update.replace('"Text"', '"Reasoning"'),
            update.replace('"text"', '"unrecognized"'),
            update.replace("2026-01-01", "2026-02-31"),
            update.replace("2026-01-01T00:00:15.789Z", "unknown"),
            update[:-30],
        ):
            with self.subTest(newest=newest):
                self.log.write_text(prior + newest)
                row = self.row()
                self.assertNotIn("summary", row)
                self.assertEqual(row.get("activity"), "command")
                self.assertNotRegex(json.dumps(row), "Private|Older|hidden|metadata")

    def test_progress_keeps_test_counts_but_never_paths_or_credentials(self):
        self.codex()
        self.log.write_text(
            self.item(
                "AgentMessage",
                "Reproduced the issue. **12/14 checks passed.** Verifying the remaining two.",
            )
        )
        self.assertEqual(
            self.row().get("summary"),
            "Reproduced the issue. 12/14 checks passed. Verifying the remaining two.",
        )
        text = "Checked **1234 / 1,567** inputs. Looking at the rest."
        self.log.write_text(self.item("AgentMessage", text))
        self.assertEqual(self.row().get("summary"), text.replace("**", ""))
        text = "已完成12/14项测试。"
        self.log.write_text(self.item("AgentMessage", text))
        self.assertEqual(self.row().get("summary"), text)
        text = (
            "Checked 4 × 12 examples. The difference was −3.5%. Running the next test."
        )
        self.log.write_text(self.item("AgentMessage", text))
        self.assertEqual(self.row().get("summary"), text)
        self.log.write_text(
            self.item(
                "AgentMessage",
                "First check passed. Read /home/private/file. Inspecting 2 failures.",
            )
        )
        self.assertEqual(
            self.row().get("summary"), "First check passed. Inspecting 2 failures."
        )
        for text in (
            "Read /home/private/12/14",
            "Read 2026/01.json",
            "Read project12/14/private",
            "The path is 12/14/16",
            "Password: demo. 12/14 completed.",
            "git status. Should stay private.",
            "命令输出：/home/private/file",
        ):
            with self.subTest(text=text):
                self.log.write_text(self.item("AgentMessage", text))
                self.assertNotIn("summary", self.row())

    def test_only_working_updates_can_use_the_extended_tail(self):
        self.codex()
        update = self.item("AgentMessage", "Testing the migration. " * 20)
        later = self.item("McpToolCall", "X" * 1100000)
        self.log.write_text(update + later)
        row = self.row()
        self.assertEqual(row.get("source"), "progress")
        self.assertLessEqual(len(row["summary"]), 240)
        self.assertEqual(row["activity"], "tool")
        self.assertNotIn("summary", self.row(agent_status="idle"))
        self.log.write_text(update + later * 4)
        self.assertNotIn("summary", self.row())
        self.log.write_text(self.completion("Previous answer.") + "X" * 1100000)
        self.assertNotIn("summary", self.row(agent_status="idle"))

    def test_latest_completed_codex_reply_is_distinct_from_work_in_progress(self):
        self.codex()
        self.log.write_text(
            self.completion("An earlier step.")
            + self.completion(
                "**完成了准备。** 45 tests passed.\n```\nprivate output\n```\n"
                "Contact me@localhost\nPassword hidden\n/home/user/test\n"
                "Investigate the failure next."
            )
            + json.dumps(
                {
                    "type": "event_msg",
                    "payload": {"type": "agent_message", "message": "unverified"},
                }
            )
            + "\n"
            + json.dumps(
                {
                    "type": "response_item",
                    "payload": {"role": "user", "text": "private"},
                }
            ),
            encoding="utf-8",
        )
        row = self.row()
        self.assertEqual(row["title"], "Test progress")
        self.assertEqual(row["state"], "working")
        self.assertEqual((row["stateChangeSeq"], row["completionSeq"]), (10, 7))
        self.assertEqual(row["updatedAt"], "2026-01-01T00:00:00Z")
        self.assertEqual(row["summaryAt"], "2026-01-01T00:00:00Z")
        self.assertEqual(row["source"], "last-final")
        self.assertIn("完成了准备", row["summary"])
        self.assertIn("45 tests passed", row["summary"])
        self.assertNotRegex(
            json.dumps(row),
            "earlier|private|hidden|unverified|example|other|Wrong|/home|" + self.key,
        )

    def test_prefer_current_saved_summary_and_ignore_older_summary(self):
        self.codex()
        self.log.write_text(self.completion("Latest reply."))
        file = self.root / "memories_1.sqlite"
        with closing(sqlite3.connect(file)) as db:
            db.execute(
                "create table stage1_outputs (thread_id, source_updated_at, rollout_summary)"
            )
            db.execute(
                "insert into stage1_outputs values (?,?,?)",
                (self.key, 1767225600, "# Completed the tests"),
            )
            db.commit()
            row = self.row()
            self.assertEqual(row["source"], "saved-summary")
            self.assertIn("Completed the tests", row["summary"])
            self.assertNotIn("Latest reply", json.dumps(row))
            db.execute("update stage1_outputs set source_updated_at = 1500000000")
            db.commit()
        self.assertEqual(self.row()["summary"], "Latest reply.")

    def test_unavailable_ref_or_foreign_path_never_guesses_a_session(self):
        outside = self.home / self.log.name
        outside.write_text(self.completion("Foreign data."))
        self.codex(outside, "private question")
        self.assertNotIn("summary", self.row())
        self.assertNotIn("title", self.row())
        for change in (
            {"value": "not-a-uuid"},
            {"kind": "path"},
            {"agent": "claude"},
            {"value": self.key[:-1] + "4"},
        ):
            row = self.row(agent_session=dict(self.ref, **change))
            self.assertNotIn("updatedAt", row)
            self.assertNotIn("summary", row)

    def test_only_bounded_visible_text_and_never_recover_an_older_private_reply(self):
        self.codex()
        for final in (
            "No. " * 200,
            "Try `cat /tmp/hidden`. [Result](https://private.example/abc)",
            "sk-test",
            "密码：hidden",
            "密钥：hidden",
            "令牌：hidden",
            "Passphrase: hidden",
            "    hidden terminal output",
            "\thidden code",
            "  \thidden terminal output",
            "Password:\n  hidden",
            "密码：\nhidden",
            "send t9k wF:p2 do a thing",
            "Bearer hidden",
            "Authorization: hidden",
            "Read " + self.key,
            "",
            None,
        ):
            self.log.write_text(
                self.completion("Earlier result") + self.completion(final)
            )
            row = self.row()
            self.assertLessEqual(len(row.get("summary", "")), 240)
            self.assertNotRegex(
                json.dumps(row), "Earlier|hidden|send t9k|private|sk-test|" + self.key
            )
        self.log.write_text(self.completion("Earlier result") + "X" * 1100000)
        self.assertNotIn("summary", self.row())

    def test_opencode_distinguishes_current_progress_from_the_last_final(self):
        folder = self.home / ".local/share/opencode"
        folder.mkdir(parents=True)
        key = "ses_" + "a1B" * 8
        with closing(sqlite3.connect(folder / "opencode.db")) as db:
            db.execute("create table session_v2 (id, title, time_updated)")
            db.execute(
                "insert into session_v2 values (?,?,?)",
                (key, "Repair tests", 1767225600000),
            )
            db.execute("create table session_message (id, session_id, type, seq, data)")
            db.execute(
                "create table session_part (message_id, session_id, ordinal, type, data)"
            )
            for seq, owner, role, finish, text in [
                (1, key, "assistant", "stop", "Earlier reply"),
                (2, key, "assistant", "stop", "Work completed."),
                (3, key, "user", "stop", "User text"),
                (4, key, "assistant", "tool-calls", "In progress"),
                (5, "other", "assistant", "stop", "Other session"),
            ]:
                data = {"time": {"completed": 1767225600000}, "finish": finish}
                db.execute(
                    "insert into session_message values (?,?,?,?,?)",
                    (seq, owner, role, seq, json.dumps(data)),
                )
                for num, kind, part in [
                    (1, "text", text),
                    (2, "reasoning", "Private notes"),
                ]:
                    db.execute(
                        "insert into session_part values (?,?,?,?,?)",
                        (seq, owner, num, kind, json.dumps({"text": part})),
                    )
            db.commit()
        ref = {"agent": "opencode", "kind": "id", "value": key}
        row = self.row(agent="opencode", agent_session=ref, agent_status="idle")
        self.assertEqual(row["title"], "Repair tests")
        self.assertEqual(row["source"], "last-final")
        self.assertEqual(row["summaryAt"], "2026-01-01T00:00:00Z")
        self.assertEqual(row["summary"], "Work completed.")
        self.assertNotRegex(
            json.dumps(row),
            "Earlier|User text|Other session|In progress|Private|" + key,
        )
        active = self.row(agent="opencode", agent_session=ref)
        self.assertEqual(active["summary"], "In progress")
        self.assertEqual(active["source"], "progress")
        self.assertEqual(active["summaryAt"], "2026-01-01T00:00:00Z")
        with closing(sqlite3.connect(folder / "opencode.db")) as db:
            for flag in ("ignored", "synthetic"):
                db.execute(
                    "update session_part set data=? where message_id=4 and type='text'",
                    (json.dumps({"text": "Do not reveal", flag: True}),),
                )
                db.commit()
                self.assertNotIn(
                    "summary", self.row(agent="opencode", agent_session=ref)
                )
            db.execute(
                "update session_part set data=? where message_id=4 and type='text'",
                (json.dumps({"text": "Old progress"}),),
            )
            db.execute(
                "insert into session_message values(6,?, 'user', 6, '{}')", (key,)
            )
            db.commit()
        self.assertNotIn("summary", self.row(agent="opencode", agent_session=ref))

    def test_database_missing_or_corrupt_leaves_herdr_states_intact(self):
        for missing in (True, False):
            if not missing:
                (self.root / "state_5.sqlite").write_bytes(b"corrupt")
            row = self.row()
            self.assertEqual(row["state"], "working")
            self.assertIn("target", row)
            self.assertNotIn("summary", row)
            self.assertFalse((self.root / "memories_1.sqlite").exists())


class SessionCommandTests(unittest.TestCase):
    def invoke(self, sessions, snapshot=None):
        fixtures = [
            (["herdr", "session", "list", "--json"], json.dumps({"sessions": sessions}))
        ]
        if snapshot is not None:
            fixtures.append(
                (["herdr", "--session", "default", "api", "snapshot"], snapshot)
            )
        fake = f"""
import subprocess
fixtures = iter({fixtures!r})
def run(args, **kwargs):
    expected, output = next(fixtures)
    assert args == expected and not kwargs.get('shell')
    assert kwargs['timeout'] > 0 and kwargs['stdin'] == subprocess.DEVNULL
    if output == 'timeout':
        raise subprocess.TimeoutExpired(args, 1, output='private command text')
    return subprocess.CompletedProcess(args, 0, output.encode())
subprocess.run = run
"""
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-"],
                input=fake.encode() + SCRIPT.read_bytes(),
                cwd=tmp,
                env={"HOME": tmp, "PATH": tmp, "USERPROFILE": tmp},
                timeout=10,
                capture_output=True,
                check=False,
            )
            self.assertEqual(list(Path(tmp).iterdir()), [])
        self.assertEqual(result.stderr, b"")
        return result.returncode, json.loads(result.stdout)

    def test_all_snapshot_wrappers(self):
        snapshot = {"agents": [{"pane_id": "wF:p3", "agent": "codex"}]}
        for payload in (
            snapshot,
            {"result": snapshot},
            {"snapshot": snapshot},
            {"result": {"snapshot": snapshot}},
        ):
            code, data = self.invoke(
                [{"name": "default", "running": True}], json.dumps(payload)
            )
            self.assertEqual(code, 0)
            self.assertEqual(data["agents"][0]["pane"], "wF:p3")

    def test_unavailable_or_ambiguous_session_never_requests_snapshot(self):
        running = {"name": "default", "running": True}
        for sessions in (
            [],
            [dict(running, name="other")],
            [dict(running, running=False)],
            [dict(running, running=1)],
            [running, dict(running, running=False)],
            [running, running],
        ):
            with self.subTest(sessions=sessions):
                self.assertEqual(
                    self.invoke(sessions), (1, {"error": "Herdr status unavailable"})
                )

    def test_failure_reports_no_herdr_output(self):
        for payload in ("timeout", "raw private output", '{"agents":{}}', "{} {}"):
            with self.subTest(payload=payload):
                self.assertEqual(
                    self.invoke([{"name": "default", "running": True}], payload),
                    (1, {"error": "Herdr status unavailable"}),
                )


if __name__ == "__main__":
    unittest.main()

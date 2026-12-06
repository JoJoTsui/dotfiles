"""The managed MiniMax Code reporter and the Herdr contract it keeps."""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
REPORTER = SOURCE / "dot_local/bin/executable_mcode-herdr-report"
HOOKS = SOURCE / "deployment/client-settings/minimax-hooks.json.tmpl"
SESSION = "0199abcd-1111-2222-3333-444455556666"
# The reporter waits this long before it reports a settled idle state.
IDLE_GRACE = 3.0


class FakeHerdr:
    """A Herdr socket that records the requests the reporter sends."""

    def __init__(self, path):
        self.path = str(path)
        self.requests = []
        self.running = True
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(self.path)
        self.server.listen(8)
        self.server.settimeout(0.2)
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        while self.running:
            try:
                connection, _ = self.server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with connection:
                connection.settimeout(0.5)
                data = b""
                try:
                    while not data.endswith(b"\n"):
                        chunk = connection.recv(65536)
                        if not chunk:
                            break
                        data += chunk
                except OSError:
                    pass
                for line in data.decode("utf-8", "replace").splitlines():
                    if not line.strip():
                        continue
                    request = json.loads(line)
                    self.requests.append(request)
                    reply = {"id": request.get("id"), "result": {"type": "ok"}}
                    try:
                        connection.sendall((json.dumps(reply) + "\n").encode())
                    except OSError:
                        pass

    def close(self):
        self.running = False
        self.server.close()
        self.thread.join(timeout=2)

    def methods(self):
        return [request["method"] for request in self.requests]

    def reports(self):
        return [request["params"] for request in self.requests
                if request["method"] == "pane.report_agent"]

    def states(self):
        return [params.get("state") for params in self.reports()]

    def clear(self):
        self.requests.clear()


@unittest.skipUnless(os.name == "posix", "the reporter speaks the Unix socket API")
class McodeHerdrReporterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-mcode-herdr-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.data = self.root / "hook-data"
        self.herdr = FakeHerdr(self.root / "herdr.sock")
        self.addCleanup(self.herdr.close)
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.root / "home"),
                    "MINIMAX_HOOKS_DATA": str(self.data), "HERDR_ENV": "1",
                    "HERDR_PANE_ID": "w1:p1", "HERDR_SOCKET_PATH": self.herdr.path}

    def hook(self, event, **payload):
        body = {"hook_event_name": event, "session_id": SESSION, **payload}
        started = time.monotonic()
        result = subprocess.run([sys.executable, str(REPORTER)], input=json.dumps(body),
                                text=True, capture_output=True, env=self.env, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        return time.monotonic() - started

    def settle(self):
        time.sleep(IDLE_GRACE + 0.6)

    def started(self):
        """A session that already settled, with the recorded requests cleared."""
        self.hook("SessionStart", source="startup")
        self.settle()
        self.assertEqual(self.herdr.states(), ["idle"])
        self.herdr.clear()

    def test_a_session_reports_idle_with_its_resume_command_once_it_settles(self):
        self.hook("SessionStart", source="startup")
        self.assertEqual(self.herdr.requests, [])
        self.settle()
        reports = self.herdr.reports()
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["state"], "idle")
        self.assertEqual(reports[0]["source"], "mcode")
        self.assertEqual(reports[0]["agent"], "mcode")
        self.assertEqual(reports[0]["pane_id"], "w1:p1")
        self.assertEqual(reports[0]["agent_session_id"], SESSION)
        self.assertEqual(reports[0]["resume_argv"], ["mcode", "--session", SESSION])

    def test_the_hook_returns_before_the_scheduled_report(self):
        elapsed = self.hook("SessionStart", source="startup")
        self.assertLess(elapsed, 1.5)
        self.assertEqual(self.herdr.requests, [])
        self.settle()
        self.assertEqual(self.herdr.states(), ["idle"])

    def test_a_state_is_reported_only_when_it_changes(self):
        self.started()
        self.hook("UserPromptSubmit")
        for _ in range(3):
            self.hook("PreToolUse", tool_name="bash")
            self.hook("PostToolUse", tool_name="bash")
        self.assertEqual(self.herdr.states(), ["working"])

    def test_a_queued_turn_keeps_the_session_working(self):
        self.started()
        self.hook("UserPromptSubmit")
        self.hook("Stop")
        time.sleep(0.3)
        self.hook("UserPromptSubmit")
        self.settle()
        self.assertEqual(self.herdr.states(), ["working"])

    def test_a_settled_turn_reports_idle(self):
        self.started()
        self.hook("UserPromptSubmit")
        self.hook("Stop")
        self.settle()
        self.assertEqual(self.herdr.states(), ["working", "idle"])

    def test_a_running_subagent_keeps_the_session_working(self):
        self.started()
        self.hook("SubagentStart", agent_type="explore")
        self.hook("Stop")
        self.settle()
        self.assertEqual(self.herdr.states(), ["working"])
        self.hook("SubagentStop", agent_type="explore")
        self.settle()
        self.assertEqual(self.herdr.states(), ["working", "idle"])

    def test_a_permission_request_reports_blocked_with_its_tool(self):
        self.started()
        self.hook("PermissionRequest", tool_name="bash")
        self.hook("PreToolUse", tool_name="bash")
        self.assertEqual(self.herdr.states(), ["blocked", "working"])
        self.assertEqual(self.herdr.reports()[0]["message"], "bash needs approval")

    def test_a_logout_releases_the_pane_and_a_replaced_session_does_not(self):
        self.started()
        self.hook("SessionEnd", reason="clear")
        self.assertEqual(self.herdr.requests, [])
        self.hook("SessionEnd", reason="logout")
        self.assertEqual(self.herdr.methods(), ["pane.release_agent"])
        self.assertEqual(self.herdr.requests[0]["params"]["source"], "mcode")

    def test_an_unsafe_session_id_never_becomes_a_resume_command(self):
        self.hook("SessionStart", source="startup", session_id="bad id; rm -rf /")
        self.settle()
        report = self.herdr.reports()[0]
        self.assertNotIn("resume_argv", report)
        self.assertNotIn("agent_session_id", report)

    def test_outside_a_herdr_pane_nothing_reaches_herdr(self):
        environment = dict(self.env, HOME=str(self.root / "empty-home"))
        environment.pop("HERDR_PANE_ID")
        environment.pop("HERDR_SOCKET_PATH")
        result = subprocess.run([sys.executable, str(REPORTER)], text=True,
                                capture_output=True, timeout=15, env=environment,
                                input=json.dumps({"hook_event_name": "UserPromptSubmit"}))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(self.herdr.requests, [])

    def test_the_hook_configuration_covers_the_events_the_reporter_handles(self):
        def managed_path(expression):
            return ('"/managed/mcode-permission-record"'
                    if "mcode-permission-record" in expression.group(0)
                    else '"/managed/mcode-herdr-report"')

        rendered = re.sub(r"\{\{[^}]*\}\}", managed_path,
                          HOOKS.read_text(encoding="utf-8"))
        configuration = json.loads(rendered)
        self.assertTrue(configuration["enabled"])
        reporter_events = {
            "SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop",
            "PermissionRequest", "SessionEnd", "SubagentStart", "SubagentStop"}
        recorder_events = {"PermissionRequest", "PostToolUse", "Stop", "SessionEnd"}
        self.assertEqual(set(configuration["hooks"]), reporter_events)
        commands = {}
        for event, groups in configuration["hooks"].items():
            for group in groups:
                for handler in group["hooks"]:
                    self.assertEqual(handler["type"], "command", event)
                    self.assertEqual(handler["timeout"], 5, event)
                    commands.setdefault(event, []).append(handler["command"])
        for event in reporter_events:
            self.assertEqual(commands[event].count("/managed/mcode-herdr-report"), 1, event)
        for event in recorder_events:
            self.assertEqual(commands[event].count("/managed/mcode-permission-record"), 1, event)
            self.assertEqual(len(commands[event]), 2, event)
        self.assertEqual(commands["PreToolUse"], ["/managed/mcode-herdr-report"])
        self.assertNotIn("/managed/mcode-permission-record", commands["PreToolUse"])


if __name__ == "__main__":
    unittest.main()

"""The managed Codex resume command, without a real Codex or a real gateway.

The command under test is the public seam: it hands an argv and an
environment to ``codex``. A fake ``codex`` records both, so the tests assert
what the next process sees rather than how the wrapper is written.
"""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

try:
    from . import codex_resume_runtime
except ImportError:  # pragma: no cover - direct module execution
    import codex_resume_runtime

try:
    import tomllib
    HAS_TOMLLIB = True
except ModuleNotFoundError:  # pragma: no cover - the command needs 3.11 or newer
    HAS_TOMLLIB = False

SOURCE = Path(__file__).resolve().parents[1]
COMMAND = SOURCE / "dot_local/bin/executable_dotfiles-codex-resume"

FAKE_CODEX = '''#!/usr/bin/env python3
"""A fake Codex CLI that records the argv and environment it was given."""
import json
import os
import pathlib
import sys

if "--version" in sys.argv[1:]:
    # The command reads the version before it resumes anything. A version
    # query is not a resume, so it is not recorded.
    print("codex-cli " + os.environ.get("FAKE_CODEX_VERSION", "0.169.0"))
    raise SystemExit(0)

if sys.argv[1:2] == ["app-server"]:
    # A canned app-server for the cross-profile fork: it answers the RPCs
    # the command sends from the configuration the test wrote, records
    # every message, and persists a fork rollout the way the real server
    # does, so the command verification reads the same record it reads
    # from Codex.
    config_path = os.environ.get("FAKE_RPC_CONFIG", "")
    config = {}
    if config_path and pathlib.Path(config_path).exists():
        config = json.loads(pathlib.Path(config_path).read_text())
    messages = []
    fork_roots = {}
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except ValueError:
            continue
        messages.append(request)
        extra_lines = []
        method = request.get("method")
        request_id = request.get("id")
        params = request.get("params") or {}
        response = None
        if method == "initialize":
            response = {"jsonrpc": "2.0", "id": request_id, "result": {"userAgent": "fake-codex"}}
        elif method == "thread/read":
            roots = fork_roots.get(params.get("threadId"), [])
            response = {"jsonrpc": "2.0", "id": request_id, "result": {"thread": {"id": params.get("threadId"), "runtimeWorkspaceRoots": roots}, "runtimeWorkspaceRoots": roots}}
        elif method == "thread/goal/get":
            goal = (config.get("goals") or {}).get(params.get("threadId"))
            response = {"jsonrpc": "2.0", "id": request_id, "result": {"goal": goal}}
        elif method == "thread/resume":
            response = {"jsonrpc": "2.0", "id": request_id, "result": {"thread": {"id": params.get("threadId")}, "modelProvider": config.get("resume_provider", "magpie"), "model": config.get("resume_model", "gpt-6.1-terra")}}
        elif method == "thread/compact/start":
            if config.get("compact_error"):
                response = {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32600, "message": config["compact_error"]}}
            elif config.get("compact_mode") == "silent":
                response = {"jsonrpc": "2.0", "id": request_id, "result": {}}
            elif config.get("compact_mode") == "turn_failed":
                response = {"jsonrpc": "2.0", "id": request_id, "result": {}}
                extra_lines.append({"jsonrpc": "2.0", "method": "item/completed", "params": {"threadId": params.get("threadId"), "turnId": "compact-turn", "item": {"type": "contextCompaction", "id": "cmp_synthetic"}}})
                extra_lines.append({"jsonrpc": "2.0", "method": "turn/completed", "params": {"threadId": params.get("threadId"), "turnId": "compact-turn", "turn": {"id": "compact-turn", "status": "failed", "error": {"message": "synthetic compact turn failure"}}}})
            elif config.get("compact_mode") == "early_turn":
                response = {"jsonrpc": "2.0", "id": request_id, "result": {}}
                extra_lines.append({"jsonrpc": "2.0", "method": "turn/completed", "params": {"threadId": params.get("threadId"), "turnId": "compact-turn", "turn": {"id": "compact-turn", "status": "completed"}}})
                extra_lines.append({"jsonrpc": "2.0", "method": "item/completed", "params": {"threadId": params.get("threadId"), "turnId": "compact-turn", "item": {"type": "contextCompaction", "id": "cmp_synthetic"}}})
            elif config.get("compact_mode") == "wrong_turn":
                response = {"jsonrpc": "2.0", "id": request_id, "result": {}}
                extra_lines.append({"jsonrpc": "2.0", "method": "item/completed", "params": {"threadId": params.get("threadId"), "turnId": "compact-turn", "item": {"type": "contextCompaction", "id": "cmp_synthetic"}}})
                extra_lines.append({"jsonrpc": "2.0", "method": "turn/completed", "params": {"threadId": params.get("threadId"), "turnId": "other-turn", "turn": {"id": "other-turn", "status": "completed"}}})
            else:
                response = {"jsonrpc": "2.0", "id": request_id, "result": {}}
                extra_lines.append({"jsonrpc": "2.0", "method": "item/completed", "params": {"threadId": params.get("threadId"), "turnId": "compact-turn", "item": {"type": "contextCompaction", "id": "cmp_synthetic"}}})
                extra_lines.append({"jsonrpc": "2.0", "method": "turn/completed", "params": {"threadId": params.get("threadId"), "turnId": "compact-turn", "turn": {"id": "compact-turn", "status": "completed"}}})
        elif method == "thread/fork":
            if config.get("fork_error"):
                response = {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32600, "message": config["fork_error"]}}
            else:
                if params.get("modelProvider") == "magpie" and "temp_fork_id" in config:
                    fork_id = config["temp_fork_id"]
                elif params.get("modelProvider") == "magpie" and config.get("expect_temp_fork"):
                    # Older fixtures name only the final fork; the
                    # temporary fork id is derived so the two never alias.
                    base_id = config["fork_id"]
                    fork_id = base_id[:-1] + ("f" if base_id[-1] != "f" else "e")
                else:
                    fork_id = config["fork_id"]
                home = pathlib.Path(os.environ.get("CODEX_HOME") or (pathlib.Path.home() / ".codex"))
                sessions = home / "sessions" / "2026" / "01" / "01"
                sessions.mkdir(parents=True, exist_ok=True)
                meta = {"timestamp": "2026-01-01T00:00:00Z", "type": "session_meta", "payload": {"id": fork_id, "model_provider": config.get("fork_provider", params.get("modelProvider")), "cwd": params.get("cwd")}}
                (sessions / ("rollout-2026-01-01T00-00-00-" + fork_id + ".jsonl")).write_text(json.dumps(meta) + "\\n")
                roots = config.get("fork_roots", params.get("runtimeWorkspaceRoots") or [])
                fork_roots[fork_id] = roots
                response = {"jsonrpc": "2.0", "id": request_id, "result": {"thread": {"id": fork_id, "cwd": params.get("cwd"), "runtimeWorkspaceRoots": roots}, "modelProvider": config.get("fork_provider", params.get("modelProvider")), "model": config.get("fork_model", params.get("model")), "cwd": config.get("fork_cwd", params.get("cwd")), "runtimeWorkspaceRoots": roots}}
        elif method == "thread/goal/set":
            response = {"jsonrpc": "2.0", "id": request_id, "result": {"goal": {"threadId": params.get("threadId"), "objective": params.get("objective"), "status": params.get("status")}}}
        elif method == "thread/delete":
            response = {"jsonrpc": "2.0", "id": request_id, "result": {}}
        elif request_id is not None:
            response = {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "fake codex: method not canned"}}
        if response is not None:
            print(json.dumps(response), flush=True)
            for extra in extra_lines:
                print(json.dumps(extra), flush=True)
    rpc_record = os.environ.get("FAKE_RPC_RECORD", "")
    if rpc_record:
        pathlib.Path(rpc_record).write_text(json.dumps({"argv": sys.argv[1:], "messages": messages}, indent=2))
    raise SystemExit(0)

record = pathlib.Path(os.environ["FAKE_CODEX_RECORD"])
payload = {
    "argv": sys.argv[1:],
    "env": {
        key: value
        for key, value in os.environ.items()
        if key.startswith("DOTFILES_CODEX_RESUME_") or key == "CODEX_HOME"
    },
}
record.write_text(json.dumps(payload, indent=2))
'''

MAGPIE_TOKEN = "placeholder-gateway-token"

PROFILE = """model_provider = "magpie"
model = "magpie/conductor"
model_catalog_json = "magpie-models.json"

[model_providers.magpie]
name = "magpie"
base_url = "http://127.0.0.1:39411/v1"
wire_api = "responses"
experimental_bearer_token = "{token}"
http_headers = {{ "x-openai-actor-authorization" = "magpie" }}
"""


@unittest.skipUnless(
    HAS_TOMLLIB,
    "the command needs a python3 with the standard-library tomllib module "
    "(Python 3.11 or newer)",
)
class CodexResumeCommandTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-codex-resume-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "home"
        self.codex_home = self.home / ".codex"
        self.codex_home.mkdir(parents=True)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.record = self.root / "codex-record.json"
        fake = self.bin / "codex"
        fake.write_text(FAKE_CODEX)
        fake.chmod(0o755)
        # The command resolves its interpreter the way the deployment does:
        # the first python3 on PATH. The interpreter of this run stands in
        # for the managed one, so the resolution is exercised the way a
        # device exercises it.
        (self.bin / "python3").symlink_to(sys.executable)
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "FAKE_CODEX_RECORD": str(self.record),
            "FAKE_RPC_RECORD": str(self.root / "rpc-record.json"),
            "CODEX_HOME": str(self.codex_home),
        }

    def write_profile(self, token=MAGPIE_TOKEN):
        (self.codex_home / "magpie.config.toml").write_text(PROFILE.format(token=token))

    def write_thread_state(self, threads, name="state_5.sqlite"):
        """Codex's own thread state, the way the command reads it.

        The table carries the directory each thread recorded, which is the
        directory Codex's picker offers first when a resume starts somewhere
        else.
        """
        database = self.codex_home / name
        connection = sqlite3.connect(database)
        try:
            connection.execute(
                "create table threads (id text primary key, cwd text not null)"
            )
            connection.executemany(
                "insert into threads (id, cwd) values (?, ?)", list(threads)
            )
            connection.commit()
        finally:
            connection.close()
        return database

    def write_base_config(self, text):
        (self.codex_home / "config.toml").write_text(text)

    def run_command(self, *args):
        return subprocess.run(
            [str(COMMAND), *args],
            env=self.env,
            capture_output=True,
            text=True,
        )

    def recorded(self):
        self.assertTrue(self.record.exists(), "the fake codex was never run")
        return json.loads(self.record.read_text())

    def overrides(self, payload=None):
        payload = payload or self.recorded()
        argv = payload["argv"]
        values = []
        for index, item in enumerate(argv):
            if item == "-c" or item == "--config":
                values.append(argv[index + 1])
            elif item.startswith("--config="):
                values.append(item.split("=", 1)[1])
        return values

    def test_resume_covers_every_directory_and_non_interactive_threads(self):
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.recorded()["argv"]
        self.assertEqual(argv[:3], ["resume", "--all", "--include-non-interactive"])

    def test_resume_passes_a_session_id_a_last_flag_and_a_prompt(self):
        result = self.run_command("0199abcd-session", "--last", "continue please")
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.recorded()["argv"]
        self.assertIn("0199abcd-session", argv)
        self.assertIn("--last", argv)
        self.assertIn("continue please", argv)

    def test_a_model_override_is_refused(self):
        result = self.run_command("-m", "gpt-6.1-sol")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists(), "the forbidden run reached codex")
        self.assertIn("saved model", result.stderr)

    def test_a_provider_override_is_refused(self):
        result = self.run_command("--model-provider", "magpie")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists(), "the forbidden run reached codex")
        self.assertIn("saved provider", result.stderr)

    def test_a_config_model_override_is_refused(self):
        result = self.run_command("-c", "model=gpt-6.1-sol")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists(), "the forbidden run reached codex")
        self.assertIn("saved model", result.stderr)

    def test_a_config_provider_override_is_refused(self):
        result = self.run_command("-c", "model_provider=magpie")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists(), "the forbidden run reached codex")
        self.assertIn("saved provider", result.stderr)

    def test_a_config_effort_override_is_refused(self):
        result = self.run_command("-c", "model_reasoning_effort=high")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists(), "the forbidden run reached codex")
        self.assertIn("saved reasoning effort", result.stderr)

    def test_a_spaced_config_override_is_refused(self):
        # Codex trims the key of an override before it applies it, so the
        # spaced form selects the very same setting.
        for override, phrase in (
            (' model = "gpt-6.1-sol"', "saved model"),
            ('\tmodel_provider\t= "magpie"', "saved provider"),
            (' model_reasoning_effort = "high" ', "saved reasoning effort"),
        ):
            with self.subTest(override=override):
                result = self.run_command("-c", override)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.record.exists(), "the forbidden run reached codex")
                self.assertIn(phrase, result.stderr)

    def test_a_magpie_provider_override_is_refused(self):
        # The command owns model_providers.magpie: it derives it from
        # Magpie's profile and attaches the gateway credential to it. An
        # override of that table is not a harmless preference: it would
        # reroute the thread away from its saved provider, and the
        # credential travels with the provider. The definitions the command
        # appends come after the user's overrides, so such an override would
        # be overwritten in silence.
        for override in (
            "model_providers.magpie.base_url=http://127.0.0.1:1/v1",
            "model_providers.magpie.wire_api=chat",
            "model_providers.magpie.env_key=OTHER_TOKEN",
        ):
            with self.subTest(override=override):
                result = self.run_command("-c", override)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse(self.record.exists(), "the forbidden run reached codex")
                self.assertIn("model_providers.magpie", result.stderr)
                self.assertIn("saved provider", result.stderr)

    def test_a_spaced_magpie_provider_override_is_refused(self):
        # Codex trims the key of an override before it applies it, so the
        # spaced form selects the very same provider definition.
        for override in (
            ' model_providers.magpie.base_url = "http://127.0.0.1:1/v1"',
            '\tmodel_providers.magpie.wire_api\t= "chat"',
        ):
            with self.subTest(override=override):
                result = self.run_command("-c", override)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse(self.record.exists(), "the forbidden run reached codex")
                self.assertIn("model_providers.magpie", result.stderr)
                self.assertIn("saved provider", result.stderr)

    def test_another_provider_override_still_reaches_codex(self):
        # A provider the command does not generate is the user's own
        # business and keeps working.
        result = self.run_command("-c", "model_providers.other.base_url=http://127.0.0.1:9/v1")
        self.assertEqual(result.returncode, 0, result.stderr)
        values = self.overrides()
        self.assertIn("model_providers.other.base_url=http://127.0.0.1:9/v1", values)

    def test_the_usage_describes_the_rule_of_last(self):
        # Codex reads the positionals itself: without --last the first
        # positional is the session id and the second is the prompt; with
        # --last the first positional is the prompt of the most recent
        # thread.
        result = self.run_command("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--last", result.stdout)
        self.assertIn("prompt", result.stdout)
        self.assertIn("drop --last", result.stdout)

    def test_last_with_a_session_id_is_refused(self):
        # With --last and no prompt, codex resume reads the session id as
        # the prompt of the most recent thread. Passing it through would
        # type the id as a prompt, silently.
        result = self.run_command("--last", "01a1eff0-1111-2222-3333-444455556666")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse(self.record.exists(), "the forbidden run reached codex")
        self.assertIn("drop --last to resume that thread", result.stderr)

    def test_last_with_an_ordinary_prompt_keeps_working(self):
        result = self.run_command("--last", "continue please")
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.recorded()["argv"]
        self.assertIn("--last", argv)
        self.assertIn("continue please", argv)

    def test_a_session_id_without_last_keeps_working(self):
        result = self.run_command("01a1eff0-1111-2222-3333-444455556666")
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.recorded()["argv"]
        self.assertIn("01a1eff0-1111-2222-3333-444455556666", argv)
        self.assertNotIn("--last", argv)

    def test_an_old_codex_is_refused(self):
        self.env["FAKE_CODEX_VERSION"] = "0.168.0"
        result = self.run_command()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists(), "the forbidden run reached codex")
        self.assertIn("0.168.0", result.stderr)
        self.assertIn("0.169.0", result.stderr)

    def test_the_pinned_codex_is_accepted(self):
        self.env["FAKE_CODEX_VERSION"] = "0.169.0"
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.record.exists())

    def test_a_profile_override_is_refused(self):
        result = self.run_command("-p", "magpie")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists(), "the forbidden run reached codex")
        self.assertIn("per-thread", result.stderr)

    def test_the_provider_layer_selects_no_model_no_provider_and_no_effort(self):
        self.write_profile()
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        values = self.overrides()
        self.assertTrue(values, "no provider definition reached codex")
        selected = [value for value in values if value.split("=", 1)[0] in {
            "model", "model_provider", "model_reasoning_effort",
        }]
        self.assertEqual(selected, [], "the layer selected a model, a provider, or an effort")
        self.assertIn('model_providers.magpie.base_url="http://127.0.0.1:39411/v1"', values)
        self.assertIn('model_providers.magpie.wire_api="responses"', values)

    def test_the_credential_reaches_the_child_through_the_environment_only(self):
        self.write_profile()
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = self.recorded()
        argv = " ".join(payload["argv"])
        self.assertNotIn(MAGPIE_TOKEN, argv, "the credential entered argv")
        values = self.overrides(payload)
        self.assertNotIn(
            "model_providers.magpie.experimental_bearer_token=" + MAGPIE_TOKEN,
            values,
            "the credential entered a configuration override",
        )
        self.assertEqual(payload["env"]["DOTFILES_CODEX_RESUME_MAGPIE_TOKEN"], MAGPIE_TOKEN)
        self.assertTrue(
            any(value.startswith("model_providers.magpie.env_key=") for value in values),
            "the provider does not read the credential from the environment",
        )

    def test_the_device_provider_definition_wins_over_the_magpie_profile(self):
        self.write_profile()
        self.write_base_config(
            '[model_providers.magpie]\nname = "device magpie"\n'
            'base_url = "http://127.0.0.1:39555/v1"\nwire_api = "responses"\n'
        )
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        values = self.overrides()
        self.assertEqual(values, [], "the device's own definition was overridden")
        self.assertIn("device", result.stderr)

    def test_a_missing_magpie_profile_degrades_to_a_plain_resume(self):
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.recorded()["argv"]
        self.assertEqual(argv[:3], ["resume", "--all", "--include-non-interactive"])
        self.assertEqual(self.overrides(), [])
        self.assertIn("magpie.config.toml", result.stderr)

    def test_a_linked_magpie_profile_is_refused(self):
        # The deployment's Codex boundary refuses an aliased path; the resume
        # command reads the same path and degrades instead of reading through
        # the link.
        outside = self.root / "outside-magpie.config.toml"
        outside.write_text(PROFILE.format(token=MAGPIE_TOKEN))
        link = self.codex_home / "magpie.config.toml"
        try:
            link.symlink_to(outside)
        except OSError:
            self.skipTest("the host does not allow a symlink")
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.overrides(), [], "the linked profile was read through the link")
        self.assertIn("symlink", result.stderr)

    def test_a_linked_base_configuration_is_refused(self):
        outside = self.root / "outside-config.toml"
        outside.write_text('[model_providers.other]\nname = "other"\nbase_url = "http://127.0.0.1:39666/v1"\n')
        link = self.codex_home / "config.toml"
        try:
            link.symlink_to(outside)
        except OSError:
            self.skipTest("the host does not allow a symlink")
        self.write_profile()
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.overrides(), [], "the linked configuration was read through the link")
        self.assertIn("symlink", result.stderr)

    def test_the_thread_directory_is_pinned_when_the_caller_names_none(self):
        # Codex asks which directory a resumed thread should use when that
        # directory differs from the current one, and its picker waits for an
        # answer. A restore that runs headless cannot answer it.
        directory = self.root / "thread-directory"
        directory.mkdir()
        session = "0199abcd-1111-2222-3333-444455556666"
        self.write_thread_state([(session, str(directory))])
        result = self.run_command(session)
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.recorded()["argv"]
        self.assertIn("--cd", argv)
        self.assertEqual(argv[argv.index("--cd") + 1], str(directory))
        self.assertIn(str(directory), result.stderr)

    def test_a_named_directory_wins_over_the_thread_directory(self):
        directory = self.root / "thread-directory"
        directory.mkdir()
        chosen = self.root / "chosen-directory"
        chosen.mkdir()
        session = "0199abcd-1111-2222-3333-444455556666"
        self.write_thread_state([(session, str(directory))])
        result = self.run_command(session, "--cd", str(chosen))
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.recorded()["argv"]
        self.assertEqual(argv[argv.index("--cd") + 1], str(chosen))

    def test_idle_herdr_resume_reports_only_a_known_thread_in_its_terminal(self):
        session = "0199abcd-1111-2222-3333-444455556666"
        self.write_thread_state([(session, str(self.root))])
        report = self.root / "report"
        herdr = self.bin / "herdr"
        herdr.write_text('#!/bin/sh\nif [ "$1" = agent ]; then\n'
                         '  if [ ! -f "$REPORT.probed" ]; then touch "$REPORT.probed"; exit 1; fi\n'
                         '  echo \'{"result":{"agent":{"agent":"codex"}}}\'\n'
                         'else\n  test -f "$REPORT.probed" || exit 1\n'
                         '  printf "%s\\n" "$@" > "$REPORT"\nfi\n')
        herdr.chmod(0o755)
        # A real TUI stays open while Herdr detects its foreground process.
        (self.bin / "codex").write_text(FAKE_CODEX + """
import time
if os.environ["KNOWN_THREAD"] in sys.argv:
    deadline = time.monotonic() + 6
    while not pathlib.Path(os.environ["REPORT"]).exists() and time.monotonic() < deadline:
        time.sleep(0.05)
""")
        env = dict(self.env, REPORT=str(report), KNOWN_THREAD=session, HERDR_ENV="1", HERDR_PANE_ID="wA:p2",
                   HERDR_SOCKET_PATH="/test/socket", PROXY="http://localhost:1")
        master, terminal = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, terminal)
        for thread in ("0199abcd-0000-0000-0000-000000000000", session):
            subprocess.run([COMMAND, "--cd", str(self.root), thread], env=env, check=True,
                           stdin=terminal, stdout=terminal, stderr=subprocess.PIPE)
            self.assertEqual(report.exists(), thread == session)
        args = report.read_text().splitlines()
        self.assertTrue(args[args.index("--seq") + 1].isdigit())
        self.assertEqual(args, ["pane", "report-agent-session", "wA:p2", "--source", "herdr:codex",
                                "--agent", "codex", "--seq", args[8], "--agent-session-id", session,
                                "--session-start-source", "resume", "--", "codex-herdr",
                                "--with-proxy", "resume", session])

    def test_an_unknown_thread_leaves_the_resume_plain(self):
        session = "0199abcd-1111-2222-3333-444455556666"
        self.write_thread_state([(session, "/a/directory/that/is/there")])
        result = self.run_command("0199abcd-0000-0000-0000-000000000000")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("--cd", self.recorded()["argv"])

    def test_a_thread_directory_that_is_gone_leaves_the_resume_plain(self):
        session = "0199abcd-1111-2222-3333-444455556666"
        self.write_thread_state([(session, str(self.root / "gone"))])
        result = self.run_command(session)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("--cd", self.recorded()["argv"])

    def test_a_linked_thread_state_is_not_read_through(self):
        # The deployment's Codex boundary refuses an aliased path, and the
        # resume command reads the same path the same way.
        outside = self.root / "outside-state.sqlite"
        connection = sqlite3.connect(outside)
        try:
            connection.execute(
                "create table threads (id text primary key, cwd text not null)"
            )
            connection.execute(
                "insert into threads (id, cwd) values (?, ?)",
                ("0199abcd-1111-2222-3333-444455556666", "/a/directory/that/is/there"),
            )
            connection.commit()
        finally:
            connection.close()
        link = self.codex_home / "state_5.sqlite"
        try:
            link.symlink_to(outside)
        except OSError:
            self.skipTest("the host does not allow a symlink")
        result = self.run_command("0199abcd-1111-2222-3333-444455556666")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("--cd", self.recorded()["argv"])

    def test_the_command_changes_no_file_in_the_codex_home(self):
        self.write_profile()
        self.write_base_config(
            '[model_providers.other]\nname = "other"\nbase_url = "http://127.0.0.1:39666/v1"\n'
        )
        before = {
            path.name: path.read_bytes()
            for path in sorted(self.codex_home.iterdir())
        }
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        after = {
            path.name: path.read_bytes()
            for path in sorted(self.codex_home.iterdir())
        }
        self.assertEqual(before, after)

    def test_a_credential_is_never_expanded_by_the_shell(self):
        token = "$(touch %s/pwned) `id`" % self.root
        self.write_profile(token=token)
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = self.recorded()
        self.assertEqual(payload["env"]["DOTFILES_CODEX_RESUME_MAGPIE_TOKEN"], token)
        self.assertFalse((self.root / "pwned").exists(), "the shell expanded the credential")

    def test_a_magpie_profile_without_a_usable_provider_degrades_to_a_plain_resume(self):
        (self.codex_home / "magpie.config.toml").write_text(
            'model_provider = "magpie"\n\n[model_providers.magpie]\nbase_url = "http://127.0.0.1:39411/v1"\n'
        )
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.overrides(), [])
        self.assertIn("magpie.config.toml", result.stderr)

    def test_a_credential_header_reaches_the_child_through_the_environment(self):
        (self.codex_home / "magpie.config.toml").write_text(
            'model_provider = "magpie"\n\n'
            "[model_providers.magpie]\n"
            'name = "magpie"\n'
            'base_url = "http://127.0.0.1:39411/v1"\n'
            'wire_api = "responses"\n'
            'http_headers = { "Authorization" = "placeholder-header-token" }\n'
        )
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = self.recorded()
        self.assertNotIn("placeholder-header-token", " ".join(payload["argv"]))
        values = self.overrides(payload)
        self.assertTrue(
            any(value.startswith("model_providers.magpie.env_http_headers.Authorization=") for value in values),
            "the credential header did not move to the environment",
        )
        self.assertTrue(
            any(name.endswith("AUTHORIZATION") for name in payload["env"]),
            "the credential header did not reach the environment",
        )

    def test_a_python_without_tomllib_is_refused(self):
        # The provider definition is parsed with the standard library or not
        # at all: a guessed TOML would reroute the resumed thread through a
        # provider nobody verified, so the command refuses instead.
        bad = self.root / "bad-bin"
        bad.mkdir()
        python3 = bad / "python3"
        python3.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        python3.chmod(0o755)
        codex = bad / "codex"
        codex.write_text(FAKE_CODEX)
        codex.chmod(0o755)
        environment = dict(self.env)
        environment["PATH"] = f"{bad}:/usr/bin:/bin"
        # No other candidate may carry a tomllib: the command resolves
        # $MAGPIE_PYTHON, $DOTFILES_COMMON_BIN/python3, $PIXI_HOME/bin/python3,
        # and then python3 on PATH.
        environment["MAGPIE_PYTHON"] = str(bad / "python3")
        environment["DOTFILES_COMMON_BIN"] = str(self.root / "no-common")
        environment["PIXI_HOME"] = str(self.root / "no-pixi")

        result = subprocess.run([str(COMMAND)], env=environment,
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("tomllib", result.stderr)
        self.assertFalse(self.record.exists(), "the refused run reached codex")

    def write_rollout(self, session_id, provider, cwd, model="", effort="", goal=None, roots=None):
        sessions = self.codex_home / "sessions" / "2026" / "01" / "01"
        sessions.mkdir(parents=True, exist_ok=True)
        lines = [
            {
                "timestamp": "2026-01-01T00:00:00Z",
                "type": "session_meta",
                "payload": {
                    "id": session_id,
                    "model_provider": provider,
                    "cwd": cwd,
                },
            }
        ]
        recorded_roots = roots if roots is not None else [cwd]
        if model or effort:
            lines.append(
                {
                    "timestamp": "2026-01-01T00:01:00Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "thread_settings_applied",
                        "thread_id": session_id,
                        "thread_settings": {
                            "model": model,
                            "reasoning_effort": effort,
                            "runtime_workspace_roots": recorded_roots,
                        },
                    },
                }
            )
        lines.append(
            {
                "timestamp": "2026-01-01T00:01:30Z",
                "type": "turn_context",
                "payload": {
                    "type": "turn_context",
                    "thread_id": session_id,
                    "cwd": cwd,
                    "workspace_roots": recorded_roots,
                },
            }
        )
        if goal is not None:
            lines.append(
                {
                    "timestamp": "2026-01-01T00:02:00Z",
                    "type": "event_msg",
                    "payload": {"type": "thread_goal_updated", "threadId": session_id, "goal": goal},
                }
            )
        path = sessions / ("rollout-2026-01-01T00-00-00-" + session_id + ".jsonl")
        path.write_text("".join(json.dumps(entry) + "\n" for entry in lines))
        return path

    def write_rpc_config(self, config):
        path = self.root / "rpc-config.json"
        path.write_text(json.dumps(config))
        self.env["FAKE_RPC_CONFIG"] = str(path)
        return path

    def rpc_recorded(self):
        record = self.root / "rpc-record.json"
        self.assertTrue(record.exists(), "the fake app-server was never run")
        return json.loads(record.read_text())

    def rpc_params(self, method):
        record = self.rpc_recorded()
        found = [item.get("params") or {} for item in record["messages"] if item.get("method") == method]
        self.assertTrue(found, "the fake app-server never saw %s" % method)
        return found

    def test_cross_to_magpie_forks_and_restores_a_usage_limited_goal(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-000000000001"
        fork = "0199abcd-0000-4000-8000-000000000002"
        work = self.root / "work"
        work.mkdir()
        goal = {"objective": "synthetic cross goal objective", "status": "usageLimited", "threadId": source}
        other = self.root / "other-root"
        other.mkdir()
        self.write_rollout(source, "openai", str(work), model="gpt-6.1-astra", effort="low", goal=goal, roots=[str(work), str(other)])
        self.write_rpc_config({"fork_id": fork, "goals": {source: goal}})
        result = self.run_command("--to", "magpie", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        fork_params = self.rpc_params("thread/fork")[-1]
        self.assertEqual(fork_params["threadId"], source)
        self.assertEqual(fork_params["modelProvider"], "magpie")
        self.assertEqual(fork_params["model"], "magpie/conductor")
        self.assertEqual(fork_params["cwd"], str(work))
        self.assertEqual(fork_params["runtimeWorkspaceRoots"], [str(work), str(other)])
        self.assertTrue(fork_params["deferGoalContinuation"])
        set_params = self.rpc_params("thread/goal/set")[-1]
        self.assertEqual(set_params["threadId"], fork)
        self.assertEqual(set_params["objective"], "synthetic cross goal objective")
        self.assertEqual(set_params["status"], "active")
        self.assertEqual(set_params["origin"], "user")
        payload = self.recorded()
        argv = payload["argv"]
        self.assertIn(fork, argv)
        self.assertEqual(argv[argv.index("--cd") + 1], str(work))
        values = self.overrides(payload)
        self.assertIn('model_provider="magpie"', values)
        self.assertIn('model="magpie/conductor"', values)
        self.assertTrue(any(value.startswith("model_providers.magpie.base_url=") for value in values))
        self.assertIn("forked %s -> %s (magpie)" % (source, fork), result.stderr)
        self.assertIn("goal restored", result.stderr)
        # The credential travels in the environment of both children and in
        # no argv or RPC message the command sent.
        self.assertNotIn(MAGPIE_TOKEN, " ".join(argv))
        self.assertNotIn(MAGPIE_TOKEN, (self.root / "rpc-record.json").read_text())
        self.assertEqual(payload["env"]["DOTFILES_CODEX_RESUME_MAGPIE_TOKEN"], MAGPIE_TOKEN)

    def test_cross_to_plain_forks_back_to_the_base_provider(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-000000000011"
        fork = "0199abcd-0000-4000-8000-000000000012"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "magpie", str(work), model="openai/gpt-6.3-astra", effort="low")
        self.write_rpc_config({"fork_id": fork, "expect_temp_fork": True, "goals": {}})
        result = self.run_command("--to", "plain", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        fork_params = self.rpc_params("thread/fork")[-1]
        self.assertEqual(fork_params["modelProvider"], "openai")
        self.assertEqual(fork_params["model"], "gpt-6.3-astra")
        # The fork server carries the Magpie definitions for the
        # compaction phase; the resumed session still carries the
        # neutral definitions layer.
        self.assertIn("model_providers.magpie", " ".join(self.rpc_recorded()["argv"]))
        values = self.overrides()
        self.assertIn('model_provider="openai"', values)
        self.assertIn('model="gpt-6.3-astra"', values)
        self.assertIn('model_reasoning_effort="low"', values)
        self.assertTrue(any(value.startswith("model_providers.magpie.base_url=") for value in values))

    def test_cross_to_the_saved_provider_delegates_without_a_fork(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-000000000021"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "magpie", str(work), model="magpie/conductor", effort="high")
        result = self.run_command("--to", "magpie", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / "rpc-record.json").exists(), "a same-provider cross resume forked")
        argv = self.recorded()["argv"]
        self.assertIn(source, argv)
        selected = [value for value in self.overrides() if value.startswith("model_provider=")]
        self.assertEqual(selected, [], "the delegated resume selected a provider")
        self.assertIn("already runs on magpie", result.stderr)

    def test_cross_to_without_a_session_id_is_refused(self):
        result = self.run_command("--to", "magpie")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists(), "the refused run reached codex")
        self.assertIn("session id", result.stderr)

    def test_cross_to_with_last_is_refused(self):
        result = self.run_command("--to", "magpie", "--last", "0199abcd-0000-4000-8000-000000000031")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists(), "the refused run reached codex")

    def test_cross_to_an_unknown_target_is_refused(self):
        result = self.run_command("--to", "bogus", "0199abcd-0000-4000-8000-000000000032")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists(), "the refused run reached codex")

    def test_cross_to_a_non_uuid_positional_is_refused(self):
        result = self.run_command("--to", "magpie", "hello")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.record.exists(), "the refused run reached codex")

    def test_cross_provider_mismatch_aborts_and_deletes_the_fork(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-000000000041"
        fork = "0199abcd-0000-4000-8000-000000000042"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "openai", str(work), model="gpt-6.1-astra", effort="low")
        self.write_rpc_config({"fork_id": fork, "fork_provider": "alpha", "goals": {}})
        result = self.run_command("--to", "magpie", source)
        self.assertEqual(result.returncode, 5, result.stderr)
        delete_params = self.rpc_params("thread/delete")[-1]
        self.assertEqual(delete_params["threadId"], fork)
        self.assertFalse(self.record.exists(), "the aborted fork was resumed anyway")
        self.assertIn(fork, result.stderr)

    def test_cross_workspace_root_mismatch_aborts_and_deletes_the_fork(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-00000000009a"
        fork = "0199abcd-0000-4000-8000-00000000009b"
        work = self.root / "work"
        work.mkdir()
        other = self.root / "other-root"
        other.mkdir()
        self.write_rollout(source, "openai", str(work), model="gpt-6.1-astra", effort="low", roots=[str(work), str(other)])
        self.write_rpc_config({"fork_id": fork, "fork_roots": [str(work)], "goals": {}})
        result = self.run_command("--to", "magpie", source)
        self.assertEqual(result.returncode, 5, result.stderr)
        self.assertEqual(self.rpc_params("thread/delete")[-1]["threadId"], fork)
        self.assertFalse(self.record.exists(), "the aborted fork was resumed anyway")

    def test_cross_a_paused_goal_carried_by_the_fork_stays_paused(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-000000000051"
        fork = "0199abcd-0000-4000-8000-000000000052"
        work = self.root / "work"
        work.mkdir()
        goal = {"objective": "synthetic paused goal", "status": "paused", "threadId": source}
        fork_goal = {"objective": "synthetic paused goal", "status": "paused", "threadId": fork}
        self.write_rollout(source, "openai", str(work), model="gpt-6.1-astra", effort="low", goal=goal)
        self.write_rpc_config({"fork_id": fork, "goals": {source: goal, fork: fork_goal}})
        result = self.run_command("--to", "magpie", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        methods = [item.get("method") for item in self.rpc_recorded()["messages"]]
        self.assertNotIn("thread/goal/set", methods)
        self.assertIn("goal carried", result.stderr)

    def test_cross_a_null_goal_answer_falls_back_to_the_rollout_goal(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-0000000000a1"
        fork = "0199abcd-0000-4000-8000-0000000000a2"
        work = self.root / "work"
        work.mkdir()
        goal = {"objective": "rollout only goal objective", "status": "usageLimited", "threadId": source}
        self.write_rollout(source, "openai", str(work), model="gpt-6.1-astra", effort="low", goal=goal)
        # The fake server answers goal/get with null for every thread.
        self.write_rpc_config({"fork_id": fork, "goals": {}})
        result = self.run_command("--to", "magpie", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        set_params = self.rpc_params("thread/goal/set")[-1]
        self.assertEqual(set_params["objective"], "rollout only goal objective")
        self.assertEqual(set_params["status"], "active")

    def test_cross_a_budget_limited_goal_fallback_carries_its_budget(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-000000000061"
        fork = "0199abcd-0000-4000-8000-000000000062"
        work = self.root / "work"
        work.mkdir()
        goal = {"objective": "synthetic budgeted goal", "status": "budgetLimited", "tokenBudget": 12345, "threadId": source}
        self.write_rollout(source, "openai", str(work), model="gpt-6.1-astra", effort="low", goal=goal)
        self.write_rpc_config({"fork_id": fork, "goals": {source: goal}})
        result = self.run_command("--to", "magpie", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        set_params = self.rpc_params("thread/goal/set")[-1]
        self.assertEqual(set_params["status"], "budgetLimited")
        self.assertEqual(set_params["tokenBudget"], 12345)
        self.assertEqual(set_params["origin"], "user")

    def test_cross_to_plain_refuses_a_gateway_group_model(self):
        source = "0199abcd-0000-4000-8000-000000000071"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "magpie", str(work), model="group/chatgpt", effort="high")
        result = self.run_command("--to", "plain", source)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "rpc-record.json").exists(), "the refused fork reached the app-server")
        self.assertIn("group/chatgpt", result.stderr)

    def test_cross_prompt_and_named_directory_pass_through(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-000000000081"
        fork = "0199abcd-0000-4000-8000-000000000082"
        work = self.root / "work"
        work.mkdir()
        other = self.root / "other"
        other.mkdir()
        self.write_rollout(source, "openai", str(work), model="gpt-6.1-astra", effort="low")
        self.write_rpc_config({"fork_id": fork, "goals": {}})
        result = self.run_command("--to", "magpie", source, "continue please", "--cd", str(other))
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.recorded()["argv"]
        self.assertIn(fork, argv)
        self.assertIn("continue please", argv)
        self.assertEqual(argv[argv.index("--cd") + 1], str(other))
        self.assertEqual(self.rpc_params("thread/fork")[-1]["cwd"], str(work))

    def write_saved_provider(self, session_id, provider):
        database = self.codex_home / "state_5.sqlite"
        connection = sqlite3.connect(database)
        try:
            connection.execute(
                "create table threads (id text primary key, cwd text not null, model_provider text)"
            )
            connection.execute(
                "insert into threads (id, cwd, model_provider) values (?, ?, ?)",
                (session_id, str(self.home), provider),
            )
            connection.commit()
        finally:
            connection.close()

    def test_a_magpie_thread_resume_carries_the_model_catalog(self):
        self.write_profile()
        session = "0199abcd-0000-4000-8000-0000000000d1"
        self.write_saved_provider(session, "magpie")
        (self.codex_home / "magpie-models.json").write_text("{}")
        result = self.run_command(session)
        self.assertEqual(result.returncode, 0, result.stderr)
        values = self.overrides()
        self.assertIn('model_catalog_json="%s/magpie-models.json"' % self.codex_home, values)
        selected = [
            value for value in values
            if value.split("=", 1)[0] in {"model", "model_provider", "model_reasoning_effort"}
        ]
        self.assertEqual(selected, [], "the catalog carry selected a model, provider, or effort")

    def test_an_openai_thread_resume_never_carries_the_magpie_catalog(self):
        self.write_profile()
        session = "0199abcd-0000-4000-8000-0000000000d2"
        self.write_saved_provider(session, "openai")
        (self.codex_home / "magpie-models.json").write_text("{}")
        result = self.run_command(session)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(value.startswith("model_catalog_json=") for value in self.overrides()))

    def test_the_picker_never_carries_the_magpie_catalog(self):
        self.write_profile()
        self.write_saved_provider("0199abcd-0000-4000-8000-0000000000d3", "magpie")
        (self.codex_home / "magpie-models.json").write_text("{}")
        result = self.run_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(value.startswith("model_catalog_json=") for value in self.overrides()))

    def test_a_missing_model_catalog_is_not_carried(self):
        self.write_profile()
        session = "0199abcd-0000-4000-8000-0000000000d4"
        self.write_saved_provider(session, "magpie")
        result = self.run_command(session)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(value.startswith("model_catalog_json=") for value in self.overrides()))
        self.assertIn("not carried", result.stderr)

    def test_an_aliased_model_catalog_is_not_carried(self):
        self.write_profile()
        session = "0199abcd-0000-4000-8000-0000000000d5"
        self.write_saved_provider(session, "magpie")
        outside = self.root / "outside-catalog.json"
        outside.write_text("{}")
        (self.codex_home / "magpie-models.json").symlink_to(outside)
        result = self.run_command(session)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(value.startswith("model_catalog_json=") for value in self.overrides()))
        self.assertIn("not carried", result.stderr)

    def test_cross_model_and_effort_without_to_are_refused(self):
        for args in (
            ("--model", "gpt-6.3-astra", "0199abcd-0000-4000-8000-0000000000e1"),
            ("--effort", "medium", "0199abcd-0000-4000-8000-0000000000e1"),
        ):
            with self.subTest(args=args):
                result = self.run_command(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.record.exists(), "the refused run reached codex")
                self.assertIn("saved", result.stderr)

    def test_cross_to_plain_explicit_model_bypasses_a_group_source(self):
        source = "0199abcd-0000-4000-8000-0000000000e2"
        fork = "0199abcd-0000-4000-8000-0000000000e3"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "magpie", str(work), model="group/workhorse", effort="ultra")
        self.write_rpc_config({"fork_id": fork, "expect_temp_fork": True, "goals": {}})
        result = self.run_command("--to", "plain", "--model", "gpt-6.3-astra", "--effort", "medium", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        fork_params = self.rpc_params("thread/fork")[-1]
        self.assertEqual(fork_params["modelProvider"], "openai")
        self.assertEqual(fork_params["model"], "gpt-6.3-astra")
        self.assertEqual(fork_params["config"]["model_reasoning_effort"], "medium")
        values = self.overrides()
        self.assertIn('model_provider="openai"', values)
        self.assertIn('model="gpt-6.3-astra"', values)
        self.assertIn('model_reasoning_effort="medium"', values)

    def test_cross_to_plain_explicit_prefixed_model_is_stripped(self):
        source = "0199abcd-0000-4000-8000-0000000000e4"
        fork = "0199abcd-0000-4000-8000-0000000000e5"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "magpie", str(work), model="minimax-cn/MiniMax-M4", effort="max")
        self.write_rpc_config({"fork_id": fork, "expect_temp_fork": True, "goals": {}})
        result = self.run_command("--to", "plain", "--model", "openai/gpt-6.3-astra", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.rpc_params("thread/fork")[-1]["model"], "gpt-6.3-astra")

    def test_cross_to_plain_minimax_source_maps_without_explicit_model(self):
        source = "0199abcd-0000-4000-8000-0000000000e6"
        fork = "0199abcd-0000-4000-8000-0000000000e7"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "magpie", str(work), model="minimax-cn/MiniMax-M4", effort="max")
        self.write_rpc_config({"fork_id": fork, "expect_temp_fork": True, "goals": {}})
        result = self.run_command("--to", "plain", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        fork_params = self.rpc_params("thread/fork")[-1]
        self.assertEqual(fork_params["model"], "MiniMax-M4")
        self.assertEqual(fork_params["config"]["model_reasoning_effort"], "max")

    def test_cross_to_magpie_explicit_model_overrides_the_profile(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-0000000000e8"
        fork = "0199abcd-0000-4000-8000-0000000000e9"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "openai", str(work), model="gpt-6.1-astra", effort="low")
        self.write_rpc_config({"fork_id": fork, "goals": {}})
        result = self.run_command("--to", "magpie", "--model", "openai/gpt-6.3-astra", "--effort", "low", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        fork_params = self.rpc_params("thread/fork")[-1]
        self.assertEqual(fork_params["modelProvider"], "magpie")
        self.assertEqual(fork_params["model"], "openai/gpt-6.3-astra")
        self.assertEqual(fork_params["config"]["model_reasoning_effort"], "low")

    def test_cross_same_provider_with_explicit_model_still_forks(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-0000000000ea"
        fork = "0199abcd-0000-4000-8000-0000000000eb"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "magpie", str(work), model="magpie/conductor", effort="high")
        self.write_rpc_config({"fork_id": fork, "goals": {}})
        result = self.run_command("--to", "magpie", "--model", "group/chatgpt", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        fork_params = self.rpc_params("thread/fork")[-1]
        self.assertEqual(fork_params["modelProvider"], "magpie")
        self.assertEqual(fork_params["model"], "group/chatgpt")

    def test_cross_a_completed_goal_is_restored_when_the_fork_carries_none(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-0000000000ec"
        fork = "0199abcd-0000-4000-8000-0000000000ed"
        work = self.root / "work"
        work.mkdir()
        goal = {"objective": "synthetic completed goal", "status": "complete", "threadId": source}
        self.write_rollout(source, "openai", str(work), model="gpt-6.1-astra", effort="low", goal=goal)
        self.write_rpc_config({"fork_id": fork, "goals": {source: goal}})
        result = self.run_command("--to", "magpie", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        set_params = self.rpc_params("thread/goal/set")[-1]
        self.assertEqual(set_params["threadId"], fork)
        self.assertEqual(set_params["objective"], "synthetic completed goal")
        self.assertEqual(set_params["status"], "complete")
        self.assertEqual(set_params["origin"], "user")

    def test_cross_a_fork_returning_the_source_id_never_deletes_it(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-0000000000ee"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "openai", str(work), model="gpt-6.1-astra", effort="low")
        self.write_rpc_config({"fork_id": source, "goals": {}})
        result = self.run_command("--to", "magpie", source)
        self.assertEqual(result.returncode, 5, result.stderr)
        methods = [item.get("method") for item in self.rpc_recorded()["messages"]]
        self.assertNotIn("thread/delete", methods)
        self.assertFalse(self.record.exists(), "the source thread was resumed as a fork")
        self.assertIn("source thread is preserved", result.stderr)

    def test_cross_to_plain_compacts_a_temporary_fork_first(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-0000000000f1"
        temp = "0199abcd-0000-4000-8000-0000000000f2"
        fork = "0199abcd-0000-4000-8000-0000000000f3"
        work = self.root / "work"
        work.mkdir()
        other = self.root / "other-root"
        other.mkdir()
        goal = {"objective": "synthetic compact goal", "status": "active", "threadId": source}
        temp_goal = {"objective": "synthetic compact goal", "status": "active", "threadId": temp}
        source_path = self.write_rollout(
            source, "magpie", str(work), model="group/workhorse", effort="ultra",
            goal=goal, roots=[str(work), str(other)],
        )
        before_hash = __import__("hashlib").sha256(source_path.read_bytes()).hexdigest()
        self.write_rpc_config({"fork_id": fork, "temp_fork_id": temp, "goals": {source: goal, temp: temp_goal}})
        result = self.run_command("--to", "plain", "--model", "gpt-6.3-astra", "--effort", "medium", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        forks = self.rpc_params("thread/fork")
        self.assertEqual(len(forks), 2)
        self.assertEqual(forks[0]["threadId"], source)
        self.assertEqual(forks[0]["modelProvider"], "magpie")
        self.assertEqual(forks[0]["model"], "group/workhorse")
        self.assertEqual(forks[1]["threadId"], temp)
        self.assertEqual(forks[1]["modelProvider"], "openai")
        self.assertEqual(forks[1]["model"], "gpt-6.3-astra")
        self.assertEqual(self.rpc_params("thread/compact/start")[-1]["threadId"], temp)
        self.assertIn(fork, self.recorded()["argv"])
        self.assertIn("compacted temporary fork %s -> %s" % (source, temp), result.stderr)
        after_hash = __import__("hashlib").sha256(source_path.read_bytes()).hexdigest()
        self.assertEqual(before_hash, after_hash)

    def test_cross_compaction_failure_aborts_before_the_target_fork(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-0000000000f4"
        temp = "0199abcd-0000-4000-8000-0000000000f5"
        fork = "0199abcd-0000-4000-8000-0000000000f6"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "magpie", str(work), model="group/workhorse", effort="ultra")
        self.write_rpc_config({
            "fork_id": fork,
            "temp_fork_id": temp,
            "goals": {},
            "compact_error": "synthetic compact failure",
        })
        result = self.run_command("--to", "plain", "--model", "gpt-6.3-astra", source)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(len(self.rpc_params("thread/fork")), 1)
        self.assertEqual(self.rpc_params("thread/delete")[-1]["threadId"], temp)
        self.assertFalse(self.record.exists(), "the aborted conversion resumed a fork")
        self.assertIn("compaction could not be started", result.stderr)

    def test_cross_compaction_turn_failure_aborts_before_the_target_fork(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-0000000000f9"
        temp = "0199abcd-0000-4000-8000-0000000000fa"
        fork = "0199abcd-0000-4000-8000-0000000000fb"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "magpie", str(work), model="group/workhorse", effort="ultra")
        self.write_rpc_config({
            "fork_id": fork,
            "temp_fork_id": temp,
            "goals": {},
            "compact_mode": "turn_failed",
        })
        result = self.run_command("--to", "plain", "--model", "gpt-6.3-astra", source)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(len(self.rpc_params("thread/fork")), 1)
        self.assertEqual(self.rpc_params("thread/delete")[-1]["threadId"], temp)
        self.assertFalse(self.record.exists(), "the aborted conversion resumed a fork")
        self.assertIn("synthetic compact turn failure", result.stderr)

    def test_cross_compaction_timeout_aborts_before_the_target_fork(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-0000000000fc"
        temp = "0199abcd-0000-4000-8000-0000000000fd"
        fork = "0199abcd-0000-4000-8000-0000000000fe"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "magpie", str(work), model="group/workhorse", effort="ultra")
        self.write_rpc_config({
            "fork_id": fork,
            "temp_fork_id": temp,
            "goals": {},
            "compact_mode": "silent",
        })
        self.env["DOTFILES_CODEX_RESUME_COMPACT_TIMEOUT"] = "2"
        result = self.run_command("--to", "plain", "--model", "gpt-6.3-astra", source)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(len(self.rpc_params("thread/fork")), 1)
        self.assertEqual(self.rpc_params("thread/delete")[-1]["threadId"], temp)
        self.assertFalse(self.record.exists(), "the aborted conversion resumed a fork")
        self.assertIn("timed out", result.stderr)

    def test_cross_compaction_wrong_turn_completion_does_not_satisfy(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-000000000111"
        temp = "0199abcd-0000-4000-8000-000000000112"
        fork = "0199abcd-0000-4000-8000-000000000113"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "magpie", str(work), model="group/workhorse", effort="ultra")
        self.write_rpc_config({
            "fork_id": fork,
            "temp_fork_id": temp,
            "goals": {},
            "compact_mode": "wrong_turn",
        })
        self.env["DOTFILES_CODEX_RESUME_COMPACT_TIMEOUT"] = "2"
        result = self.run_command("--to", "plain", "--model", "gpt-6.3-astra", source)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(len(self.rpc_params("thread/fork")), 1)
        self.assertEqual(self.rpc_params("thread/delete")[-1]["threadId"], temp)
        self.assertFalse(self.record.exists(), "the aborted conversion resumed a fork")
        self.assertIn("timed out", result.stderr)

    def test_cross_compaction_completion_before_the_item_does_not_satisfy(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-000000000121"
        temp = "0199abcd-0000-4000-8000-000000000122"
        fork = "0199abcd-0000-4000-8000-000000000123"
        work = self.root / "work"
        work.mkdir()
        self.write_rollout(source, "magpie", str(work), model="group/workhorse", effort="ultra")
        self.write_rpc_config({
            "fork_id": fork,
            "temp_fork_id": temp,
            "goals": {},
            "compact_mode": "early_turn",
        })
        self.env["DOTFILES_CODEX_RESUME_COMPACT_TIMEOUT"] = "2"
        result = self.run_command("--to", "plain", "--model", "gpt-6.3-astra", source)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(len(self.rpc_params("thread/fork")), 1)
        self.assertEqual(self.rpc_params("thread/delete")[-1]["threadId"], temp)
        self.assertFalse(self.record.exists(), "the aborted conversion resumed a fork")
        self.assertIn("timed out", result.stderr)

    def test_cross_compaction_goal_status_drift_aborts(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-000000000101"
        temp = "0199abcd-0000-4000-8000-000000000102"
        fork = "0199abcd-0000-4000-8000-000000000103"
        work = self.root / "work"
        work.mkdir()
        goal = {"objective": "synthetic drift goal", "status": "paused", "threadId": source}
        drifted = {"objective": "synthetic drift goal", "status": "active", "threadId": temp}
        self.write_rollout(source, "magpie", str(work), model="group/workhorse", effort="ultra", goal=goal)
        self.write_rpc_config({"fork_id": fork, "temp_fork_id": temp, "goals": {source: goal, temp: drifted}})
        result = self.run_command("--to", "plain", "--model", "gpt-6.3-astra", source)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(len(self.rpc_params("thread/fork")), 1)
        self.assertEqual(self.rpc_params("thread/delete")[-1]["threadId"], temp)
        self.assertFalse(self.record.exists(), "the aborted conversion resumed a fork")
        self.assertIn("status", result.stderr)

    def test_cross_to_magpie_never_compacts(self):
        self.write_profile()
        source = "0199abcd-0000-4000-8000-0000000000f7"
        fork = "0199abcd-0000-4000-8000-0000000000f8"
        work = self.root / "work"
        work.mkdir()
        goal = {"objective": "synthetic reverse goal", "status": "usageLimited", "threadId": source}
        self.write_rollout(source, "openai", str(work), model="gpt-6.1-astra", effort="low", goal=goal)
        self.write_rpc_config({"fork_id": fork, "goals": {source: goal}})
        result = self.run_command("--to", "magpie", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        methods = [item.get("method") for item in self.rpc_recorded()["messages"]]
        self.assertNotIn("thread/compact/start", methods)
        self.assertEqual(len(self.rpc_params("thread/fork")), 1)

    def install_command_copy(self, live_root):
        destination = live_root / ".local" / "bin"
        destination.mkdir(parents=True, exist_ok=True)
        copied = destination / "dotfiles-codex-resume"
        copied.write_text(COMMAND.read_text())
        copied.chmod(0o755)
        return copied

    def run_path(self, path, *args, env_extra=None):
        env = dict(self.env)
        env.update(env_extra or {})
        return subprocess.run([str(path), *args], env=env, capture_output=True, text=True)

    def linked_home_setup(self, target_name="live"):
        live_root = self.root / target_name
        live_home = live_root / ".codex"
        live_home.mkdir(parents=True)
        account = self.root / ("account-" + target_name)
        account.mkdir()
        link = account / ".codex"
        link.symlink_to(live_home, target_is_directory=True)
        self.codex_home = live_home
        return live_root, live_home, account, link

    def test_a_linked_codex_home_resolves_only_for_the_installed_command(self):
        live_root, live_home, account, link = self.linked_home_setup()
        self.write_profile()
        source = "0199abcd-0000-4000-8000-0000000000b1"
        fork = "0199abcd-0000-4000-8000-0000000000b2"
        self.write_rollout(source, "openai", str(live_home), model="gpt-6.1-astra", effort="low")
        self.write_rpc_config({"fork_id": fork, "goals": {}})
        copied = self.install_command_copy(live_root)
        env = {"HOME": str(account), "CODEX_HOME": str(link)}
        # From the repository source path the alias is not proven: the
        # layer degrades and the fork resolver refuses, exactly as before.
        refused = self.run_path(COMMAND, "--to", "magpie", source, env_extra=env)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("symlink", refused.stderr)
        self.assertFalse((self.root / "rpc-record.json").exists())
        # Installed under the live tree's .local/bin the same link is the
        # proven legacy alias: the command reads the resolved home, the
        # layer and the fork proceed, and the resumed child still sees
        # the original CODEX_HOME the caller set.
        result = self.run_path(copied, "--to", "magpie", source, env_extra=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("reading the resolved home", result.stderr)
        self.assertEqual(self.rpc_params("thread/fork")[-1]["threadId"], source)
        payload = self.recorded()
        self.assertEqual(payload["env"]["CODEX_HOME"], str(link))
        self.assertTrue(
            any(value.startswith("model_providers.magpie.base_url=") for value in self.overrides(payload))
        )

    def test_a_linked_codex_home_to_another_directory_is_not_followed(self):
        live_root, live_home, account, link = self.linked_home_setup("live")
        other_root, other_home, other_account, other_link = self.linked_home_setup("other")
        self.write_profile()
        source = "0199abcd-0000-4000-8000-0000000000c1"
        self.write_rollout(source, "openai", str(other_home), model="gpt-6.1-astra", effort="low")
        copied = self.install_command_copy(live_root)
        # The link points at the other tree, not at the install tree the
        # copied command proves, so the alias is not followed.
        env = {"HOME": str(other_account), "CODEX_HOME": str(other_link)}
        result = self.run_path(copied, "--to", "magpie", source, env_extra=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlink", result.stderr)
        self.assertFalse((self.root / "rpc-record.json").exists())

    def test_a_linked_codex_home_with_a_missing_target_degrades_as_before(self):
        live_root, live_home, account, link = self.linked_home_setup()
        missing = self.root / "missing-home"
        broken = account / "broken-link"
        broken.symlink_to(missing, target_is_directory=True)
        copied = self.install_command_copy(live_root)
        env = {"HOME": str(account), "CODEX_HOME": str(broken)}
        result = self.run_path(copied, env_extra=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.overrides(), [])
        self.assertIn("symlink", result.stderr)

    def test_the_command_is_a_managed_executable_script(self):
        self.assertTrue(COMMAND.exists(), "the managed command is missing")
        body = COMMAND.read_text()
        self.assertTrue(body.startswith("#!/usr/bin/env bash"))
        self.assertIn("set -uo pipefail", body)


@unittest.skipUnless(
    os.environ.get("DOTFILES_TEST_CODEX_RESUME") == "1",
    "the runtime class is opt-in: set DOTFILES_TEST_CODEX_RESUME=1 and run "
    "`DOTFILES_TEST_CODEX_RESUME=1 python3 -m unittest tests.test_codex_resume -v`",
)
class CodexResumeRuntimeTests(unittest.TestCase):
    """The real resume path against two fake loopback providers."""

    @classmethod
    def setUpClass(cls):
        codex_bin = os.environ.get("DOTFILES_TEST_CODEX") or shutil.which("codex")
        if not codex_bin:
            raise unittest.SkipTest("the real Codex CLI is not installed")
        cls.report = codex_resume_runtime.run_scenarios(codex_bin, str(COMMAND))

    def scenario(self, name):
        for entry in self.report["scenarios"]:
            if entry["name"] == name:
                return entry
        self.fail("the scenario %s did not run" % name)

    def test_the_version_under_test_is_the_pinned_one(self):
        expected = None
        catalog = SOURCE / "deployment/agents/providers.tsv"
        for line in catalog.read_text(encoding="utf-8").splitlines():
            fields = line.split("|")
            if len(fields) > 4 and fields[0] == "codex" and fields[1] == "bun":
                expected = fields[4]
        self.assertIsNotNone(expected, "the catalog pins no bun codex")
        self.assertIn(expected, self.report["codex_version"])

    def test_the_live_gateway_is_never_part_of_the_experiment(self):
        for name, port in self.report["ports"].items():
            if name == "live_gateway_excluded":
                continue
            self.assertNotEqual(port, 3425)

    def test_a_thread_of_another_provider_fails_through_the_magpie_profile(self):
        error = self.scenario("red-non-magpie-thread-through-magpie-profile")["error"]
        self.assertIn("Cannot change this thread's model provider", error["message"])

    def test_a_magpie_thread_fails_without_the_provider_definition(self):
        error = self.scenario("red-magpie-thread-without-provider-definition")["error"]
        self.assertEqual(error["type"], "modelProviderNotConfigured")

    def test_the_command_resumes_a_magpie_thread_with_its_own_settings(self):
        entry = self.scenario("green-magpie-thread-through-the-command")
        self.assertEqual(entry["resume"]["modelProvider"], "magpie")
        self.assertEqual(entry["resume"]["model"], "gpt-6.1-terra")
        self.assertEqual(entry["resume"]["reasoningEffort"], "high")
        request = entry["thread_request"]
        self.assertIsNotNone(request, "the resumed turn reached no endpoint")
        # The request of the resumed thread is the one whose cache key
        # matches the thread's creation request. A request of Codex's own
        # carries the configuration's effort instead, and is not asserted on.
        saved = self.report["known_threads"].get(request["prompt_cache_key"])
        self.assertIsNotNone(saved, "the resumed turn belongs to an unknown thread")
        self.assertEqual(saved["label"], "magpie")
        self.assertEqual(request["model"], "gpt-6.1-terra")
        self.assertEqual(request["effort"], "high")

    def test_the_command_resumes_a_thread_of_another_provider(self):
        entry = self.scenario("green-other-provider-thread-through-the-command")
        self.assertEqual(entry["resume"]["modelProvider"], "alpha")
        self.assertEqual(entry["resume"]["model"], "gpt-6.1-sol")
        self.assertEqual(entry["resume"]["reasoningEffort"], "medium")
        request = entry["thread_request"]
        self.assertIsNotNone(request, "the resumed turn reached no endpoint")
        saved = self.report["known_threads"].get(request["prompt_cache_key"])
        self.assertIsNotNone(saved, "the resumed turn belongs to an unknown thread")
        self.assertEqual(saved["label"], "alpha")
        self.assertEqual(request["model"], "gpt-6.1-sol")
        self.assertEqual(request["effort"], "medium")

    def test_the_provider_layer_selects_nothing(self):
        entry = self.scenario("green-magpie-thread-through-the-command")
        argv = entry["command_argv"][-1]
        selected = [
            value
            for value in argv
            if value.startswith(("model=", "model_provider=", "model_reasoning_effort="))
        ]
        self.assertEqual(selected, [], "the layer selected a model, a provider, or an effort")
        self.assertTrue(
            any(value.startswith("model_providers.magpie.base_url=") for value in argv),
            "the provider definition did not reach codex",
        )

    def test_a_new_session_keeps_the_defaults_of_its_own_layer(self):
        entry = self.scenario("new-session-defaults")
        alpha = entry["received"]["alpha"]
        magpie = entry["received"]["magpie"]
        self.assertEqual(alpha[0]["model"], "gpt-6.1-sol")
        self.assertEqual(alpha[0]["effort"], "medium")
        self.assertEqual(magpie[0]["model"], "gpt-6.1-terra")
        self.assertEqual(magpie[0]["effort"], "high")
        plain = [item for item in magpie[1:]]
        self.assertTrue(plain, "the plain profile session reached no endpoint")
        self.assertEqual(plain[-1]["model"], "gpt-6.1-terra")

    def test_the_base_config_and_its_other_providers_are_preserved(self):
        self.assertTrue(self.report["base_config_unchanged"])
        self.assertTrue(self.report["other_provider_preserved"])

    def test_the_picker_in_a_pty_resumes_the_thread(self):
        entry = self.scenario("picker-in-a-pty")
        if entry.get("status") == "blocked":
            self.skipTest("the host does not hand out pseudo terminals: %s" % entry.get("error"))
        self.assertEqual(entry["status"], "ran", entry.get("error"))
        self.assertFalse(entry["update_prompt_seen"], "the update prompt was on the screen")
        request = entry["thread_request"]
        self.assertIsNotNone(request, "the resumed turn reached no endpoint")
        # The resumed turn carries the settings of the thread it resumed,
        # whichever row the picker highlighted: the thread is the one whose
        # creation request carries the cache key of the turn, and the turn
        # may have reached any of the fake providers.
        saved = self.report["known_threads"].get(request["prompt_cache_key"])
        self.assertIsNotNone(saved, "the resumed turn belongs to an unknown thread")
        self.assertEqual(
            request["label"],
            saved["provider"],
            "the turn did not reach the provider of the thread it resumed",
        )
        self.assertEqual(request["model"], saved["model"])
        self.assertEqual(request["effort"], saved["effort"])


@unittest.skipUnless(
    os.environ.get("DOTFILES_TEST_CODEX_RESUME") == "1",
    "the cross-profile runtime class is opt-in: set DOTFILES_TEST_CODEX_RESUME=1 and run "
    "`DOTFILES_TEST_CODEX_RESUME=1 python3 -m unittest tests.test_codex_resume -v`",
)
class CodexCrossResumeRuntimeTests(unittest.TestCase):
    """The cross-profile fork against two fake loopback providers."""

    @classmethod
    def setUpClass(cls):
        codex_bin = os.environ.get("DOTFILES_TEST_CODEX") or shutil.which("codex")
        if not codex_bin:
            raise unittest.SkipTest("the real Codex CLI is not installed")
        cls.report = codex_resume_runtime.run_cross_scenarios(codex_bin, str(COMMAND))

    def scenario(self, name):
        for entry in self.report["scenarios"]:
            if entry["name"] == name:
                return entry
        self.fail("the scenario %s did not run" % name)

    def history_texts(self, request):
        # Conversation items only: developer/system items are provider
        # dressing, and a goal context item is lifecycle state, not part
        # of the history the fork must retain.
        kept = []
        for text in (request or {}).get("item_texts") or []:
            if text.startswith(("developer:", "system:")):
                continue
            if codex_resume_runtime.CROSS_GOAL in text:
                continue
            kept.append(text)
        return kept

    def assert_context_retained(self, entry):
        # The baseline turn is part of the source history by fork time, so
        # the fork request carries the baseline request items followed by
        # that turn's own exchange and the fork turn prompt. Anything else
        # differing is lost or duplicated history.
        baseline = self.history_texts(entry["baseline_request"])
        forked = self.history_texts(entry["thread_request"])
        self.assertEqual(forked[:len(baseline)], baseline)
        self.assertEqual(
            forked[len(baseline):],
            ["assistant:ok", "user:" + codex_resume_runtime.CROSS_MARKER],
        )

    def assert_roots_retained(self, entry):
        # The extra --add-dir root must be observed in the roots the
        # server reports for the source thread, so an empty source field
        # fails loudly here instead of passing as an equal empty set.
        extra = os.path.realpath(entry["extra_root"])
        baseline = {os.path.realpath(root) for root in entry["baseline_roots"]}
        forked = {os.path.realpath(root) for root in entry["resume"]["runtimeWorkspaceRoots"]}
        self.assertIn(extra, baseline)
        self.assertEqual(forked, baseline)

    def test_the_live_gateway_is_never_part_of_the_experiment(self):
        for name, port in self.report["ports"].items():
            if name == "live_gateway_excluded":
                continue
            self.assertNotEqual(port, 3425)

    def test_alpha_to_magpie_retains_context_and_goal(self):
        entry = self.scenario("alpha-to-magpie")
        self.assertEqual(entry["creation_exit"], 0)
        self.assertIsNotNone(entry["fork_id"])
        self.assertEqual(entry["resume"]["modelProvider"], "magpie")
        self.assertEqual(entry["resume"]["model"], "gpt-6.1-terra")
        request = entry["thread_request"]
        self.assertIsNotNone(request, "the fork turn reached no endpoint")
        self.assertEqual(request["label"], "magpie")
        self.assertEqual(request["model"], "gpt-6.1-terra")
        self.assertEqual(request["effort"], entry["resume"]["reasoningEffort"])
        self.assert_context_retained(entry)
        self.assert_roots_retained(entry)
        goal = entry["goal_after"]
        self.assertIsNotNone(goal, "the fork carries no goal")
        self.assertEqual(goal["objective"], codex_resume_runtime.CROSS_GOAL)
        self.assertEqual(goal["status"], "active")
        notes = "\n".join(entry["command_stderr"])
        self.assertTrue("goal carried" in notes or "goal restored" in notes, notes)

    def test_magpie_to_plain_retains_context_and_goal(self):
        entry = self.scenario("magpie-to-plain")
        self.assertIsNotNone(entry["fork_id"])
        self.assertEqual(entry["resume"]["modelProvider"], "alpha")
        self.assertEqual(entry["resume"]["model"], "gpt-6.1-terra")
        request = entry["thread_request"]
        self.assertIsNotNone(request, "the fork turn reached no endpoint")
        self.assertEqual(request["label"], "alpha")
        self.assertEqual(request["model"], "gpt-6.1-terra")
        self.assertEqual(request["effort"], "high")
        # This direction compacts a temporary fork first, so the fork
        # turn carries the compacted context: the creation prompt text
        # survives verbatim in the retained tail and the turn prompt is
        # last, while the full baseline item sequence is superseded by
        # the compact summary the command created.
        forked = self.history_texts(entry["thread_request"])
        self.assertIn("user:magpie cross creation marker", forked)
        self.assertEqual(forked[-1], "user:" + codex_resume_runtime.CROSS_MARKER)
        self.assertIn("compacted temporary fork", "\n".join(entry["command_stderr"]))
        self.assert_roots_retained(entry)
        goal = entry["goal_after"]
        self.assertIsNotNone(goal, "the fork carries no goal")
        self.assertEqual(goal["objective"], codex_resume_runtime.CROSS_GOAL)
        self.assertEqual(goal["status"], "active")

    def test_explicit_plain_model_receives_the_named_target(self):
        entry = self.scenario("magpie-to-plain-explicit-model")
        self.assertIsNotNone(entry["fork_id"])
        self.assertEqual(entry["resume"]["modelProvider"], "alpha")
        self.assertEqual(entry["resume"]["model"], "gpt-6.3-astra")
        self.assertEqual(entry["resume"]["reasoningEffort"], "medium")
        request = entry["thread_request"]
        self.assertIsNotNone(request, "the explicit-model fork turn reached no endpoint")
        self.assertEqual(request["label"], "alpha")
        self.assertEqual(request["model"], "gpt-6.3-astra")
        self.assertEqual(request["effort"], "medium")
        self.assertIn(
            os.path.realpath(entry["extra_root"]),
            {os.path.realpath(root) for root in entry["resume"]["runtimeWorkspaceRoots"]},
        )
        goal = entry["goal_after"]
        self.assertIsNotNone(goal, "the explicit fork carries no goal")
        self.assertEqual(goal["objective"], codex_resume_runtime.CROSS_GOAL)
        self.assertEqual(goal["status"], "active")
        self.assertTrue(entry["source_hash_unchanged"])

    def test_source_rollouts_are_byte_identical(self):
        for name in ("alpha-to-magpie", "magpie-to-plain"):
            entry = self.scenario(name)
            self.assertTrue(entry["source_hash_unchanged"], name)

    def test_a_group_model_runs_from_the_carried_catalog(self):
        entry = self.scenario("alpha-to-magpie-group-catalog")
        request = entry["thread_request"]
        self.assertIsNotNone(request, "the group fork turn reached no endpoint")
        self.assertEqual(request["label"], "magpie")
        self.assertEqual(request["model"], "group/chatgpt")
        self.assertIn(
            os.path.realpath(entry["extra_root"]),
            {os.path.realpath(root) for root in entry["resume"]["runtimeWorkspaceRoots"]},
        )
        transcript = "\n".join(entry["command_stderr"] + entry["stderr_tail"])
        self.assertNotIn("Model metadata", transcript)

    def test_the_base_config_and_its_other_providers_are_preserved(self):
        self.assertTrue(self.report["base_config_unchanged"])
        self.assertTrue(self.report["other_provider_preserved"])

    def test_a_magpie_thread_picker_lists_the_carried_catalog(self):
        entry = self.scenario("magpie-picker-catalog")
        if entry.get("status") == "blocked":
            self.skipTest("the host does not hand out pseudo terminals: %s" % entry.get("error"))
        self.assertEqual(entry["status"], "ran", entry.get("error"))
        self.assertTrue(entry["picker_saw_group"])
        baseline = entry["baseline_request"]
        self.assertIsNotNone(baseline, "the preserved-settings turn reached no endpoint")
        self.assertEqual(baseline["label"], "magpie")
        self.assertEqual(baseline["model"], "group/chatgpt")
        self.assertEqual(baseline["effort"], "high")
        selected = entry["selected_request"]
        self.assertIsNotNone(selected, "the picker-selected turn reached no endpoint")
        self.assertEqual(selected["label"], "magpie")
        self.assertEqual(selected["model"], "group/chatgpt")


class PickerListTests(unittest.TestCase):
    """The rule that tells a loaded session list from a loading one.

    The picker renders in two stages: the header and the footer are on the
    screen while the list is still loading. A Return sent in that state
    accepts no row, so the driver has to wait for the list itself.

    The rule is exercised here without a Codex and without a pseudo
    terminal: it reads the screen text of the two stages.
    """

    # The screen of the picker while the list is still loading: the header
    # and the footer are there, the counter reads "0 / 0… · 0%".
    LOADING = (
        "Resume a previous session Filter: Cwd All Status: Active Archived "
        "Sort: Updated Created\n"
        "Type to search Loading sessions… ──────────── 0 / 0… · 0% ─ enter "
        "resume esc start new …\n"
    )

    # The screen of the picker once the list has rows: the counter reads
    # "1 / 4" and the rows follow.
    LOADED = (
        "Resume a previous session Filter: Cwd All Status: Active Archived "
        "Sort: Updated Created\n"
        "Type to search ──────────── 1 / 4… · 25% ─ enter resume esc start new …\n"
        "› 2s ago ● picker target thread 5s ago ● alpha thread 8s ago ● "
        "magpie thread 12s ago ● plain magpie session\n"
        "1 / 4\n"
    )

    def test_a_loading_list_is_not_loaded(self):
        self.assertFalse(
            codex_resume_runtime.session_list_loaded(self.LOADING),
            "a list that is still loading was taken for a loaded one",
        )

    def test_a_loaded_list_is_loaded(self):
        self.assertTrue(
            codex_resume_runtime.session_list_loaded(self.LOADED),
            "a loaded list was not recognized",
        )

    def test_the_picker_markers_alone_do_not_tell_a_loaded_list(self):
        # The markers of the picker are the header and the footer. They are
        # on the screen while the list is still loading, so a wait for them
        # ends too early: this is the defect of the round-3 driver.
        self.assertTrue(
            any(marker in self.LOADING for marker in codex_resume_runtime.PICKER_MARKERS),
            "the loading screen does not show the picker at all",
        )
        self.assertFalse(
            codex_resume_runtime.session_list_loaded(self.LOADING),
            "the markers of the picker were taken for a loaded list",
        )

    def test_a_counter_without_a_total_is_not_loaded(self):
        self.assertFalse(codex_resume_runtime.session_list_loaded("0 / 0… · 0%"))
        self.assertFalse(codex_resume_runtime.session_list_loaded("1 / 0"))

    def test_the_counter_of_the_loading_stage_is_never_satisfied(self):
        # Whatever the screen shows, the loading counter ("0 / 0… · 0%")
        # alone never counts as a loaded list.
        for text in (
            "0 / 0… · 0%",
            "0 / 0",
            "Loading sessions… 0 / 0… · 0%",
        ):
            with self.subTest(text=text):
                self.assertFalse(codex_resume_runtime.session_list_loaded(text))


class PickerSelectionTests(unittest.TestCase):
    """The rule that finds the resumed turn in the picker's requests.

    The round-3 finding was in this rule, not in the driver, so it is
    exercised here without a Codex and without a pseudo terminal: the
    requests of every fake provider are put in one list, and the thread
    that was resumed is the one whose creation request carries the cache
    key of the turn.
    """

    KNOWN = {
        "cache-alpha": {
            "label": "alpha",
            "provider": "alpha",
            "model": "gpt-6.1-sol",
            "effort": "medium",
        },
        "cache-magpie": {
            "label": "magpie",
            "provider": "magpie",
            "model": "gpt-6.1-terra",
            "effort": "high",
        },
    }

    def request(self, **overrides):
        record = {
            "seq": 1,
            "label": "magpie",
            "prompt_cache_key": "cache-magpie",
            "model": "gpt-6.1-terra",
            "effort": "high",
            "user_text": "picker turn",
        }
        record.update(overrides)
        return record

    def test_the_turn_of_a_thread_of_another_provider_is_found(self):
        # The round-2 rule looked at the Magpie provider alone, so the turn
        # of a thread of another provider was never seen.
        received = [
            self.request(
                label="alpha",
                prompt_cache_key="cache-alpha",
                model="gpt-6.1-sol",
                effort="medium",
            )
        ]
        found = codex_resume_runtime.resumed_thread_request(
            received, self.KNOWN, "picker turn"
        )
        self.assertIsNotNone(found, "the turn of the alpha provider was not found")
        self.assertEqual(found["label"], "alpha")
        self.assertEqual(found["prompt_cache_key"], "cache-alpha")

    def test_the_provider_scoped_rule_of_round_two_misses_the_turn(self):
        # The shape of the old rule, kept as the red of the finding: the
        # requests of one provider only, and no turn of another provider.
        received = [self.request(label="alpha")]
        magpie_only = [item for item in received if item["label"] == "magpie"]
        self.assertIsNone(
            codex_resume_runtime.thread_request(
                magpie_only, "cache-alpha", "picker turn"
            ),
            "the old rule was expected to miss the turn of another provider",
        )

    def test_the_auxiliary_request_of_codex_is_not_mistaken_for_the_turn(self):
        # The request that generates a thread title belongs to a thread of
        # Codex's own and carries a cache key that is not known.
        received = [
            self.request(seq=1, prompt_cache_key="cache-of-codex-own", user_text=""),
            self.request(seq=2),
        ]
        found = codex_resume_runtime.resumed_thread_request(
            received, self.KNOWN, "picker turn"
        )
        self.assertEqual(found["prompt_cache_key"], "cache-magpie")

    def test_the_turn_that_carries_the_prompt_wins(self):
        received = [
            self.request(seq=1, user_text="an earlier turn of the same thread"),
            self.request(seq=2, user_text="picker turn"),
        ]
        found = codex_resume_runtime.resumed_thread_request(
            received, self.KNOWN, "picker turn"
        )
        self.assertEqual(found["seq"], 2)

    def test_a_turn_of_an_unknown_thread_is_not_accepted(self):
        received = [self.request(prompt_cache_key="cache-of-an-unknown-thread")]
        self.assertIsNone(
            codex_resume_runtime.resumed_thread_request(
                received, self.KNOWN, "picker turn"
            )
        )


if __name__ == "__main__":
    unittest.main()

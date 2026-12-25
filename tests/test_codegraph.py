"""CodeGraph access and client-state preservation through public deployment."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import queue
import threading
import time
import socket
import urllib.request
import urllib.error
import base64
import unittest
from fixtures.processes import stop_client
from fixtures.shell_env import managed_shell_environment
from fixtures.skills import write_skill_library
from pins import agent_pins

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

SOURCE = Path(__file__).resolve().parents[1]


def home_codegraph_indexes(home):
    metadata = home / ".codegraph"
    return tuple(metadata.rglob("codegraph.db")) if metadata.is_dir() else ()


def verify_codegraph_indexing(case, binary, environment, source=SOURCE):
    project = case.root / "temporary-project"
    project.mkdir()
    (project / "counter.py").write_text("def increment(value: int) -> int:\n    return value + 1\n\ndef twice(value: int) -> int:\n    return increment(increment(value))\n")
    command = json.loads((case.home / ".kimi-code/mcp.json").read_text())["mcpServers"]["codegraph"]
    with (case.root / "mcp.log").open("w") as log:
        process = subprocess.Popen([command["command"], *command["args"]], cwd=project,
                                   env=environment, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=log, text=True,
                                   start_new_session=os.name != "nt")
        inbox = queue.Queue()
        def collect():
            for line in process.stdout:
                inbox.put(json.loads(line))
        reader = threading.Thread(target=collect, daemon=True)
        reader.start()
        def send(message):
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()
        def request(identifier, method, params):
            send({"jsonrpc": "2.0", "id": identifier, "method": method, "params": params})
            while True:
                message = inbox.get(timeout=30)
                if message.get("method") == "roots/list":
                    send({"jsonrpc": "2.0", "id": message["id"], "result": {"roots": [{"uri": project.as_uri(), "name": "temporary-fixture"}]}})
                elif message.get("id") == identifier:
                    case.assertNotIn("error", message, message)
                    return message["result"]
        try:
            initialized = request(1, "initialize", {"protocolVersion": "2024-11-05",
                "capabilities": {"roots": {"listChanged": False}},
                "clientInfo": {"name": "dotfiles-fixture", "version": "1"}, "rootUri": project.as_uri()})
            case.assertEqual(initialized["serverInfo"]["version"], agent_pins()["codegraph"]["version"])
            case.assertIn("built-in tools", initialized["instructions"])
            send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            tools = request(2, "tools/list", {})["tools"]
            case.assertIn("codegraph_explore", {tool["name"] for tool in tools})
            missing = request(3, "tools/call", {"name": "codegraph_explore", "arguments": {"query": "increment", "projectPath": str(project)}})
            case.assertIn("isn't indexed", json.dumps(missing).lower())
            case.assertIn("built-in tools", json.dumps(missing))
            case.assertFalse((project / ".codegraph").exists())
            case.assertFalse(home_codegraph_indexes(case.home), "an MCP probe must not index the device home")
            indexed = subprocess.run([binary, "init", "--yes", str(project)], cwd=project,
                                     env=environment, capture_output=True, text=True, timeout=90)
            case.assertEqual(indexed.returncode, 0, indexed.stdout + indexed.stderr)
            case.assertTrue((project / ".codegraph").is_dir())
            explored = request(4, "tools/call", {"name": "codegraph_explore", "arguments": {"query": "increment twice counter.py", "projectPath": str(project)}})
            text = "\n".join(item.get("text", "") for item in explored["content"])
            case.assertIn("return value + 1", text)
            case.assertIn("twice", text)
            cli = subprocess.run([binary, "explore", "increment twice counter.py"], cwd=project,
                                 env=environment, capture_output=True, text=True, timeout=30)
            case.assertEqual(cli.returncode, 0, cli.stdout + cli.stderr)
            case.assertIn("return value + 1", cli.stdout)
            case.assertFalse((source / ".codegraph").exists())
            case.assertFalse(home_codegraph_indexes(case.home), "an explicit project index must stay in that project")
        finally:
            stop_client(process)
            process.stdin.close()
            reader.join(timeout=5)
            process.stdout.close()


class CodeGraphTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-codegraph-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device"
        self.chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not self.chezmoi:
            self.skipTest("actual config apply requires chezmoi")
        self.skills = write_skill_library(self.root / "skills-fixture")
        self.env = {"HOME": str(self.root / "original"), "PATH": "/usr/bin:/bin",
                    "DOTFILES_CHEZMOI_BIN": self.chezmoi,
                    "DOTFILES_SKILLS_DIR": str(self.skills)}

    def deploy(self, *arguments):
        return subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"),
                               "--source", str(SOURCE), "--home", str(self.home),
                               "--platform", os.environ.get("DOTFILES_TEST_PLATFORM", "linux"),
                               "--role", os.environ.get("DOTFILES_TEST_ROLE", "workstation"),
                               "--apply-only", *arguments],
                              cwd=SOURCE, env=self.env, capture_output=True,
                              text=True, timeout=60)

    def apply_seam(self, home, policies, agent_enabled_body, target_agents=""):
        if not self.chezmoi:
            self.skipTest("client settings merge requires chezmoi")
        config = home / ".config/chezmoi/chezmoi.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('[data]\n    platform = "linux"\n    role = "workstation"\n'
                          '    arch = "x86_64"\n    kimiApiKey = "REPLACE_ME"\n', encoding="utf-8")
        (home / ".cache/tmp").mkdir(parents=True, exist_ok=True)
        script = home / "run-settings.sh"
        script.write_text("\n".join([
            "set -e",
            "export HOME=" + shlex.quote(str(home)),
            "export DEPLOY_SOURCE=" + shlex.quote(str(SOURCE)),
            "export DEPLOY_HOME=$HOME",
            "export DEPLOY_CHEZMOI=" + shlex.quote(str(self.chezmoi)),
            "export XDG_CONFIG_HOME=" + shlex.quote(str(home / ".config")),
            "export XDG_STATE_HOME=" + shlex.quote(str(home / ".local/state")),
            "export TMPDIR=" + shlex.quote(str(home / ".cache/tmp")),
            "export DEPLOY_PLATFORM=linux",
            "fail() { printf 'dotfiles: %s\\n' \"$*\" >&2; exit 1; }",
            'source "$DEPLOY_SOURCE/deployment/payload.sh"',
            'source "$DEPLOY_SOURCE/deployment/client-settings.sh"',
            "agent_enabled() { " + agent_enabled_body + "; }",
            ("export DEPLOY_TARGET_AGENTS=" + shlex.quote(target_agents)) if target_agents else ":",
            "deploy_client_settings 0 0 " + shlex.quote(policies),
        ]) + "\n", encoding="utf-8")
        environment = dict(self.env)
        environment["PATH"] = "/usr/bin:/bin"
        return subprocess.run(["/bin/bash", str(script)], env=environment,
                              capture_output=True, text=True, timeout=120)

    def test_targeted_settings_follow_agent_ownership_and_tool_switches(self):
        home = self.root / "settings target"
        result = self.apply_seam(home, "pi-settings pi-models-store pi-theme codegraph-mcp",
                                 'return 0', target_agents="pi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((home / ".pi/agent/mcp.json").read_text())
                         ["mcpServers"]["codegraph"]["command"], "codegraph")
        self.assertTrue((home / ".pi/agent/settings.json").is_file())
        self.assertFalse((home / ".claude.json").exists())
        self.assertFalse((home / ".kimi-code/mcp.json").exists())
        self.assertFalse((home / ".qoder/settings.json").exists())
        self.assertFalse((home / ".minimax/mcp.json").exists())

        disabled = self.root / "settings codegraph disabled"
        result = self.apply_seam(disabled, "codegraph-mcp", '[ "$1" != codegraph ]')
        self.assertEqual(result.returncode, 0, result.stderr)
        for relative in (".claude.json", ".kimi-code/mcp.json", ".pi/agent/mcp.json",
                         ".minimax/mcp.json", ".qoder/settings.json"):
            self.assertFalse((disabled / relative).exists(), relative)
        self.assertFalse((disabled / ".local/state/dotfiles/client-settings/codegraph-mcp.json").exists())
        result = self.apply_seam(disabled, "codex", '[ "$1" != codegraph ]')
        self.assertEqual(result.returncode, 0, result.stderr)
        codex = (disabled / ".codex/config.toml").read_text()
        self.assertNotIn("mcp_servers.codegraph", codex)
        self.assertNotIn("codegraph", codex)
        enabled = self.root / "settings codegraph reenabled"
        result = self.apply_seam(enabled, "codex", 'return 0')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("[mcp_servers.codegraph]", (enabled / ".codex/config.toml").read_text())

    def diagnostic_env(self):
        binary = os.environ.get("DOTFILES_TEST_CODEGRAPH", "")
        environment = {"HOME": str(self.home), "PATH": f"{Path(binary).parent}:/usr/bin:/bin",
                "XDG_CONFIG_HOME": str(self.home / ".config"),
                "XDG_DATA_HOME": str(self.home / ".local/share"),
                "XDG_STATE_HOME": str(self.home / ".local/state"),
                "XDG_CACHE_HOME": str(self.home / ".cache"),
                "CODEX_HOME": str(self.home / ".codex"),
                "KIMI_CODE_HOME": str(self.home / ".kimi-code"),
                "CODEGRAPH_NO_DOWNLOAD": "1", "CODEGRAPH_NO_DAEMON": "1", "DO_NOT_TRACK": "1",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                "DISABLE_TELEMETRY": "1", "DISABLE_AUTOUPDATER": "1"}
        return managed_shell_environment(self.home, environment)


    def test_fresh_home_configures_managed_codegraph_even_when_agents_are_disabled(self):
        result = self.deploy("--agents", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        claude = json.loads((self.home / ".claude.json").read_text())
        kimi = json.loads((self.home / ".kimi-code/mcp.json").read_text())
        pi_mcp = json.loads((self.home / ".pi/agent/mcp.json").read_text())
        minimax = json.loads((self.home / ".minimax/mcp.json").read_text())
        qoder = json.loads((self.home / ".qoder/settings.json").read_text())
        for config in (claude, kimi, pi_mcp, minimax, qoder):
            server = config["mcpServers"]["codegraph"]
            self.assertEqual(server["command"], "codegraph")
            self.assertEqual(server["args"], ["serve", "--mcp"])
            self.assertNotIn("env", server)
        opencode = json.loads("\n".join(line for line in (self.home / ".config/opencode/opencode.jsonc").read_text().splitlines()
                                      if not line.lstrip().startswith("//")))
        self.assertEqual(opencode["skills"], [str(self.home / ".agents/skills")])
        server = opencode["mcp"]["servers"]["codegraph"]
        self.assertEqual(server["command"], ["codegraph", "serve", "--mcp"])
        self.assertFalse(server["disabled"])
        self.assertFalse(server["codemode"])
        self.assertEqual(json.loads((self.home / ".pi/agent/settings.json").read_text())["skills"],
                         [str(self.home / ".agents/skills")])
        codex = (self.home / ".codex/config.toml").read_text()
        self.assertIn('[mcp_servers.codegraph]', codex)
        self.assertFalse((self.home / ".codegraph").exists())
        self.assertFalse((SOURCE / ".codegraph").exists())
        self.assertFalse((self.home / ".codex/auth.json").exists())

    def test_codex_retires_only_incompatible_claude_rtk_hook(self):
        path = self.home / ".codex/hooks.json"
        path.parent.mkdir(parents=True)
        rtk = {"type": "command", "command": "rtk hook claude"}
        device = {"type": "command", "command": "device-policy", "timeout": 5}
        data = {"device": True, "hooks": {
            "PreToolUse": [
                {"matcher": "Bash", "hooks": [rtk]},
                {"matcher": "Bash", "hooks": [rtk, device]},
                {"hooks": [{"type": "command", "command": "rtk hook codex"}]},
            ],
            "Stop": [{"hooks": [device]}],
        }}
        path.write_text(json.dumps(data))
        expected = json.loads(json.dumps(data))
        expected["hooks"]["PreToolUse"][0]["hooks"] = [
            {"type": "command", "command": "exit 0"}]
        expected["hooks"]["PreToolUse"][1]["hooks"] = [
            {"type": "command", "command": "exit 0"}, device]
        for _ in range(2):
            result = self.deploy()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(path.read_text()), expected)
        before = path.stat().st_mtime_ns
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(path.stat().st_mtime_ns, before)

    def test_codex_retirement_preserves_surviving_command_trust_positions(self):
        if tomllib is None:
            self.skipTest("TOML preservation checks require Python 3.11+")
        path = self.home / ".codex/hooks.json"
        path.parent.mkdir(parents=True)
        commands = [
            {"type": "command", "command": "rtk hook claude"},
            {"type": "command", "command": "device-policy", "timeout": 5},
            {"type": "command", "command": "rtk hook claude"},
            {"type": "command", "command": "device-audit"},
        ]
        path.write_text(json.dumps({"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": commands}]}}))
        trusted = {f"{path}:pre_tool_use:0:{index}": {
            "trusted_hash": f"synthetic-trust-{index}"} for index in (1, 3)}
        config = self.home / ".codex/config.toml"
        config.write_text("".join(
            f'[hooks.state.{json.dumps(key)}]\ntrusted_hash = {json.dumps(value["trusted_hash"])}\n'
            for key, value in trusted.items()))
        for _ in range(2):
            result = self.deploy()
            self.assertEqual(result.returncode, 0, result.stderr)
            deployed = json.loads(path.read_text())["hooks"]["PreToolUse"][0]["hooks"]
            self.assertEqual(len(deployed), len(commands))
            for index in (1, 3):
                self.assertEqual(deployed[index], commands[index])
            self.assertEqual(tomllib.loads(config.read_text())["hooks"]["state"], trusted)
            for index in (0, 2):
                retired = subprocess.run(["/bin/sh", "-c", deployed[index]["command"]],
                                         capture_output=True, text=True, timeout=5)
                self.assertEqual((retired.returncode, retired.stdout, retired.stderr), (0, "", ""))

    def test_incomplete_settings_batch_fails_before_any_publication(self):
        wrapper = self.root / "chezmoi"
        wrapper.write_text(
            "#!/bin/sh\n"
            'if [ "${DOTFILES_SETTINGS_OUTPUT:-}" = batch ]; then\n'
            "    printf '+{}\\000+{}\\000+truncated'\n"
            "    exit 0\n"
            "fi\n"
            'exec "$REAL_CHEZMOI" "$@"\n'
        )
        wrapper.chmod(0o755)
        self.env.update(DOTFILES_CHEZMOI_BIN=str(wrapper), REAL_CHEZMOI=self.chezmoi)
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("complete client settings batch", result.stderr)
        self.assertFalse((self.home / ".claude.json").exists())
        self.assertFalse((self.home / ".local/state/dotfiles/client-settings/codegraph-mcp.json").exists())

    def test_repeat_keeps_current_baselines_and_repairs_private_mode(self):
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        root = self.home / ".local/state/dotfiles/client-settings"
        shared = root / "codegraph-mcp.json"
        private = root / "codex.json"
        before = shared.read_bytes(), shared.stat().st_mtime_ns
        expected = private.read_bytes()
        private.chmod(0o644)
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((shared.read_bytes(), shared.stat().st_mtime_ns), before)
        self.assertEqual(private.read_bytes(), expected)
        self.assertEqual(private.stat().st_mode & 0o777, 0o600)

    def test_invalid_codex_hooks_fail_before_replacing_client_settings(self):
        path = self.home / ".codex/hooks.json"
        path.parent.mkdir(parents=True)
        original = '{"hooks":{"PreToolUse":"invalid"}}\n'
        path.write_text(original)
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(".codex/hooks.json", result.stderr)
        self.assertEqual(path.read_text(), original)
        self.assertFalse((self.home / ".codex/config.toml").exists())

    def test_registration_preserves_existing_client_settings_and_authentication(self):
        if tomllib is None:
            self.skipTest("TOML preservation checks require Python 3.11+")
        original = {
            ".claude.json": '{"oauthAccount":{"emailAddress":"synthetic@example.invalid"},"mcpServers":{"device":{"command":"device-mcp"}}}',
            ".claude/settings.json": '{"model":"device-model","alwaysThinkingEnabled":false,"env":{"ANTHROPIC_AUTH_TOKEN":"synthetic-device-token","DEVICE_ENV":"keep"},"hooks":{"Stop":[]}}',
            ".codex/config.toml": '# >>> caveman:native-root\nmodel = "device-model"\nmodel_provider = "caveman"\n# <<< caveman:native-root\n[projects."/synthetic/project"]\ntrust_level = "trusted"\n[mcp_servers.device]\ncommand = "device-mcp"\n[model_providers.caveman]\nname = "Caveman"\nbase_url = "http://127.0.0.1:8787/chatgpt"\nwire_api = "responses"\n',
            ".kimi-code/config.toml": 'default_model = "device/model"\n[providers."managed:kimi-code"]\napi_key = "synthetic-device-token"\n[models."device/model"]\nprovider = "device"\n',
            ".kimi-code/tui.toml": 'theme = "device-theme"\n[update]\nauto_install = true\n',
            ".kimi-code/mcp.json": '{"mcpServers":{"device":{"command":"device-mcp","env":{"SYNTHETIC_TOKEN":"keep"}}}}',
            ".config/opencode/opencode.jsonc": '{// a device comment\n"theme":"device-theme","skills":["./device-skills"],"providers":{"device":{"settings":{"apiKey":"synthetic-device-token"}}},"mcp":{"servers":{"device":{"type":"local","command":["device-mcp"]}}}}',
            ".pi/agent/settings.json": '{"theme":"device-theme","skills":["./device-skills"],"enableInstallTelemetry":false,"deviceSetting":false}',
            ".pi/agent/models-store.json": '{"device":{"models":[{"id":"custom-model"}]}}',
            ".qoder/settings.json": '{"model":{"name":"device-model"},"mcpServers":{"device":{"command":"device-mcp"}}}',
            ".minimax/mcp.json": '{"mcpServers":{"device":{"command":"device-mcp","env":{"SYNTHETIC_TOKEN":"keep"}}}}',
            ".codex/auth.json": '{"synthetic-only":"untouched"}\n',
            ".pi/agent/auth.json": '{"synthetic-only":"untouched"}\n',
        }
        for relative, content in original.items():
            path = self.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        claude = json.loads((self.home / ".claude.json").read_text())
        self.assertEqual(claude["oauthAccount"]["emailAddress"], "synthetic@example.invalid")
        self.assertEqual(claude["mcpServers"]["device"]["command"], "device-mcp")
        settings = json.loads((self.home / ".claude/settings.json").read_text())
        # The gateway migration runs only inside the magpie step, which this
        # partial apply skips; the device endpoint survives on every platform.
        self.assertEqual(settings["env"]["ANTHROPIC_AUTH_TOKEN"], "synthetic-device-token")
        self.assertEqual(settings["env"]["DEVICE_ENV"], "keep")
        self.assertEqual(settings["model"], "device-model")
        self.assertFalse(settings["alwaysThinkingEnabled"])
        self.assertEqual(settings["hooks"], {"Stop": []})
        codex_text = (self.home / ".codex/config.toml").read_text()
        codex = tomllib.loads(codex_text)
        self.assertEqual(codex["model"], "device-model")
        self.assertEqual(codex["model_provider"], "caveman")
        self.assertEqual(codex["projects"]["/synthetic/project"]["trust_level"], "trusted")
        self.assertEqual(codex["mcp_servers"]["device"]["command"], "device-mcp")
        self.assertEqual(codex["model_providers"]["caveman"]["base_url"], "http://127.0.0.1:8787/chatgpt")
        self.assertNotIn("# >>> caveman", codex_text)
        kimi = tomllib.loads((self.home / ".kimi-code/config.toml").read_text())
        self.assertEqual(kimi["default_model"], "device/model")
        self.assertEqual(kimi["providers"]["managed:kimi-code"]["api_key"], "synthetic-device-token")
        self.assertEqual(tomllib.loads((self.home / ".kimi-code/tui.toml").read_text())["theme"], "device-theme")
        self.assertEqual(json.loads((self.home / ".kimi-code/mcp.json").read_text())["mcpServers"]["device"]["env"], {"SYNTHETIC_TOKEN": "keep"})
        opencode = json.loads((self.home / ".config/opencode/opencode.jsonc").read_text())
        self.assertEqual(opencode["theme"], "device-theme")
        self.assertEqual(opencode["providers"]["device"]["settings"]["apiKey"], "synthetic-device-token")
        self.assertEqual(opencode["mcp"]["servers"]["device"]["command"], ["device-mcp"])
        self.assertEqual(opencode["skills"], ["./device-skills", str(self.home / ".agents/skills")])
        self.assertEqual(json.loads((self.home / ".pi/agent/settings.json").read_text())["theme"], "device-theme")
        self.assertEqual(json.loads((self.home / ".pi/agent/settings.json").read_text())["skills"],
                         ["./device-skills", str(self.home / ".agents/skills")])
        self.assertEqual(json.loads((self.home / ".pi/agent/models-store.json").read_text())["device"], {"models": [{"id": "custom-model"}]})
        qoder = json.loads((self.home / ".qoder/settings.json").read_text())
        self.assertEqual(qoder["model"], {"name": "device-model"})
        self.assertEqual(qoder["mcpServers"]["device"]["command"], "device-mcp")
        self.assertEqual(qoder["mcpServers"]["codegraph"]["command"], "codegraph")
        self.assertEqual(json.loads((self.home / ".minimax/mcp.json").read_text())["mcpServers"]["device"]["env"],
                         {"SYNTHETIC_TOKEN": "keep"})
        for relative in (".codex/auth.json", ".pi/agent/auth.json"):
            self.assertEqual((self.home / relative).read_text(), original[relative])

    def test_role_changes_refresh_managed_defaults_and_keep_device_overrides(self):
        self.assertEqual(self.deploy("--role", "workstation").returncode, 0)
        path = self.home / ".config/opencode/opencode.jsonc"
        config = json.loads(path.read_text())
        self.assertEqual(config["watcher"]["ignore"], ["node_modules/**", "dist/**", ".git/**"])
        config["mcp"]["servers"]["device"] = {"type": "local", "command": ["device-mcp"]}
        path.write_text(json.dumps(config))
        result = self.deploy("--role", "remote-compute")
        self.assertEqual(result.returncode, 0, result.stderr)
        config = json.loads(path.read_text())
        self.assertEqual(config["watcher"]["ignore"], ["**"])
        self.assertEqual(config["mcp"]["servers"]["device"]["command"], ["device-mcp"])
        config["watcher"]["ignore"] = ["device/**"]
        path.write_text(json.dumps(config))
        self.assertEqual(self.deploy("--role", "workstation").returncode, 0)
        self.assertEqual(json.loads(path.read_text())["watcher"]["ignore"], ["device/**"])
        before = path.read_bytes()
        self.assertEqual(self.deploy("--role", "workstation").returncode, 0)
        self.assertEqual(path.read_bytes(), before)

    def test_malformed_client_config_fails_without_overwriting_settings_or_printing_secrets(self):
        secret = "SYNTHETIC_SECRET_DO_NOT_PRINT"
        original = {".claude.json": '{"device":"keep"}',
                    ".codex/config.toml": f'[{secret}]\n[{secret}]\n'}
        for relative, content in original.items():
            path = self.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("apply-source.client-settings", result.stderr)
        self.assertIn(".codex/config.toml", result.stderr)
        self.assertNotIn(secret, result.stdout + result.stderr)
        for relative, content in original.items():
            self.assertEqual((self.home / relative).read_text(), content)

    def test_managed_mcp_command_explores_only_an_explicitly_indexed_temporary_fixture(self):
        binary = os.environ.get("DOTFILES_TEST_CODEGRAPH")
        if not binary:
            self.skipTest("requires the actual pinned CodeGraph CLI")
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        verify_codegraph_indexing(self, binary, self.diagnostic_env())

    def test_pinned_clients_discover_and_connect_the_managed_mcp_without_model_requests(self):
        binaries = {name: os.environ.get("DOTFILES_TEST_" + name.upper())
                    for name in ("codegraph", "codex", "claude", "opencode", "kimi")}
        required = ("codegraph", "codex", "claude", "opencode")
        if not all(binaries[name] for name in required):
            self.skipTest("requires pinned CodeGraph and the enabled MCP clients")
        binaries = {name: binary for name, binary in binaries.items() if binary}
        self.assertEqual(self.deploy().returncode, 0)
        project = self.root / "unindexed-client-project"
        project.mkdir()
        # Claude Code does not start a user-scoped MCP server in a folder it
        # has not trusted, so the fixture trusts the project the way the
        # device's own dialog would. Trust is device state, not a deployment
        # setting.
        trust = self.home / ".claude.json"
        settings = json.loads(trust.read_text()) if trust.is_file() else {}
        # Claude keys projects by their canonical path; the temporary fixture
        # sits behind macOS's /var -> /private/var symlink.
        settings.setdefault("projects", {})[str(project.resolve())] = {"hasTrustDialogAccepted": True}
        trust.write_text(json.dumps(settings))
        environment = self.diagnostic_env()
        codex = subprocess.run([binaries["codex"], "mcp", "get", "codegraph", "--json"],
                               cwd=project, env=environment, capture_output=True, text=True, timeout=30)
        self.assertEqual(codex.returncode, 0, codex.stderr)
        server = json.loads(codex.stdout)
        self.assertTrue(server["enabled"])
        self.assertEqual(server["transport"]["command"], "codegraph")
        self.assertEqual(server["transport"]["args"], ["serve", "--mcp"])
        claude = subprocess.run([binaries["claude"], "mcp", "get", "codegraph"],
                                cwd=project, env=environment, capture_output=True, text=True, timeout=30)
        self.assertEqual(claude.returncode, 0, claude.stderr)
        self.assertIn("Connected", claude.stdout)
        self.assertIn("User config", claude.stdout)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for client in ("kimi", "opencode"):
            if client not in binaries:
                continue
            with self.subTest(client=client):
                endpoint = "/api/v1/mcp/servers" if client == "kimi" else "/api/mcp"
                with socket.socket() as listener:
                    listener.bind(("127.0.0.1", 0))
                    port = listener.getsockname()[1]
                environment["OPENCODE_SERVER_PASSWORD"] = "synthetic-codegraph-test"
                command = ([binaries[client], "web", "--host", "127.0.0.1", "--port", str(port),
                            "--no-open", "--dangerous-bypass-auth"] if client == "kimi" else
                           [binaries[client], "serve", "--hostname", "127.0.0.1", "--port", str(port)])
                def api(path, data=None):
                    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}",
                        data=None if data is None else json.dumps(data).encode(),
                        headers={"Content-Type": "application/json"})
                    if client == "opencode":
                        request.add_header("Authorization", "Basic " + base64.b64encode(b"opencode:synthetic-codegraph-test").decode())
                    return json.loads(opener.open(request, timeout=5).read())
                with (self.root / f"{client}-mcp.log").open("w") as log:
                    process = subprocess.Popen(command, cwd=project, env=environment, stdout=log, stderr=log,
                                               start_new_session=os.name != "nt")
                    try:
                        deadline = time.monotonic() + 30
                        server = None
                        last_error = "no transport error"
                        while time.monotonic() < deadline:
                            try:
                                records = api(endpoint)["data"]
                                server = next((item for item in records if item["name"] == "codegraph"), None)
                                if server and (client == "kimi" or server["status"]["status"] == "connected"):
                                    break
                            except OSError as error:
                                last_error = f"{type(error).__name__}: {error}"
                            time.sleep(0.1)
                        self.assertIsNotNone(server, f"{client} GET {endpoint} did not list CodeGraph; last transport failure: {last_error}")
                        if client == "kimi":
                            self.assertEqual(server["source"], "global")
                            self.assertEqual(server["config"]["args"], ["serve", "--mcp"])
                            # Fastify's :: route escape matches a literal single colon.
                            test_endpoint = "/api/v1/mcp/servers:test"
                            try:
                                checked = api(test_endpoint, {"name": "codegraph"})["data"]
                            except OSError as error:
                                self.fail(f"{client} POST {test_endpoint}: {type(error).__name__}: {error}")
                            self.assertTrue(checked["success"], checked)
                            self.assertIn("codegraph_explore", checked["output"])
                        else:
                            self.assertEqual(server["status"]["status"], "connected",
                                             f"{client} GET {endpoint}; last transport failure: {last_error}; server: {server}")
                    finally:
                        stop_client(process)
        self.assertFalse((project / ".codegraph").exists())
        self.assertFalse(home_codegraph_indexes(self.home), "client discovery must not index the device home")
        self.assertFalse((SOURCE / ".codegraph").exists())
        self.assertFalse((self.home / ".codex/auth.json").exists())


if __name__ == "__main__":
    unittest.main()

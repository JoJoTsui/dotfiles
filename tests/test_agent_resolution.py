"""The version an agent install targets.

`deployment/agents/resolution.tsv` declares whether an agent resolves the newest
published release or keeps the catalog version, and whether the repository holds
every device on one exact version. A device override wins over both. These
checks cover the precedence, the network-free plan, the registry request and its
fallback, the record contract of the table, and an install that reaches a
simulated device through the public bootstrap.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from pins import agent_default_pin, agent_pins, common_pin, distinct_version

SOURCE = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash") or "/bin/bash"
PIN = agent_default_pin("pi")
PACKAGE = agent_pins()["pi"]["package"]
LATEST = distinct_version(PIN)
HOLD = distinct_version(LATEST)
OVERRIDE = distinct_version(HOLD)

# The Node fixture answers the registry request the deployment makes and records
# every invocation, so a test can tell a resolved version from an untouched
# pin. The two manifest helpers of an install keep their own argument shapes.
FAKE_NODE = '''#!__PYTHON__
import json, os, pathlib, sys
args = sys.argv[1:]
if args == ["--version"]:
    print("v" + __NODE_PIN__)
    raise SystemExit
if args[:1] != ["-e"]:
    raise SystemExit(1)
script, rest = args[1], args[2:]
kind = "registry" if "registry.npmjs.org" in script else "other"
with open(os.environ["FAKE_NODE_RECORD"], "a") as log:
    print(json.dumps({"kind": kind, "args": rest}), file=log)
if kind == "registry":
    sys.stdout.write(os.environ.get("FAKE_NODE_LATEST", ""))
    raise SystemExit(int(os.environ.get("FAKE_NODE_STATUS", "0")))
if len(rest) == 2:
    try:
        manifest = json.loads(pathlib.Path(rest[0]).read_text())
    except OSError:
        raise SystemExit
    version = (manifest.get("dependencies") or {}).get(rest[1])
    if isinstance(version, str):
        sys.stdout.write(version)
    raise SystemExit
if len(rest) == 4:
    source, destination, package, version = rest
    manifest = json.loads(pathlib.Path(source).read_text())
    if package not in (manifest.get("dependencies") or {}):
        raise SystemExit(1)
    manifest["dependencies"][package] = version
    pathlib.Path(destination).write_text(json.dumps(manifest, indent=2))
    raise SystemExit
raise SystemExit(1)
'''

# The Bun fixture freezes whatever manifest the deployment staged, so the
# launchers report the version an install resolved instead of the catalog pin.
FAKE_BUN = '''#!__PYTHON__
import json, os, pathlib, sys
pins = __PINS__
args = sys.argv[1:]
if args == ["--version"]:
    print(__BUN_PIN__)
    raise SystemExit
if args and pathlib.Path(args[0]).is_file():
    os.execv(args[0], args)
if args[:1] == ["-e"]:
    rest = args[2:]
    if len(rest) == 2:
        try:
            declared = json.loads(pathlib.Path(rest[0]).read_text()).get("dependencies", {}).get(rest[1])
        except Exception:
            declared = None
        if isinstance(declared, str):
            print(declared)
        raise SystemExit(0)
    if len(rest) == 4:
        source, destination, package, version = rest
        manifest = json.loads(pathlib.Path(source).read_text())
        manifest.setdefault("dependencies", {})[package] = version
        pathlib.Path(destination).write_text(json.dumps(manifest, indent=2) + "\\n")
        raise SystemExit(0)
    if len(rest) == 1:
        try:
            manifest = json.loads(pathlib.Path(rest[0]).read_text())
            bins = manifest.get("bin") or {}
            names = [pathlib.Path(bins).name] if isinstance(bins, str) else list(bins)
            print(str(manifest.get("version", "")) + "\\t" + " ".join(names))
        except Exception:
            pass
        raise SystemExit(0)
    raise SystemExit(1)
project = pathlib.Path(args[args.index("--cwd") + 1])
manifest = json.loads((project / "package.json").read_text())
if "--lockfile-only" in args:
    (project / "bun.lock").write_text("# synthetic lock")
    raise SystemExit
version = next(iter(manifest["dependencies"].values()))
for command in pins[project.name]["commands"].split(","):
    target = project / "node_modules/.bin" / command
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("#!/bin/sh\\necho " + version + "\\n")
    target.chmod(0o755)
'''

# A replacement for Node's own fetch, so the real request script runs against a
# registry this suite controls.
FETCH_STUB = '''const fs = require("node:fs");
const record = process.env.DOTFILES_TEST_FETCH_RECORD;
const behavior = process.env.DOTFILES_TEST_FETCH_BEHAVIOR || "ok";
globalThis.fetch = (input, init) => {
  if (record) { fs.appendFileSync(record, JSON.stringify(String(input)) + "\\n"); }
  if (behavior === "status") {
    return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({}) });
  }
  if (behavior === "no-version") {
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) });
  }
  if (behavior === "network") {
    return Promise.reject(new Error("simulated network failure"));
  }
  if (behavior === "hang") {
    return new Promise((resolve, reject) => {
      const signal = init && init.signal;
      if (signal) { signal.addEventListener("abort", () => reject(new Error("aborted"))); }
    });
  }
  return Promise.resolve({
    ok: true,
    status: 200,
    json: () => Promise.resolve({ version: process.env.DOTFILES_TEST_FETCH_VERSION || "9.9.9" }),
  });
};
'''

# A proxy that accepts one connection and closes it, so a request that reads the
# proxy environment leaves a record here and fails.
PROXY_STUB = '''import pathlib, socket, sys
port_file, connections = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
server = socket.socket()
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("127.0.0.1", 0))
server.listen(1)
port_file.write_text(str(server.getsockname()[1]))
connection, _ = server.accept()
with connections.open("a") as log:
    print("connect", file=log)
connection.close()
server.close()
'''


def write_tool(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def fake_node():
    return (FAKE_NODE.replace("__PYTHON__", sys.executable)
            .replace("__NODE_PIN__", repr(common_pin("nodejs"))))


def fake_bun():
    return (FAKE_BUN.replace("__PYTHON__", sys.executable)
            .replace("__PINS__", repr(agent_pins()))
            .replace("__BUN_PIN__", repr(common_pin("bun"))))


def clean_environment(**extra):
    """The host environment without deployment, runtime, or proxy inputs."""
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("DOTFILES_", "XDG_", "BUN_", "PIXI_", "UV_", "NPM_", "ATUIN_",
                                  "CARGO_", "RUSTUP_", "KIMI_", "PI_", "OPENCODE_", "CODEX_",
                                  "CLAUDE_", "NODE_"))
           and key not in ("GLM_API_TOKEN", "KIMI_API_KEY", "GLM_BASE_URL", "HTTP_PROXY_URL",
                           "ENV", "BASH_ENV", "ANTHROPIC_AUTH_TOKEN", "CONTEXT7_TOKEN",
                           "HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy",
                           "ALL_PROXY", "all_proxy", "NO_PROXY", "no_proxy")}
    env.update(PATH="/usr/bin:/bin", **extra)
    return env


def deployment_prelude(source, home):
    """The read-only sourcing the deployment performs before it plans."""
    return "\n".join((
        "set -euo pipefail",
        "DEPLOY_SOURCE=" + shlex.quote(str(source)),
        "DEPLOY_PLATFORM=linux",
        "DEPLOY_HOME=" + shlex.quote(str(home)),
        "export HOME=" + shlex.quote(str(home)),
        "export XDG_STATE_HOME=" + shlex.quote(str(home / ".local/state")),
        "DEPLOY_TOOLS=()",
        "DEPLOY_AGENTS=()",
        "CLI_AGENTS=all",
        "CLI_AGENTS_SET=false",
        'fail() { echo "$*" >&2; exit 1; }',
        """json_string() { printf '"%s"' "$1"; }""",
        "bundle_selected() { return 1; }",
        'source "$DEPLOY_SOURCE/deployment/overrides.sh"',
        'source "$DEPLOY_SOURCE/deployment/common.sh"',
        'source "$DEPLOY_SOURCE/deployment/installer.sh"',
        'source "$DEPLOY_SOURCE/deployment/agents.sh"',
        "",
    ))


class ResolutionCase(unittest.TestCase):
    """A private copy of the deployment tree with a writable resolution table."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-agent-resolution-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source"
        shutil.copytree(SOURCE / "deployment", self.source / "deployment", symlinks=True)
        self.home = self.root / "home"
        (self.home / ".config/dotfiles").mkdir(parents=True)
        self.node = self.root / "tools/node"
        write_tool(self.node, fake_node())
        self.node_record = self.root / "node-calls.jsonl"

    def table(self, **records):
        """The shipped table with the named agents' records replaced."""
        shipped = (SOURCE / "deployment/agents/resolution.tsv").read_text(encoding="utf-8")
        lines = [line for line in shipped.splitlines()
                 if line.startswith("#") or line.split("|")[0] not in records]
        lines += [f"{name}|{record}" for name, record in records.items()]
        (self.source / "deployment/agents/resolution.tsv").write_text(
            "\n".join(lines) + "\n", encoding="utf-8")

    def resolve(self, body, latest="", status=0, overrides=None):
        if overrides is not None:
            (self.home / ".config/dotfiles/versions.tsv").write_text(overrides, encoding="utf-8")
        script = self.root / "run.sh"
        script.write_text(deployment_prelude(self.source, self.home) + body, encoding="utf-8")
        environment = clean_environment(
            HOME=str(self.home), NODE=str(self.node), FAKE_NODE_RECORD=str(self.node_record),
            FAKE_NODE_LATEST=latest, FAKE_NODE_STATUS=str(status))
        return subprocess.run([BASH, str(script)], capture_output=True, text=True, timeout=60,
                              env=environment)

    def registry_calls(self):
        if not self.node_record.exists():
            return []
        return [json.loads(line) for line in self.node_record.read_text().splitlines() if line]

    def install_body(self):
        return f'echo "install=$(agent_install_version pi {PACKAGE} {PIN} "$NODE")"\n'

    def plan_body(self):
        return f'echo "plan=$(agent_effective_version pi {PIN})"\n'


class ResolutionPrecedenceTests(ResolutionCase):
    """The device override, a hold, the registry, and the catalog pin, in order."""

    def test_a_latest_row_installs_the_newest_published_release(self):
        self.table(pi="latest|-|-")
        result = self.resolve(self.install_body() + self.plan_body(), latest=LATEST)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"install={LATEST}\nplan={PIN}\n")
        self.assertEqual(self.registry_calls(), [{"kind": "registry", "args": [PACKAGE]}])
        self.assertIn(f"dotfiles: installing the newest pi {LATEST} (catalog pin {PIN})", result.stderr)

    def test_a_hold_keeps_every_device_on_one_version(self):
        self.table(pi=f"pin|{HOLD}|a held release")
        result = self.resolve(self.install_body() + self.plan_body(), latest=LATEST)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"install={HOLD}\nplan={HOLD}\n")
        self.assertEqual(self.registry_calls(), [])
        self.assertNotIn("dotfiles:", result.stderr)

    def test_the_device_override_wins_over_a_hold_and_the_registry(self):
        self.table(pi=f"pin|{HOLD}|a held release")
        result = self.resolve(self.install_body() + self.plan_body(), latest=LATEST,
                              overrides=f"agent|pi|{OVERRIDE}\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"install={OVERRIDE}\nplan={OVERRIDE}\n")
        self.assertEqual(self.registry_calls(), [])

    def test_a_pin_row_keeps_the_catalog_version(self):
        self.table(pi="pin|-|-")
        result = self.resolve(self.install_body() + self.plan_body(), latest=LATEST)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"install={PIN}\nplan={PIN}\n")
        self.assertEqual(self.registry_calls(), [])
        self.assertNotIn("dotfiles:", result.stderr)

    def test_an_unreachable_registry_falls_back_to_the_catalog_pin(self):
        self.table(pi="latest|-|-")
        result = self.resolve(self.install_body() + self.plan_body(), status=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"install={PIN}\nplan={PIN}\n")
        self.assertEqual(self.registry_calls(), [{"kind": "registry", "args": [PACKAGE]}])
        self.assertIn(f"dotfiles: cannot resolve the newest pi; installing the catalog pin {PIN}",
                      result.stderr)

    def test_an_agent_without_a_record_keeps_the_catalog_version(self):
        path = self.source / "deployment/agents/resolution.tsv"
        shipped = path.read_text(encoding="utf-8")
        path.write_text("\n".join(line for line in shipped.splitlines()
                                  if not line.startswith("pi|")) + "\n", encoding="utf-8")
        result = self.resolve(self.install_body() + self.plan_body(), latest=LATEST)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"install={PIN}\nplan={PIN}\n")
        self.assertEqual(self.registry_calls(), [])

    def test_the_plan_never_reaches_the_registry(self):
        self.table(pi="latest|-|-")
        result = self.resolve(self.plan_body(), latest=LATEST)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"plan={PIN}\n")
        self.assertEqual(self.registry_calls(), [])

    def test_only_a_release_becomes_a_version(self):
        self.table(pi="latest|-|-")
        for answer, expected in (
            ("1.2.3", "1.2.3"),
            ("0.2.2-rc.5", "0.2.2-rc.5"),
            ("10.20.30", "10.20.30"),
            ("1.2.3\nwarning: experimental feature", "1.2.3"),
            ("", PIN),
            ("latest", PIN),
            ("v1.2.3", PIN),
            ("1.2", PIN),
            ("1.2.3 release notes", PIN),
            ("1.2.3 ", PIN),
            ("warning: experimental feature\n1.2.3", PIN),
            ("node 1.2.3 ready", PIN),
        ):
            with self.subTest(answer=answer):
                self.node_record.unlink(missing_ok=True)
                result = self.resolve(self.install_body(), latest=answer)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, f"install={expected}\n")


class ResolutionContractTests(ResolutionCase):
    """The table the deployment accepts."""

    def test_the_repository_table_is_accepted(self):
        body = (
            'for name in "${DEPLOY_AGENT_ORDER[@]}"; do\n'
            '    if agent_resolves_latest "$name"; then resolve=latest; else resolve=pin; fi\n'
            '    echo "$name=$resolve/$(agent_hold_version "$name")"\n'
            'done\n'
        )
        result = self.resolve(body)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            "kimi=latest/", "pi=latest/", "opencode=latest/", "claude=latest/", "codex=latest/",
            "minimax=latest/", "codegraph=latest/", "fast-anything=latest/", "pnpm=latest/",
            "qoder=pin/", "dsh=latest/", "dsh-tui=latest/", "commandcode=latest/",
        ], "every Bun agent resolves the newest release; the native release keeps its pin")

    def test_an_invalid_record_stops_before_any_state(self):
        for records, message in (
            ({"pi": "latest|-"}, "expected 4 fields"),
            ({"pi": "latest|-|-|extra"}, "expected 4 fields"),
            ({"pi": "latest|-|-|"}, "expected 4 fields, found 5"),
            ({"nosuch": "latest|-|-"}, "unknown agent"),
            ({"pi": "newest|-|-"}, "resolve must be latest or pin"),
            ({"pi": "pin|not a version|a held release"}, "hold must be - or an exact version"),
            ({"pi": f"latest|{HOLD}|a held release"}, "a hold keeps one exact version"),
            ({"pi": "latest|-|"}, "missing reason"),
            ({"qoder": "latest|-|-"}, "only a Bun install resolves the registry"),
        ):
            with self.subTest(records=records):
                self.table(**records)
                result = self.resolve('echo sourced\n')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertFalse((self.home / ".local").exists())
                self.assertFalse((self.home / ".bun").exists())

    def test_a_repeated_agent_stops_before_any_state(self):
        shipped = (SOURCE / "deployment/agents/resolution.tsv").read_text(encoding="utf-8")
        path = self.source / "deployment/agents/resolution.tsv"
        path.write_text(shipped + "pi|pin|-|a second record\n", encoding="utf-8")
        result = self.resolve('echo sourced\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("duplicate agent resolution record for pi", result.stderr)
        self.assertFalse((self.home / ".local").exists())


@unittest.skipUnless(os.name == "posix", "the Unix adapter owns the registry request")
class RegistryRequestTests(unittest.TestCase):
    """The request the deployment makes with the managed Node."""

    def setUp(self):
        node = os.environ.get("DOTFILES_TEST_NODE") or shutil.which("node")
        if not node:
            self.skipTest("the registry request runs on Node")
        self.node = node
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-agent-registry-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home"
        (self.home / ".config/dotfiles").mkdir(parents=True)
        self.record = self.root / "requests.jsonl"
        self.stub = self.root / "fetch-stub.js"
        self.stub.write_text(FETCH_STUB, encoding="utf-8")

    def resolve(self, package=PACKAGE, behavior="ok", version="9.9.9", stub=True, **environment):
        script = self.root / "run.sh"
        script.write_text(deployment_prelude(SOURCE, self.home) +
                          f'echo "latest=$(agent_latest_version {package} "$NODE")"\n',
                          encoding="utf-8")
        env = clean_environment(HOME=str(self.home), NODE=self.node,
                                DOTFILES_TEST_FETCH_RECORD=str(self.record),
                                DOTFILES_TEST_FETCH_BEHAVIOR=behavior,
                                DOTFILES_TEST_FETCH_VERSION=version, **environment)
        if stub:
            env["NODE_OPTIONS"] = "--require " + str(self.stub)
        return subprocess.run([BASH, str(script)], capture_output=True, text=True, timeout=60, env=env)

    def requests(self):
        if not self.record.exists():
            return []
        return [json.loads(line) for line in self.record.read_text().splitlines() if line]

    def test_the_request_asks_the_registry_for_one_package(self):
        scoped = self.resolve()
        self.assertEqual(scoped.returncode, 0, scoped.stderr)
        self.assertEqual(scoped.stdout, "latest=9.9.9\n")
        unscoped = self.resolve(package="codex-cli")
        self.assertEqual(unscoped.stdout, "latest=9.9.9\n")
        self.assertEqual(self.requests(), [
            "https://registry.npmjs.org/" + PACKAGE.replace("/", "%2f") + "/latest",
            "https://registry.npmjs.org/codex-cli/latest",
        ])

    def test_a_registry_that_cannot_answer_yields_no_version(self):
        for behavior in ("status", "no-version", "network"):
            with self.subTest(behavior=behavior):
                result = self.resolve(behavior=behavior)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "latest=\n")

    def test_a_registry_that_never_answers_is_bounded(self):
        started = time.monotonic()
        result = self.resolve(behavior="hang")
        elapsed = time.monotonic() - started
        self.assertEqual(result.stdout, "latest=\n")
        self.assertLess(elapsed, 20, "an unanswered registry request must not stall the install")

    def test_the_request_reads_the_proxy_environment(self):
        proxy = self.root / "proxy.py"
        proxy.write_text(PROXY_STUB, encoding="utf-8")
        port_file = self.root / "proxy-port"
        connections = self.root / "proxy-connections"
        listener = subprocess.Popen([sys.executable, str(proxy), str(port_file), str(connections)])
        self.addCleanup(listener.kill)
        deadline = time.monotonic() + 10
        while not port_file.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(port_file.exists(), "the stub proxy did not start")
        url = "http://127.0.0.1:" + port_file.read_text().strip()
        result = self.resolve(stub=False, HTTP_PROXY=url, HTTPS_PROXY=url,
                              http_proxy=url, https_proxy=url)
        try:
            listener.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "latest=\n")
        self.assertTrue(connections.exists() and connections.read_text().split() == ["connect"],
                        "the request must reach the proxy the deployment configured")


@unittest.skipUnless(os.name == "posix", "the Unix adapter owns the resolution table")
class ResolutionInstallTests(unittest.TestCase):
    """An install through the public bootstrap reaches the resolved version."""

    def setUp(self):
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            self.skipTest("actual agent install requires Chezmoi")
        self.chezmoi = chezmoi
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-agent-resolution-install-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "device"
        self.node_record = self.root / "node-calls.jsonl"
        self.node = self.root / "tools/node"
        write_tool(self.node, fake_node())
        self.bun = self.root / "tools/bun"
        write_tool(self.bun, fake_bun())

    def deploy(self, latest="", status=0, starter=None):
        environment = clean_environment(
            HOME=str(self.root / "original"),
            DOTFILES_SKILLS_DIR=str(SOURCE / "tests/fixtures/skill-library"),
            DOTFILES_CHEZMOI_BIN=self.chezmoi, DOTFILES_BUN_BIN=str(self.bun),
            DOTFILES_NODE_BIN=str(self.node), FAKE_NODE_RECORD=str(self.node_record),
            FAKE_NODE_LATEST=latest, FAKE_NODE_STATUS=str(status))
        command = ["--agents-only", "--agents", "pi"]
        if starter:
            command = ["--starter", starter]
            environment["DOTFILES_PIXI_BIN"] = str(self.root / "missing-pixi")
            environment["DOTFILES_SKILLS_DIR"] = str(self.root / "missing-skills")
        return subprocess.run(
            ["/bin/bash", str(SOURCE / "bootstrap.sh"), "--home", str(self.home),
             "--platform", "linux", "--role", "workstation", *command],
            cwd=SOURCE, env=environment, capture_output=True, text=True, timeout=120)

    def launcher_version(self):
        diagnostic = subprocess.run([str(self.home / ".bun/bin/pi"), "--version"],
                                    capture_output=True, text=True, timeout=30,
                                    env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(diagnostic.returncode, 0, diagnostic.stderr)
        return diagnostic.stdout.strip()

    def state_rows(self):
        state = self.home / ".local/state/dotfiles/agents.lock.tsv"
        return [line.split("|") for line in state.read_text().splitlines() if line]

    def test_starters_use_the_lock_and_need_no_shared_payload_or_shell(self):
        for name, settings in (("pi", ".pi/agent/settings.json"),
                               ("opencode", ".config/opencode/opencode.jsonc")):
            with self.subTest(name=name):
                self.home = self.root / f"{name} device"
                version = agent_default_pin(name)
                result = self.deploy(latest=LATEST, starter=name)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.state_rows(), [[name, "bun", version, version]])
                launcher = self.home / ".local/bin" / name
                self.assertIn(str(launcher).replace(" ", r"\ "), result.stdout)
                diagnostic = subprocess.run([launcher, "--version"], check=True, text=True,
                                            capture_output=True, env={"HOME": str(self.home),
                                                                      "PATH": "/usr/bin:/bin"})
                self.assertEqual(diagnostic.stdout.strip(), version)
                config = self.home / settings
                data = json.loads(config.read_text())
                self.assertNotIn("skills", data)
                self.assertNotIn("codegraph", config.read_text())
                if name == "pi":
                    self.assertEqual(data["theme"], "catppuccin-mocha")
                else:
                    self.assertEqual(data["update"], "disable")
                for other in (".agents", ".env_core", ".config/chezmoi/chezmoi.toml",
                              ".pi/agent/mcp.json", ".local/bin/codex", ".local/bin/pnpm"):
                    self.assertFalse((self.home / other).exists(), other)
                data["skills"] = ["device"]
                config.write_text(json.dumps(data))
                again = self.deploy(latest=LATEST, starter=name)
                self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
                self.assertEqual(json.loads(config.read_text())["skills"], ["device"])
                self.assertEqual(self.state_rows(), [[name, "bun", version, version]])

    def test_a_latest_row_installs_the_newest_published_release(self):
        result = self.deploy(latest=LATEST)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for launcher in (self.home / ".bun/bin/pi", self.home / ".local/bin/pi"):
            self.assertTrue(launcher.is_file())
            self.assertFalse(launcher.is_symlink())
        self.assertEqual(self.launcher_version(), LATEST)
        self.assertIn(["pi", "bun", LATEST, PIN], self.state_rows())
        material = self.home / ".local/state/dotfiles/agents/pi"
        manifest = json.loads((material / "package.json").read_text())
        self.assertEqual(manifest["dependencies"][PACKAGE], LATEST)
        self.assertTrue((material / "bun.lock").is_file())
        self.assertIn(f"dotfiles: installing the newest pi {LATEST} (catalog pin {PIN})", result.stderr)

    def test_an_unreachable_registry_installs_the_tracked_lock(self):
        result = self.deploy(status=1)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"dotfiles: cannot resolve the newest pi; installing the catalog pin {PIN}",
                      result.stderr)
        project = self.home / ".bun/managed/pi"
        for name in ("package.json", "bun.lock"):
            self.assertEqual((project / name).read_bytes(),
                             (SOURCE / "deployment/agents/pi" / name).read_bytes())
        self.assertEqual(self.launcher_version(), PIN)
        self.assertIn(["pi", "bun", PIN, PIN], self.state_rows())
        self.assertFalse((self.home / ".local/state/dotfiles/agents/pi").exists())


if __name__ == "__main__":
    unittest.main()

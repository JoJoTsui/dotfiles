"""Exercise the installer, worker launcher and outbound routes without network."""
import base64
import hashlib
import json
import os
import platform
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
POWERSHELL = os.environ.get("DOTFILES_TEST_POWERSHELL") or shutil.which("pwsh") or shutil.which("powershell")
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


class OutboundTests(unittest.TestCase):
    def test_outbound_routes(self):
        node = os.environ.get("DOTFILES_TEST_NODE") or shutil.which("node")
        if not node:
            self.skipTest("Node runs the Orca outbound tests")
        result = subprocess.run(
            [node, "--test", "tests/test_orca_outbound.mjs", "tests/test_orca_lark.mjs"],
            cwd=SOURCE, capture_output=True, encoding="utf-8", timeout=120, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class ReleaseTests(unittest.TestCase):
    def test_published_targets_and_assets(self):
        lines = (SOURCE / "deployment/orca/releases.tsv").read_text().splitlines()
        rows = (line.split("|") for line in lines if line and not line.startswith("#"))
        self.assertCountEqual(
            [(row[0], row[2], row[7].rsplit("/", 1)[-1]) for row in rows],
            [("orca", "linux-x86_64", "orca-server-linux-x64.tar.gz"),
             ("orca", "macos-aarch64", "orca-macos-arm64.dmg"),
             ("orca", "windows-x86_64", "orca-windows-setup.exe")],
        )


@unittest.skipUnless(platform.system() == "Linux" and platform.machine() in {"x86_64", "amd64"},
                     "Linux x64 server bundle")
class OrcaTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.env = dict(os.environ, HOME=str(self.home), DEPLOY_HOME=str(self.home),
                        PATH=f"{self.home}:{os.environ['PATH']}")
        for name in ("WSL_DISTRO_NAME", "WSL_INTEROP", "DEPLOY_PLATFORM"):
            self.env.pop(name, None)
        uname = self.home / "uname"
        uname.write_text("""#!/bin/sh
case "$1" in
    -s) echo Linux ;;
    -r) echo generic ;;
    -m) echo x86_64 ;;
esac
""")
        uname.chmod(0o755)
        self.launcher = self.home / ".local/bin/orca-ide"
        curl = self.home / "curl"
        curl.write_text("""#!/bin/bash
set -eu
test ! -f "$HOME/offline"
case "$*" in
    */releases/latest) echo "https://github.com/stablyai/orca/releases/tag/v$VERSION" ;;
    */orca-server-sha256sums.txt) echo "$DIGEST  orca-server-linux-x64.tar.gz" ;;
    *"/v$VERSION/orca-server-linux-x64.tar.gz -o "*) cp "$HOME/server.tgz" "${!#}" ;;
    *) exit 22 ;;
esac
""")
        curl.chmod(0o755)
        self.bundle("1.2.3")

    def bundle(self, version, broken=False):
        program = self.home / "cli"
        program.write_text(f"""#!/bin/sh
case "$*" in
    --version) echo "orca-ide {version}" ;;
    "serve --help") exit {int(broken)} ;;
    *) exit 2 ;;
esac
""")
        program.chmod(0o755)
        package = self.home / "server.tgz"
        with tarfile.open(package, "w:gz") as archive:
            archive.add(program, arcname="server/bin/orca-ide")
        self.env.update(VERSION=version, DIGEST=hashlib.sha256(package.read_bytes()).hexdigest())

    def invoke(self, action, *args, success=True, env=None):
        result = subprocess.run(["bash", SOURCE / "deployment/orca.sh", action, *args],
                                env=env or self.env, text=True, capture_output=True, timeout=20,
                                check=False)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout if success else result.stderr

    def test_unsupported_targets_stop_before_download_or_home_changes(self):
        uname = self.home / "uname"
        uname.write_text("""#!/bin/sh
case "$1" in
    -s) echo "$TEST_SYSTEM" ;;
    -m) echo "$TEST_ARCH" ;;
esac
""")
        uname.chmod(0o755)
        (self.home / "curl").write_text('#!/bin/sh\ntouch "$HOME/download"\nexit 1\n')
        for system, arch, args, error in (
            ("Linux", "aarch64", [], "unsupported target linux-aarch64"),
            ("Darwin", "x86_64", [], "unsupported target macos-x86_64"),
            ("Linux", "x86_64", ["--desktop"], "unexpected arguments"),
        ):
            with self.subTest(system=system, arch=arch, args=args):
                self.env.update(TEST_SYSTEM=system, TEST_ARCH=arch)
                self.assertIn(error, self.invoke("install", *args, success=False))
                self.assertFalse((self.home / "download").exists())
                self.assertFalse((self.home / ".local").exists())

    def test_install_offline_reuse_update_and_no_downgrade(self):
        screen_reader = self.home / "orca"
        screen_reader.write_text('#!/bin/sh\ntouch "$HOME/screen-reader-started"\nexit 1\n')
        screen_reader.chmod(0o755)
        self.invoke("install")
        offline = self.home / "offline"
        offline.touch()
        self.assertIn("1.2.3", self.invoke("install"))
        self.assertIn("orca linux-server cli 1.2.3", self.invoke("status"))
        offline.unlink()
        self.bundle("1.2.4")
        self.invoke("update")
        self.assertIn("1.2.4", subprocess.check_output(
            [self.launcher, "--version"], env=self.env, text=True))
        self.bundle("1.2.2")
        self.invoke("update")
        self.assertIn("1.2.4", self.invoke("status"))
        self.assertFalse((self.home / "screen-reader-started").exists())

    def test_invalid_candidates_preserve_previous_installation(self):
        self.invoke("install")
        self.bundle("1.2.4")
        self.env["DIGEST"] = "0" * 64
        self.invoke("update", success=False)
        self.bundle("1.2.4", broken=True)
        self.invoke("update", success=False)
        self.assertIn("1.2.3", self.invoke("status"))

    def test_preserve_unmanaged_launcher(self):
        self.launcher.parent.mkdir(parents=True)
        self.launcher.write_text("device-owned")
        self.invoke("install", success=False)
        self.assertEqual(self.launcher.read_text(), "device-owned")

    def test_macos_checks_desktop_and_bundled_cli_without_starting_gui(self):
        import plistlib

        contents = self.home / ".local/share/dotfiles/orca/current/Orca.app/Contents"
        cli = contents / "Resources/bin/orca"
        info = contents / "Info.plist"
        receipt = self.home / ".local/state/dotfiles/installations.tsv"
        for program, script in (
            (self.home / "uname", 'case "$1" in -s) echo Darwin ;; -m) echo arm64 ;; esac'),
            (self.home / "codesign", 'test "$1" = --verify && test ! -e "$HOME/unsigned"'),
            (contents / "MacOS/Orca", 'touch "$HOME/gui-launched"; exit 1'),
            (self.home / ".local/bin/orca", '# Managed by dotfiles Orca installer.\nexit 0'),
            (cli, 'case "$*" in --version) echo "$CLI_VERSION" ;; "serve --help") exit 0 ;; *) exit 2 ;; esac'),
        ):
            program.parent.mkdir(parents=True, exist_ok=True)
            program.write_text("#!/bin/sh\n" + script + "\n")
            program.chmod(0o755)
        plutil = self.home / "plutil"
        plutil.write_text("""#!/usr/bin/env python3
import pathlib, plistlib, sys
assert sys.argv[1:4] == ["-extract", "CFBundleShortVersionString", "raw"]
print(plistlib.loads(pathlib.Path(sys.argv[-1]).read_bytes())[sys.argv[2]])
""")
        plutil.chmod(0o755)
        leaf = hashlib.sha256(cli.read_bytes()).hexdigest()
        receipt.parent.mkdir(parents=True)
        receipt.write_text("orca|github-listing|macos-aarch64|1.2.3|"
                           "https://github.com/stablyai/orca/releases/download/v1.2.3/orca-macos-arm64.dmg|"
                           f"sha256:{leaf}@https://example.invalid/digest|1.2.3|2026-11-01T00:00:00Z|{leaf}\n")
        before = receipt.read_bytes()
        self.env["CLI_VERSION"] = "1.2.3"
        info.write_bytes(plistlib.dumps({"CFBundleShortVersionString": "1.2.3"}))
        self.assertIn("orca macos desktop 1.2.3 bundled-cli 1.2.3", self.invoke("status"))

        info.write_bytes(plistlib.dumps({"CFBundleShortVersionString": "1.2.4"}))
        self.assertIn("CLI version 1.2.3 differs from expected 1.2.4", self.invoke("status", success=False))
        self.env["CLI_VERSION"] = "1.2.4"
        report = self.invoke("status")
        self.assertIn("desktop 1.2.4 bundled-cli 1.2.4", report)
        self.assertIn("recorded 1.2.3", report)
        launcher = self.home / ".local/bin/orca"
        launcher.unlink()
        self.assertIn("missing or unhealthy", self.invoke("status", success=False))
        self.assertFalse(launcher.exists())
        self.assertIn("Preserving newer desktop 1.2.4", self.invoke("update"))
        self.assertTrue(os.access(launcher, os.X_OK))
        launcher.unlink()
        (self.home / "offline").touch()
        self.assertIn("1.2.4", self.invoke("install"))
        self.assertEqual(subprocess.check_output([launcher, "--version"], env=self.env, text=True).strip(), "1.2.4")
        self.assertEqual(hashlib.sha256(cli.read_bytes()).hexdigest(), leaf)
        (self.home / "unsigned").touch()
        self.invoke("status", success=False)
        (self.home / "unsigned").unlink()
        cli.write_text('#!/bin/sh\ntouch "$HOME/ran-replacement"\n')
        self.invoke("status", success=False)
        self.assertFalse((self.home / "ran-replacement").exists())
        self.assertEqual(receipt.read_bytes(), before)
        self.assertFalse((self.home / "gui-launched").exists())

    def test_wsl_refuses_standalone_install_and_checks_desktop_bridge(self):
        env = {k: v for k, v in self.env.items()
               if k not in ("WSL_DISTRO_NAME", "WSL_INTEROP", "DEPLOY_PLATFORM")}
        env.update(HOME=str(self.home), DEPLOY_HOME=str(self.home),
                   PATH=f"{self.home}:{os.environ['PATH']}")
        uname = self.home / "uname"
        uname.write_text("""#!/bin/sh
case "$1" in
    -s) echo Linux ;;
    -r) echo 6.6.87.2-microsoft-standard-WSL2 ;;
    -m) echo x86_64 ;;
esac
""")
        uname.chmod(0o755)
        for action in ("install", "update"):
            with self.subTest(action=action):
                self.assertIn("Orca desktop WSL CLI bridge",
                              self.invoke(action, success=False, env=env))
        self.assertFalse((self.home / ".local").exists())
        self.assertFalse((self.home / "download").exists())
        self.assertIn("not registered",
                      self.invoke("status", success=False, env=env))

        launcher = self.home / ".local/bin/orca-ide"
        bridge = self.home / ".local/share/orca/orca-wsl-bridge.ps1"
        launcher.parent.mkdir(parents=True)
        bridge.parent.mkdir(parents=True)
        launcher.write_text("""#!/bin/sh
# Orca managed WSL CLI launcher
test "$*" = --version || exit 1
echo "$TEST_VERSION"
exit "$TEST_EXIT"
""")
        launcher.chmod(0o755)
        bridge.write_text("# Orca managed WSL CLI PowerShell bridge\n")
        env.update(TEST_VERSION="1.4.323\r", TEST_EXIT="0")
        self.assertIn("orca wsl-cli 1.4.323", self.invoke("status", env=env))
        for output, code in (("private-output 1.4.323", "0"), ("", "0"), ("1.4.323", "1")):
            with self.subTest(output=output, code=code):
                env.update(TEST_VERSION=output, TEST_EXIT=code)
                error = self.invoke("status", env=env, success=False)
                self.assertIn("WSL CLI version", error)
                self.assertNotIn("private-output", error)
        bridge.write_text("device-owned\n")
        self.assertIn("preserving unmanaged",
                      self.invoke("status", success=False, env=env))


class StateTests(unittest.TestCase):
    def test_project_state_is_ignored_in_another_repository(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(["git", "init", "-q", directory], check=True)
            subprocess.run(["git", "-C", directory, "-c",
                            f"core.excludesFile={SOURCE / 'dot_config/git/ignore'}",
                            "check-ignore", "-q", ".herdr/PROJECT_STATE.md"], check=True)


@unittest.skipUnless(platform.system() in {"Linux", "Darwin"}, "Unix worker launcher")
class WorkerTests(unittest.TestCase):
    cli = "orca-ide" if platform.system() == "Linux" else "orca"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.log = self.home / "calls"
        if jq := shutil.which("jq"):
            (self.home / "jq").symlink_to(jq)
        self.env = {
            "HOME": str(self.home),
            "PATH": str(self.home),
            "CREATE_REPLY": '{"result":{"terminal":{"handle":"term_123"}}}',
            "WAIT_REPLY": '{"result":{"wait":{"handle":"term_123","condition":"tui-idle",'
                          '"satisfied":true,"status":"running"}}}',
        }
        for name in (self.cli, "dotfiles-magpie"):
            stub = self.home / name
            stub.write_text("""#!/bin/bash
{ printf '%q ' "${0##*/}" "$@"; echo; } >> "$HOME/calls"
if [ "${0##*/}" = dotfiles-magpie ] && [ "$1" = status ]; then
    if [ -n "${MAGPIE_STATUS_OUT:-}" ]; then printf '%s\\n' "$MAGPIE_STATUS_OUT"; fi
    if [ "${MAGPIE_STATUS_FAIL:-0}" = 1 ]; then exit 1; fi
    exit 0
fi
case "$1 $2" in
    "terminal create") echo "$CREATE_REPLY" ;;
    "terminal wait") echo "$WAIT_REPLY" ;;
    "orchestration worker-start") echo '{"result":"receipt"}' ;;
esac
if [ "$FAIL" = "$1 $2" ]; then exit 1; fi
""")
            stub.chmod(0o755)

    def worker(self, *args, success=True, **env):
        self.log.write_text("")
        result = subprocess.run(
            ["/bin/bash", SOURCE / "deployment/orca/worker.sh", *args],
            env={**self.env, **env},
            text=True, capture_output=True, timeout=10, check=False,
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        self.calls = [shlex.split(line) for line in self.log.read_text().splitlines()]
        return result.stdout

    def test_native_worker_uses_only_selected_agent_and_model(self):
        for client, model in (("pi", "magpie/group/workhorse"),
                              ("opencode", "magpie/group/workhorse"),
                              ("claude", "group/workhorse"),
                              ("codex", "gpt-6.1-terra")):
            with self.subTest(client=client):
                start = [self.cli, "orchestration", "worker-start", "--task", "task_demo",
                         "--worktree", "current", "--agent", client, "--model", model,
                         "--full", "--json"]
                self.assertEqual(shlex.split(self.worker("task_demo", client)), start)
                self.assertEqual(self.calls, [])
                self.worker("--start", "task_demo", client)
                self.assertEqual(self.calls[-1], start)
                self.assertEqual(["dotfiles-magpie", "status"] in self.calls, client != "codex")

    def test_invalid_ids_and_implicit_profiles_stop_before_preflight(self):
        for args in (("", "codex"), ("--help", "pi"), ("task;echo", "mcode"),
                     ("task_demo", "magpie"), ("task_demo", "codex", "-p", "magpie")):
            with self.subTest(args=args):
                self.assertFalse(self.worker("--start", *args, success=False))
                self.assertEqual(self.calls, [])

    def test_preflight_accepts_healthy_worker_route_when_full_status_fails(self):
        output = "\n".join((
            "gateway|http://127.0.0.1:3425|answers",
            "group|workhorse|minimax-cn/MiniMax-M3.1-Flash:max",
            "wiring|pi|group/workhorse",
            "route|auto-gpt-6-1-sol|not published as auto/gpt-6.1-sol",
        ))
        self.worker("--start", "task_demo", "pi", MAGPIE_STATUS_FAIL="1",
                    MAGPIE_STATUS_OUT=output)
        self.assertIn(["dotfiles-magpie", "status"], self.calls)
        for broken in (
            output.replace("|answers", "|does not answer"),
            output.replace("group|workhorse|minimax-cn/MiniMax-M3.1-Flash:max",
                           "group|workhorse|missing"),
            output.replace("wiring|pi|group/workhorse", "wiring|pi|drift"),
        ):
            with self.subTest(output=broken):
                self.worker("--start", "task_demo", "pi", success=False,
                            MAGPIE_STATUS_FAIL="1", MAGPIE_STATUS_OUT=broken)

    @unittest.skipUnless(shutil.which("jq"), "jq required for terminal dispatch")
    def test_explicit_terminal_routes_preview_and_dispatch(self):
        wait = [self.cli, "terminal", "wait", "--terminal", "term_123", "--for", "tui-idle",
                "--timeout-ms", "30000", "--json"]
        dispatch = [self.cli, "orchestration", "worker-start", "--task", "task_demo",
                    "--terminal", "term_123", "--full", "--json"]
        for client, command in (
            ("mcode", "exec mcode --model custom_provider:magpie/group~workhorse"),
            ("codex-magpie", "exec codex -p magpie --model group/workhorse"),
        ):
            with self.subTest(client=client):
                create = [self.cli, "terminal", "create", "--worktree", "current",
                          "--command", command, "--json"]
                preview = self.worker("task_demo", client)
                self.assertEqual(self.calls, [])
                self.assertEqual(preview.count("TERMINAL_HANDLE"), 2)
                commands = preview.replace("TERMINAL_HANDLE", "term_123").splitlines()
                self.assertEqual([shlex.split(line) for line in commands],
                                 [create, wait, dispatch])
                self.assertEqual(self.worker("--start", "task_demo", client), '{"result":"receipt"}\n')
                self.assertIn(["dotfiles-magpie", "status"], self.calls)
                self.assertEqual(self.calls[-3:], [create, wait, dispatch])

    @unittest.skipUnless(shutil.which("jq"), "jq required for terminal dispatch")
    def test_terminal_failures_never_guess_a_handle_or_retry_a_dispatch(self):
        for env, expected in (
            ({"FAIL": "terminal create"}, ["create"]),
            ({"CREATE_REPLY": "{}"}, ["create"]),
            ({"CREATE_REPLY": '{"result":{"terminal":{"handle":"--help"}}}'}, ["create"]),
            ({"CREATE_REPLY": self.env["CREATE_REPLY"] * 2}, ["create"]),
            ({"FAIL": "terminal wait"}, ["create", "wait"]),
            ({"WAIT_REPLY": self.env["WAIT_REPLY"].replace("true", "false")}, ["create", "wait"]),
            ({"WAIT_REPLY": self.env["WAIT_REPLY"].replace("123", "456")}, ["create", "wait"]),
            ({"FAIL": "orchestration worker-start"}, ["create", "wait", "worker-start"]),
        ):
            with self.subTest(env=env):
                self.worker("--start", "task_demo", "codex-magpie", success=False, **env)
                actions = [call[2] for call in self.calls
                           if call[1] == "terminal" or call[1:3] == ["orchestration", "worker-start"]]
                self.assertEqual(actions, expected)


@unittest.skipUnless(platform.system() == "Windows" and POWERSHELL and CSC.exists(),
                     "native Windows Orca adapter")
class WindowsAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = tempfile.TemporaryDirectory(prefix="dotfiles-orca-tools-")
        cls.cli = Path(cls.tools.name) / "orca.exe"
        source = Path(cls.tools.name) / "orca.cs"
        source.write_text("""using System;
class Program {
    static int Main(string[] args) {
        string version = Environment.GetEnvironmentVariable("ORCA_FAKE_VERSION") ?? "1.2.3";
        bool chat = args.Length >= 2 && (args[0] == "bot" || (args[0] == "agent" && args[1] != "installed"));
        string probe = chat ? (args[0] == "bot" && args[1] == "list" ? "bots" : args[1]) : args[0];
        string trace = Environment.GetEnvironmentVariable("FIXTURE_TRACE");
        if (chat) System.IO.File.AppendAllText(trace, String.Join("\\t", args) + "\\n");
        bool fail = probe == Environment.GetEnvironmentVariable("FIXTURE_FAIL_PROBE");
        if (fail && args[0] != "status") {
            Console.Error.WriteLine("private-diagnostic");
            Console.WriteLine("private-output");
            return 1;
        }
        if (args.Length == 1 && args[0] == "--version") {
            Console.WriteLine("orca " + version);
            return 0;
        }
        if (args.Length == 2 && args[0] == "serve" && args[1] == "--help") return 0;
        string command = String.Join(" ", args);
        if (command == "status --environment local --json" || command == "agent installed --environment local --json") {
            Console.WriteLine(Environment.GetEnvironmentVariable(args[0] == "status" ? "FIXTURE_STATUS" : "FIXTURE_AGENTS"));
            return fail ? 1 : 0;
        }
        if (chat) {
            string reply = Environment.GetEnvironmentVariable("FIXTURE_" + probe.ToUpperInvariant());
            if (args[1] == "send" && args.Length == 7) {
                var nonce = System.Text.RegularExpressions.Regex.Match(args[3], "ORCA-[0-9a-f-]{36}");
                System.IO.File.WriteAllText(trace + ".nonce", nonce.Value);
            }
            if (args[1] == "show") {
                reply = reply.Replace("@nonce@", System.IO.File.ReadAllText(trace + ".nonce"));
            }
            Console.WriteLine(reply);
            return 0;
        }
        if (args.Length == 3 && args[0] == "host" && args[1] == "list" && args[2] == "--json") {
            Console.WriteLine(Environment.GetEnvironmentVariable("FIXTURE_HOSTS"));
            return 0;
        }
        return 2;
    }
}
""")
        built = subprocess.run([str(CSC), "/nologo", f"/out:{cls.cli}", str(source)],
                               capture_output=True, text=True, timeout=60, check=False)
        if built.returncode:
            raise RuntimeError(built.stdout + built.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tools.cleanup()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-orca-win-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.local = self.root / "local"
        self.home.mkdir()
        self.local.mkdir()
        self.install_dir = self.root / "Orca Install"
        self.log = self.root / "setup.log"
        self.env = os.environ.copy()
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home),
                        LOCALAPPDATA=str(self.local),
                        PROCESSOR_ARCHITECTURE="AMD64",
                        FIXTURE_CLI=str(self.cli), FIXTURE_LOG=str(self.log),
                        FIXTURE_VERSION="1.2.3", FIXTURE_DIGEST=hashlib.sha256(b"installer").hexdigest(),
                        ORCA_FAKE_VERSION="1.2.3", ORCA_GUI_VERSION="1.2.3")
        self.env.pop("PROCESSOR_ARCHITEW6432", None)

    def harness(self):
        fixture = self.root / "fixture"
        (fixture / "orca").mkdir(parents=True)
        shutil.copy2(SOURCE / "deployment/orca.ps1", fixture / "orca.ps1")
        shutil.copy2(SOURCE / "deployment/orca/releases.tsv", fixture / "orca/releases.tsv")
        (fixture / "windows-releases.ps1").write_text("""function Read-ReleasePolicy([string]$Path) { return @() }
function Get-ReleaseRow($Rows, [string]$Component, [string]$Target) { return [pscustomobject]@{} }
function Get-ReleasePolicyVersion($Row) { return $env:FIXTURE_VERSION }
function Get-ReleaseCandidate($Row, [string]$Version) {
    return [pscustomobject]@{
        status = 'cold'; reason = ''
        artifact = 'https://example.invalid/orca-windows-setup.exe'
        digest = $env:FIXTURE_DIGEST
    }
}
function Save-ReleaseDownload([string]$Url, [string]$Destination) {
    if ($env:FIXTURE_FAIL_DOWNLOAD -eq '1' -and -not [IO.File]::Exists($env:FIXTURE_DOWNLOAD_MARKER)) {
        [IO.File]::WriteAllText($env:FIXTURE_DOWNLOAD_MARKER, 'failed')
        [IO.File]::WriteAllBytes($Destination, [Text.Encoding]::UTF8.GetBytes('partial'))
        throw 'simulated transport EOF'
    }
    [IO.File]::WriteAllBytes($Destination, [Text.Encoding]::UTF8.GetBytes('installer'))
}
function Test-ReleaseVersionAdvances([string]$Candidate, [string]$Accepted) {
    return ([version]$Candidate -gt [version]$Accepted)
}
""")
        script = fixture / "run.ps1"
        script.write_text("""$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0
function Get-ItemProperty {
    param($Path, $Name, $ErrorAction)
    if ($env:FIXTURE_REGISTERED) {
        [pscustomobject]@{ DisplayName = 'Orca'; DisplayIcon = (Join-Path $env:FIXTURE_INSTALL_DIR 'Orca.exe')
                           DisplayVersion = $env:ORCA_FAKE_VERSION }
    }
}
function Get-AuthenticodeSignature([string]$FilePath) {
    return [pscustomobject]@{ Status = 'Valid' }
}
function Start-Process {
    param([string]$FilePath, [string]$ArgumentList, [switch]$Wait, [switch]$PassThru)
    [IO.File]::AppendAllText($env:FIXTURE_LOG, $ArgumentList + "`n")
    $prefix = '/S /D='
    if (-not $ArgumentList.StartsWith($prefix, [StringComparison]::Ordinal)) {
        throw "unexpected setup arguments: $ArgumentList"
    }
    $installDir = $ArgumentList.Substring($prefix.Length)
    $dest = Join-Path $installDir 'resources/bin/orca.exe'
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($dest)) | Out-Null
    [IO.File]::WriteAllText((Join-Path $installDir 'Orca.exe'), 'desktop')
    [IO.File]::Copy($env:FIXTURE_CLI, $dest, $true)
    return [pscustomobject]@{ ExitCode = 0 }
}
& (Join-Path $PSScriptRoot 'orca.ps1') -Action $env:FIXTURE_ACTION -InstallDir $env:FIXTURE_INSTALL_DIR
""")
        return script

    def run_adapter(self, action, *extra, env=None, script=None):
        environment = dict(self.env)
        if env:
            environment.update(env)
        arguments = [POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive", "-File",
                     str(script or SOURCE / "deployment/orca.ps1"), "-Action", action,
                     "-InstallDir", str(self.install_dir), *extra]
        return subprocess.run(arguments, env=environment, cwd=SOURCE, capture_output=True,
                              text=True, timeout=60, check=False)

    def test_silent_install_records_and_reuses_the_verified_cli(self):
        fixture = self.harness()
        installed = self.run_adapter("install", script=fixture,
                                     env={"FIXTURE_ACTION": "install",
                                          "FIXTURE_INSTALL_DIR": str(self.install_dir)})
        self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
        self.assertEqual(self.log.read_text().splitlines(), ["/S /D=" + str(self.install_dir)])
        self.assertIn("Orca 1.2.3", installed.stdout)
        record = json.loads((self.home / ".local/state/dotfiles/orca-installation.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(record["version"], "1.2.3")
        self.assertEqual(record["cli"], str(self.install_dir / "resources/bin/orca.exe"))
        self.assertEqual(record["sha256"], self.env["FIXTURE_DIGEST"])

        checked = self.run_adapter("status", script=fixture,
                                   env={"FIXTURE_ACTION": "status",
                                        "FIXTURE_INSTALL_DIR": str(self.install_dir)})
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn("Orca 1.2.3", checked.stdout)
        self.assertIn("desktop unverified", checked.stdout)
        newer = self.run_adapter("update", script=fixture, env={
            "FIXTURE_ACTION": "update", "FIXTURE_INSTALL_DIR": str(self.install_dir),
            "FIXTURE_REGISTERED": "1", "ORCA_FAKE_VERSION": "1.2.5", "FIXTURE_VERSION": "1.2.4",
        })
        self.assertEqual(newer.returncode, 0, newer.stdout + newer.stderr)
        self.assertIn("desktop 1.2.5", newer.stdout)
        self.assertEqual(self.log.read_text().splitlines(), ["/S /D=" + str(self.install_dir)])

    def test_retries_an_interrupted_installer_download(self):
        fixture = self.harness()
        marker = self.root / "download-failed"
        installed = self.run_adapter("install", script=fixture,
                                     env={"FIXTURE_ACTION": "install",
                                          "FIXTURE_FAIL_DOWNLOAD": "1",
                                          "FIXTURE_DOWNLOAD_MARKER": str(marker),
                                          "FIXTURE_INSTALL_DIR": str(self.install_dir)})
        self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
        self.assertEqual(marker.read_text(), "failed")
        self.assertIn("Orca 1.2.3", installed.stdout)
        self.assertTrue((self.install_dir / "resources/bin/orca.exe").exists())

    def host_fixture(self):
        cli = self.install_dir / "resources/bin/orca.exe"
        cli.parent.mkdir(parents=True)
        shutil.copy2(self.cli, cli)
        (self.install_dir / "Orca.exe").write_text("desktop")
        receipt = self.home / ".local/state/dotfiles/orca-installation.json"
        receipt.parent.mkdir(parents=True)
        receipt.write_text(json.dumps({"component": "orca", "version": "1.2.3", "cli": str(cli)}))
        wrapper = self.root / "probe.ps1"
        wrapper.write_text(r"""param($Action, $InstallDir, $HostsFile, [switch]$Configure, [switch]$RequireRegistered)
$ErrorActionPreference = 'Stop'
function Invoke-RestMethod {
    param($Uri, $Method, $TimeoutSec, $MaximumRedirection)
    if ($Uri -cne 'http://127.0.0.1:3425/v1/models' -or $Method -ne 'GET' -or
        $MaximumRedirection -ne 0 -or $TimeoutSec -le 0 -or !$env:FIXTURE_GATEWAY) { throw 'unexpected gateway' }
    return ($env:FIXTURE_GATEWAY | ConvertFrom-Json)
}
if ($env:FIXTURE_ANSWER) {
    function Read-Host($Prompt) {
        [IO.File]::AppendAllText($env:FIXTURE_TRACE, "host`tconfirm`n")
        Write-Host $Prompt
        return $env:FIXTURE_ANSWER
    }
}
function Get-ItemProperty {
    param($Path, $Name, $ErrorAction)
    if ($Path -eq 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*') {
        [pscustomobject]@{ DisplayName = 'Orca'; DisplayIcon = 'C:\Other\Orca.exe,0'; DisplayVersion = '9.9.9' }
        [pscustomobject]@{ DisplayName = 'Orca'; DisplayIcon = "$InstallDir\Orca.exe,0"; DisplayVersion = $env:ORCA_GUI_VERSION }
        return
    }
    if ($Path -ne 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss\*') { throw 'unexpected registry read' }
    [pscustomobject]@{ DistributionName = 'Ubuntu'; Version = 2 }
    [pscustomobject]@{ DistributionName = 'Legacy'; Version = 1 }
    [pscustomobject]@{ DistributionName = 'docker-desktop'; Version = 2 }
}
& $env:FIXTURE_ADAPTER @PSBoundParameters
""")
        self.env["FIXTURE_ADAPTER"] = str(SOURCE / "deployment/orca.ps1")
        self.env["FIXTURE_HOSTS"] = json.dumps({"ok": True, "result": {"hosts": [
            {"kind": "local", "id": "local", "name": "this machine"},
            {"kind": "ssh", "id": "ssh-1", "name": "gpu", "connected": False},
            {"kind": "environment", "id": "wsl:ubuntu", "name": "renamed"},
            {"kind": "environment", "id": "another", "name": "private-host"},
        ]}})
        return wrapper

    def test_status_distinguishes_desktop_cli_and_receipt(self):
        wrapper = self.host_fixture()
        receipt = self.home / ".local/state/dotfiles/orca-installation.json"
        original = receipt.read_bytes()
        mismatch = self.run_adapter("status", script=wrapper, env={"ORCA_GUI_VERSION": "1.2.4"})
        self.assertNotEqual(mismatch.returncode, 0)
        self.assertIn("desktop 1.2.4", mismatch.stderr)
        self.assertIn("CLI 1.2.3", mismatch.stderr)
        newer = self.run_adapter("status", script=wrapper,
                                 env={"ORCA_GUI_VERSION": "1.2.4", "ORCA_FAKE_VERSION": "1.2.4"})
        self.assertEqual(newer.returncode, 0, newer.stderr)
        self.assertIn("desktop 1.2.4", newer.stdout)
        self.assertIn("CLI 1.2.4", newer.stdout)
        self.assertIn("recorded 1.2.3", newer.stdout)
        older = self.run_adapter("status", script=wrapper,
                                 env={"ORCA_GUI_VERSION": "1.2.2", "ORCA_FAKE_VERSION": "1.2.2"})
        self.assertNotEqual(older.returncode, 0)
        self.assertIn("expected release 1.2.3", older.stderr)
        (self.install_dir / "Orca.exe").unlink()
        missing = self.run_adapter("status", script=wrapper)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("missing desktop", missing.stderr)
        self.assertEqual(receipt.read_bytes(), original)
        self.assertFalse(self.log.exists())

    def dispatch_fixture(self):
        wrapper = self.host_fixture()
        self.trace = self.root / "agent.log"
        self.env.update(FIXTURE_TRACE=str(self.trace), ORCA_FAKE_VERSION="1.4.323", ORCA_GUI_VERSION="1.4.323",
                        FIXTURE_GATEWAY=json.dumps({"data": [{
                            "id": "minimax-cn/DeepSeek-Flash", "display_name": "DeepSeek V4.1 Flash 1214",
                            "reasoning_levels": ["low", "high", "max"], "tool_call": True,
                        }]}),
                        FIXTURE_STATUS=json.dumps({"ok": True, "result": {
                            "app": {"running": True},
                            "runtime": {"state": "ready", "reachable": True, "appVersion": "1.4.323"},
                        }}),
                        FIXTURE_AGENTS=json.dumps({"ok": True, "result": {"agents": [
                            {"id": "opencode", "name": "OpenCode", "default": False},
                            {"id": "codex", "name": "private-agent", "default": True},
                        ]}}),
                        FIXTURE_MODELS=json.dumps({"ok": True, "result": {"agent": "opencode", "models": [
                            {"id": "private-model"},
                            {"id": "orca-minimax/minimax-cn/DeepSeek-Flash",
                             "label": "MiniMax via Magpie / DeepSeek V4.1 Flash 1214",
                             "efforts": [{"value": "high"}, {"value": "max"}]},
                        ]}}))
        return wrapper

    def test_feishu_approval_exempts_only_orca_help(self):
        policy = SOURCE / "deployment/orca/feishu-dispatch.opencode.jsonc"
        config = json.loads(policy.read_text())
        self.assertEqual(config["model"], "orca-minimax/minimax-cn/DeepSeek-Flash")
        rules = config["permissions"]
        allow = [(r["action"], r["resource"]) for r in rules if r["effect"] == "allow"]
        self.assertEqual(allow, [("shell", "orca --help")])
        for action in ("shell", "edit"):
            effects = [r["effect"] for r in rules if r["action"] == action]
            self.assertEqual(effects[0], "ask")
            self.assertIn({"action": action, "resource": "*", "effect": "ask"}, rules)

    @unittest.skipUnless(shutil.which("node"), "Node is needed for the OpenCode tool test")
    def test_feishu_monitor_runs_only_the_reviewed_pair_without_shell_arguments(self):
        bot = self.home / ".orca/bots/feishu-dispatch"
        bot.mkdir(parents=True)
        (bot / "SOUL.md").write_text("device instructions")
        policy = SOURCE / "deployment/orca/feishu-dispatch.opencode.jsonc"
        shutil.copyfile(policy, bot / "opencode.jsonc")
        monitor = self.root / "monitor with spaces"
        monitor.mkdir()
        (bot / "status.cmd").write_text("@echo wrong directory\n")
        (monitor / "status.cmd").write_text("@echo off\necho checked>>calls.txt\necho fresh snapshot\n")
        (monitor / "snapshot.sh").write_text("fixture\n")
        install = [POWERSHELL, "-NoProfile", "-NonInteractive", "-File",
                   str(SOURCE / "deployment/orca/bind-herdr-status.ps1"), "-MonitorDirectory", str(monitor)]

        def bind():
            return subprocess.run(install, env=self.env, capture_output=True, text=True, timeout=20)

        for _ in range(2):
            bound = bind()
            self.assertEqual(bound.returncode, 0, bound.stderr)
        self.assertEqual((bot / "SOUL.md").read_text(), "device instructions")
        self.assertEqual((bot / "opencode.jsonc").read_bytes(), policy.read_bytes())
        plugin = bot / ".opencode/plugins/herdr-status.js"
        script = """
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
const code = await readFile('.opencode/plugins/herdr-status.js', 'utf8')
const { default: plugin } = await import('data:text/javascript,' + encodeURIComponent(code))
let tool
await plugin.setup({location: {directory: process.cwd()}, tool: {
    transform: register => register({add: entry => {tool = entry}})
}})
assert.equal(tool.name, 'herdr_status')
await assert.rejects(tool.execute({command: 'ignored'}, {}), /no arguments/)
console.log((await tool.execute({}, {})).content)
"""

        def status():
            return subprocess.run(["node", "--input-type=module", "-e", script], cwd=bot,
                                  env=self.env, capture_output=True, text=True, timeout=15)

        for _ in range(2):
            result = status()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "fresh snapshot")
        for filename in ("status.cmd", "snapshot.sh"):
            file = monitor / filename
            original = file.read_bytes()
            file.write_bytes(original + b"\n")
            self.assertNotEqual(bind().returncode, 0)
            failed = status()
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("Monitor changed", failed.stderr)
            file.write_bytes(original)
        self.assertEqual((monitor / "calls.txt").read_text().splitlines(), ["checked", "checked"])
        plugin.write_text("device-owned plugin")
        self.assertNotEqual(bind().returncode, 0)
        self.assertEqual(plugin.read_text(), "device-owned plugin")

    def test_owner_dispatch_installs_only_the_bound_tools_and_preserves_approvals(self):
        source = SOURCE / "deployment/orca"
        bot = self.home / ".orca/bots/feishu-dispatch"
        config = bot / ".opencode"
        config.mkdir(parents=True)
        (bot / "SOUL.md").write_text("personal rules")
        (bot / "opencode.jsonc").write_text("existing approvals")
        (config / "opencode.jsonc").write_text("personal commands")
        session = "ses_test_owner_opaque"

        def install(owner=session, destination="worker@127.0.0.1"):
            return subprocess.run(
                [POWERSHELL, "-NoProfile", "-NonInteractive", "-File", str(source / "bind-owner-dispatch.ps1"),
                 "-OwnerSessionId", owner, "-SshTarget", destination, "-SshPort", "2222"],
                env=self.env, capture_output=True, text=True, timeout=20,
            )

        self.assertNotEqual(install(destination="worker@another-host").returncode, 0)
        binding = config / "owner-dispatch.json"
        self.assertFalse(binding.exists())
        for _ in range(2):
            run = install()
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertNotIn(session, run.stdout)
        original = binding.read_bytes()
        self.assertEqual(json.loads(original), {
            "ownerSessionSha256": hashlib.sha256(session.encode()).hexdigest(),
            "sshTarget": "worker@127.0.0.1", "sshPort": 2222,
            "herdrPromptSha256": hashlib.sha256((source / "herdr-prompt.sh").read_bytes()).hexdigest(),
            "herdrSessionsSha256": hashlib.sha256((source / "herdr-sessions.py").read_bytes()).hexdigest(),
        })
        self.assertEqual((bot / "SOUL.md").read_text(), "personal rules")
        self.assertEqual((bot / "opencode.jsonc").read_text(), "existing approvals")
        self.assertEqual((config / "opencode.jsonc").read_text(), "personal commands")
        plugin = config / "plugins/owner-dispatch.js"
        self.assertEqual(plugin.read_bytes(), (source / plugin.name).read_bytes())
        self.assertNotEqual(install(owner="ses_someone_else").returncode, 0)
        self.assertEqual(binding.read_bytes(), original)
        for filename in ("herdr-prompt.sh", "herdr-sessions.py"):
            script = config / filename
            saved = (source / filename).read_bytes()
            self.assertEqual(script.read_bytes(), saved)
            script.write_text("personal edits")
            self.assertNotEqual(install().returncode, 0)
            self.assertEqual(script.read_text(), "personal edits")
            script.write_bytes(saved)

    @unittest.skipUnless(shutil.which("bash") and shutil.which("jq"), "Git Bash and jq required")
    def test_t9k_prompt_preflight_and_receipt_with_local_herdr(self):
        script = SOURCE / "deployment/orca/herdr-prompt.sh"
        task = "检查日志 $(echo unsafe) 'quote' & echo 2"
        payload = base64.b64encode(task.encode()).decode()
        fake = r"""
timeout() { shift; "$@"; }
herdr() {
  case "$*" in
    "session list --json")
      printf '{"sessions":[{"name":"default","running":%s}]}\n' "$RUNNING" ;;
    "--session default api snapshot")
      printf '{"result":{"snapshot":{"agents":%s}}}\n' "$AGENTS" ;;
    "--session default agent prompt "*)
      [[ $# == 6 ]] || exit 14
      printf '%s\n%s\n' "$5" "$6" >> sent
      printf '{"result":{"type":"agent_prompted","agent":{"pane_id":"%s"}}}\n' "$RETURNED" ;;
    *) exit 15 ;;
  esac
}
"""
        ready = {"pane_id": "wF:p2", "agent_status": "idle", "agent": "codex"}
        ref = {"agent": "codex", "kind": "id", "value": "current-session"}
        scoped = "wF:p2@" + hashlib.sha256(b"codex:id:current-session").hexdigest()[:12]
        for agents, running, returned, expected, *target in (
            ([ready], "false", "wF:p2", "REFUSED"),
            ([ready, ready], "true", "wF:p2", "REFUSED"),
            ([], "true", "wF:p2", "REFUSED"),
            ({"entry": ready}, "true", "wF:p2", "REFUSED"),
            ([dict(ready, agent_status="blocked")], "true", "wF:p2", "REFUSED"),
            ([dict(ready, agent_status="working")], "true", "wF:p2", "REFUSED"),
            ([dict(ready, agent="shell")], "true", "wF:p2", "REFUSED"),
            ([dict(ready, agent=["codex"])], "true", "wF:p2", "REFUSED"),
            ([ready], "true", "wF:p2", "SUBMITTED"),
            ([ready], "true", "w8:p3", "UNKNOWN"),
            ([dict(ready, agent_session=ref)], "true", "wF:p2", "SUBMITTED", scoped),
            ([dict(ready, agent_session=dict(ref, value="new-session"))], "true", "wF:p2", "STALE", scoped),
            ([dict(ready, agent_session=dict(ref, value="current-session\n"))], "true", "wF:p2", "STALE", scoped),
            ([dict(ready, agent_session=dict(ref, value="current-\0session"))], "true", "wF:p2", "STALE", scoped),
            ([dict(ready, agent_session=dict(ref, agent="pi"))], "true", "wF:p2", "STALE", scoped),
            ([dict(ready, agent="pi", agent_session=dict(ref, agent="pi"))], "true", "wF:p2", "STALE", scoped),
            ([dict(ready, agent_session=dict(ref, kind="path"))], "true", "wF:p2", "STALE", scoped),
            ([dict(ready, agent_session=dict(ref, value="新-session"))], "true", "wF:p2", "SUBMITTED", "wF:p2@e2b6bfaf41ca"),
            ([ready], "true", "wF:p2", "STALE", scoped),
        ):
            with self.subTest(agents=agents, running=running, returned=returned):
                address = target[0] if target else "wF:p2"
                header = f"IFS=' ' read -r pane encoded\n{address} {payload}\n"
                with tempfile.TemporaryDirectory(dir=self.root) as directory:
                    result = subprocess.run(
                        ["bash", "--noprofile", "--norc", "-s"], cwd=directory,
                        env=dict(self.env, RUNNING=running, AGENTS=json.dumps(agents), RETURNED=returned),
                        input=(fake + header).encode() + script.read_bytes(),
                        capture_output=True, timeout=12,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.strip(), f"HERDR_{expected}".encode())
                    sent = Path(directory) / "sent"
                    if expected in ("REFUSED", "STALE"):
                        self.assertFalse(sent.exists())
                    else:
                        self.assertEqual(sent.read_text(encoding="utf-8").splitlines(), ["wF:p2", task])

    def test_dispatch_check_reports_only_local_prerequisites(self):
        wrapper = self.dispatch_fixture()
        receipt = self.home / ".local/state/dotfiles/orca-installation.json"
        original = receipt.read_bytes()
        checked = self.run_adapter("dispatch-check", script=wrapper)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn("recorded 1.2.3", checked.stdout)
        self.assertIn("Local Orca runtime ready. MiniMax via Magpie / DeepSeek V4.1 Flash 1214 (max) available.",
                      checked.stdout)
        self.assertIn("This local check does not test Feishu sign-in, owner-only DM delivery or ChatGPT Dot handoff.",
                      checked.stdout)
        self.assertNotIn("private-", checked.stdout + checked.stderr)
        self.assertEqual(self.trace.read_text().splitlines(),
                         ["agent\tmodels\t--agent\topencode\t--worktree\tname:Feishu Dispatch\t--environment\tlocal\t--json"])
        self.assertEqual(receipt.read_bytes(), original)
        self.assertFalse((self.home / ".orca").exists())
        self.assertFalse(self.log.exists())

    def test_dispatch_check_rejects_unready_or_malformed_status(self):
        wrapper = self.dispatch_fixture()
        for section, key, value in (("app", "running", False), ("runtime", "reachable", "true"),
                                    ("runtime", "state", "starting"), ("runtime", "appVersion", "1.2.3")):
            with self.subTest(field=key):
                status = json.loads(self.env["FIXTURE_STATUS"])
                status["result"][section][key] = value
                failed = self.run_adapter("dispatch-check", script=wrapper,
                                          env={"FIXTURE_STATUS": json.dumps(status)})
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("local Orca runtime", failed.stderr)

    def test_dispatch_check_rejects_invalid_or_private_replies(self):
        wrapper = self.dispatch_fixture()
        for overrides in ({"FIXTURE_STATUS": "[" + self.env["FIXTURE_STATUS"] + "]"},
                          {"FIXTURE_STATUS": '{"private-invalid-json":'},
                          {"FIXTURE_AGENTS": '{"ok":"true","result":{"agents":[{"id":"opencode"}]}}'},
                          {"FIXTURE_AGENTS": '{"ok":false,"error":"private-error"}'},
                          {"FIXTURE_AGENTS": '{"ok":true,"result":{"agents":{"id":"opencode"}}}'},
                          {"FIXTURE_AGENTS": '{"ok":true,"result":{"agents":[{"id":"opencode"},null]}}'},
                          {"FIXTURE_FAIL_PROBE": "--version"},
                          {"FIXTURE_FAIL_PROBE": "serve"},
                          {"FIXTURE_FAIL_PROBE": "status"},
                          {"FIXTURE_FAIL_PROBE": "agent"}):
            with self.subTest(overrides=overrides):
                failed = self.run_adapter("dispatch-check", script=wrapper, env=overrides)
                self.assertNotEqual(failed.returncode, 0)
                self.assertNotIn("private-", failed.stdout + failed.stderr)
                self.assertNotIn("runtime ready", failed.stdout)
        self.assertFalse((self.home / ".orca").exists())

    def test_dispatch_check_requires_the_opencode_id(self):
        wrapper = self.dispatch_fixture()
        reply = {"ok": True, "result": {"agents": [
            {"id": "codex", "name": "Codex", "default": True},
            {"id": "opencode$(Write-Output private-injection)", "name": "OpenCode"},
        ]}}
        missing = self.run_adapter("dispatch-check", script=wrapper, env={"FIXTURE_AGENTS": json.dumps(reply)})
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("OpenCode is not installed", missing.stderr)
        self.assertNotIn("private-injection", missing.stdout + missing.stderr)
        self.assertFalse(self.trace.exists())

    def test_dispatch_check_rejects_a_cached_listing_without_a_matching_gateway(self):
        wrapper = self.dispatch_fixture()
        model = json.loads(self.env["FIXTURE_GATEWAY"])["data"][0]
        for data in ([], [model, model], [dict(model, id="private-model")], [dict(model, tool_call=False)],
                     [dict(model, display_name="DeepSeek V4.1 Flash")], [dict(model, reasoning_levels=["high"])]):
            with self.subTest(data=data):
                failed = self.run_adapter("dispatch-check", script=wrapper,
                                          env={"FIXTURE_GATEWAY": json.dumps({"data": data})})
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("Magpie", failed.stderr)
                self.assertNotIn("private-model", failed.stdout + failed.stderr)
        stopped = self.run_adapter("dispatch-check", script=wrapper, env={"FIXTURE_GATEWAY": ""})
        self.assertNotEqual(stopped.returncode, 0)
        self.assertIn("Magpie", stopped.stderr)

    def test_dispatch_check_requires_the_exact_workhorse_and_effort(self):
        wrapper = self.dispatch_fixture()
        catalog = json.loads(self.env["FIXTURE_MODELS"])["result"]
        model = catalog["models"][1]
        for invalid in (dict(catalog, agent="codex"), dict(catalog, models=[model, model]),
                        dict(catalog, models=[dict(model, id="private-model")]),
                        dict(catalog, models=[dict(model, id="opencode-go/deepseek-v4.1-flash",
                                                   label="OpenCode Go / DeepSeek V4.1 Flash 1214")]),
                        dict(catalog, models=[dict(model, label="MiniMax via Magpie / DeepSeek V4.1 Flash")]),
                        dict(catalog, models=[dict(model, efforts=[{"value": "high"}])])):
            with self.subTest(catalog=invalid):
                failed = self.run_adapter("dispatch-check", script=wrapper, env={
                    "FIXTURE_MODELS": json.dumps({"ok": True, "result": invalid}),
                })
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("cannot verify MiniMax via Magpie / DeepSeek V4.1 Flash 1214 (max)", failed.stderr)
                self.assertNotIn("private-", failed.stdout + failed.stderr)

    def prompt_fixture(self):
        wrapper = self.dispatch_fixture()
        self.env["FIXTURE_ANSWER"] = "send"
        self.home_chat = "0ad07fe3-4225-4c66-800c-8cc9d5acf35a"
        self.dm = "ef440e56-387d-455d-b346-caada25a2943"
        self.folder = "folder:75dd5bea-8197-4745-a782-b17ad93a1f6b"
        self.session = "66bdf5f4-04a7-4263-9984-131a47fbe215"
        self.request = "dab75303-8f08-42d2-9d51-bd7a25898a25"
        chat = {"title": "Feishu Dispatch", "workspace": "Feishu Dispatch", "kind": "chat",
                "hostId": "local", "agent": "codex", "state": "done", "mainAgentState": "done",
                "orcaSessionId": self.home_chat, "worktreeId": self.folder, "lastAssistantMessage": "private-history"}
        replies = {
            "BOTS": {"bots": [{"name": "Feishu Dispatch", "agent": "opencode", "paused": False}]},
            "CHATS": {"chats": [{"id": self.dm, "home": False, "closed": False},
                                {"id": self.home_chat, "home": True, "closed": False}]},
            "LIST": {"truncated": False, "agents": [dict(chat, orcaSessionId=self.dm), chat]},
            "LAUNCH": {"worktreeId": self.folder, "outcome": {"kind": "structured", "sessionId": self.session}},
            "SEND": {"status": "accepted", "receipt": {
                "kind": "chat", "orcaSessionId": self.session, "requestId": self.request,
                "delivery": "admitted_submitted",
            }, "mutation": {"requestId": self.request, "replayed": False}},
            "WAIT": {"status": "done", "outcome": "success",
                     "requestId": self.request, "orcaSessionId": self.session},
            "SHOW": {"places": [dict(chat, title="private-title", agent="opencode", orcaSessionId=self.session,
                                     lastAssistantMessage=" @nonce@\n")]},
        }
        for key, result in replies.items():
            self.env["FIXTURE_" + key] = json.dumps({"ok": True, "result": result})
        return wrapper

    def test_dispatch_test_sends_one_fresh_local_prompt_and_verifies_the_reply(self):
        wrapper = self.prompt_fixture()
        prompts = []
        local = ["--environment", "local", "--json"]
        listing = json.loads(self.env["FIXTURE_LIST"])
        for title in ("Feishu Dispatch", "private-renamed-home"):
            listing["result"]["agents"][1]["title"] = title
            checked = self.run_adapter("dispatch-test", script=wrapper, env={"FIXTURE_LIST": json.dumps(listing)})
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            self.assertIn("Local MiniMax via Magpie / DeepSeek V4.1 Flash 1214 prompt verified.", checked.stdout)
            self.assertIn("new blank Feishu Dispatch side chat", checked.stdout)
            self.assertIn("MiniMax via Magpie / DeepSeek V4.1 Flash 1214 Max", checked.stdout)
            self.assertIn("Permissions to Ask for approval", checked.stdout)
            self.assertIn("Type 'send'", checked.stdout)
            self.assertIn("This local check does not test Feishu sign-in, owner-only DM delivery or ChatGPT Dot handoff.",
                          checked.stdout)
            for marker in ("private-", self.session, self.request, self.home_chat, self.dm, self.folder, "ORCA-"):
                self.assertNotIn(marker, checked.stdout + checked.stderr)
            calls = [line.split("\t") for line in self.trace.read_text().splitlines()]
            prompt = next(call[3] for call in calls if call[:2] == ["agent", "send"])
            self.assertEqual(calls, [
                ["agent", "models", "--agent", "opencode", "--worktree", "name:Feishu Dispatch", *local],
                ["bot", "list", *local], ["bot", "chats", "--bot", "Feishu Dispatch", "--all", *local],
                ["agent", "list", *local],
                ["agent", "launch", "--worktree", self.folder, "--surface", "chat", "--agent", "opencode",
                 "--model", "orca-minimax/minimax-cn/DeepSeek-Flash", "--effort", "max", "--focus", *local],
                ["host", "confirm"],
                ["agent", "send", self.session, prompt, *local],
                ["agent", "wait", self.request, "--timeout", "60", *local], ["agent", "show", self.session, *local],
            ])
            self.assertTrue(prompt.isascii())
            self.assertIn("Do not use tools or send external messages", prompt)
            self.assertRegex(prompt, r"ORCA-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$")
            prompts.append(prompt)
            self.trace.write_text("")
        self.assertNotEqual(*prompts)
        self.assertFalse(self.log.exists())

    dispatch_probes = "models bots chats list launch confirm send wait show".split()

    def assert_prompt_stops(self, wrapper, last_probe, **overrides):
        self.trace.write_text("")
        result = self.run_adapter("dispatch-test", script=wrapper, env=overrides)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("prompt verified", result.stdout)
        for marker in ("private-", self.session, self.request, self.home_chat, self.dm, self.folder, "ORCA-"):
            self.assertNotIn(marker, result.stdout + result.stderr)
        calls = ["bots" if line.startswith("bot\tlist\t") else line.split("\t")[1]
                 for line in self.trace.read_text().splitlines()]
        count = self.dispatch_probes.index(last_probe) + 1 if last_probe else 0
        self.assertEqual(calls, self.dispatch_probes[:count])
        self.assertFalse(self.log.exists())
        return result

    def test_dispatch_test_requires_interactive_confirmation_before_sending(self):
        wrapper = self.prompt_fixture()
        for answer in ("private-declined", "SEND", " "):
            with self.subTest(answer=answer):
                declined = self.assert_prompt_stops(wrapper, "confirm", FIXTURE_ANSWER=answer)
                self.assertIn("No prompt sent", declined.stderr)
        del self.env["FIXTURE_ANSWER"]  # Let the real -NonInteractive host reject Read-Host.
        unavailable = self.assert_prompt_stops(wrapper, "launch")
        self.assertIn("No prompt sent", unavailable.stderr)

    def test_dispatch_test_requires_the_workhorse_bot_and_one_open_home(self):
        wrapper = self.prompt_fixture()
        self.assert_prompt_stops(wrapper, "", ORCA_GUI_VERSION="1.4.322")
        self.assert_prompt_stops(wrapper, "", FIXTURE_FAIL_PROBE="status")
        self.assert_prompt_stops(wrapper, "", FIXTURE_AGENTS='{"ok":true,"result":{"agents":[]}}')
        self.assert_prompt_stops(wrapper, "models", FIXTURE_MODELS=self.env["FIXTURE_MODELS"].replace('"max"', '"high"'))
        catalog = json.loads(self.env["FIXTURE_MODELS"])["result"]
        for invalid in (dict(catalog, agent="codex"), dict(catalog, models=[catalog["models"][0]])):
            with self.subTest(catalog=invalid):
                self.assert_prompt_stops(wrapper, "models", FIXTURE_MODELS=json.dumps({"ok": True, "result": invalid}))
        bot = json.loads(self.env["FIXTURE_BOTS"])["result"]["bots"][0]
        for bots in ([bot, bot], [dict(bot, name="private-bot")], [dict(bot, agent="codex")],
                     [dict(bot, paused=True)], [dict(bot, paused="false")]):
            with self.subTest(bots=bots):
                self.assert_prompt_stops(wrapper, "bots", FIXTURE_BOTS=json.dumps({"ok": True, "result": {"bots": bots}}))
        dm, home = json.loads(self.env["FIXTURE_CHATS"])["result"]["chats"]
        for chats in ([dm], [home, dict(dm, home=True)], [dict(home, closed=True)], [dict(home, id="--private-id")]):
            with self.subTest(chats=chats):
                reply = {"ok": True, "result": {"chats": chats}}
                self.assert_prompt_stops(wrapper, "chats", FIXTURE_CHATS=json.dumps(reply))

    def test_dispatch_test_requires_the_idle_local_home_folder(self):
        wrapper = self.prompt_fixture()
        listing = json.loads(self.env["FIXTURE_LIST"])["result"]
        chat = listing["agents"][1]
        for invalid in (dict(listing, truncated=True), dict(listing, truncated="false"),
                        dict(listing, agents=[listing["agents"][0]]), dict(listing, agents=[chat, chat])):
            with self.subTest(listing=invalid):
                self.assert_prompt_stops(wrapper, "list", FIXTURE_LIST=json.dumps({"ok": True, "result": invalid}))
        for field, value in (("worktreeId", "folder:private-folder"), ("worktreeId", "repo:" + self.request),
                             ("workspace", "private-workspace"), ("kind", "terminal"),
                             ("hostId", "private-host"), ("state", "running"),
                             ("mainAgentState", "running"), ("orcaSessionId", "--private-option")):
            with self.subTest(field=field):
                invalid = dict(listing, agents=[dict(chat, **{field: value})])
                self.assert_prompt_stops(wrapper, "list", FIXTURE_LIST=json.dumps({"ok": True, "result": invalid}))

    def test_dispatch_test_never_sends_to_a_reused_or_unconfirmed_chat(self):
        wrapper = self.prompt_fixture()
        launch = json.loads(self.env["FIXTURE_LAUNCH"])["result"]
        outcome = launch["outcome"]
        for invalid in (dict(launch, worktreeId="folder:" + self.request),
                        dict(launch, outcome=dict(outcome, kind="terminal")),
                        dict(launch, outcome=dict(outcome, sessionId="--private-option")),
                        dict(launch, outcome=dict(outcome, sessionId=self.home_chat))):
            with self.subTest(launch=invalid):
                self.assert_prompt_stops(wrapper, "launch", FIXTURE_LAUNCH=json.dumps({"ok": True, "result": invalid}))
        for key in ("FIXTURE_CHATS", "FIXTURE_LIST"):
            with self.subTest(previous=key):
                self.assert_prompt_stops(wrapper, "launch", **{key: self.env[key].replace(self.dm, self.session.upper())})

    def test_dispatch_test_never_retries_or_exposes_cli_failures(self):
        wrapper = self.prompt_fixture()
        for step in self.dispatch_probes:
            if step == "confirm":
                continue
            with self.subTest(step=step):
                self.assert_prompt_stops(wrapper, step, FIXTURE_FAIL_PROBE=step)
        self.assert_prompt_stops(wrapper, "send", FIXTURE_SEND='{"private-invalid-json":')

    def test_dispatch_test_rejects_unconfirmed_or_replayed_sends(self):
        wrapper = self.prompt_fixture()
        sent = json.loads(self.env["FIXTURE_SEND"])["result"]
        receipt = sent["receipt"]
        mutation = sent["mutation"]
        for invalid in (dict(sent, status="rejected"), dict(sent, receipt=dict(receipt, kind="terminal")),
                        dict(sent, receipt=dict(receipt, delivery="queued")),
                        dict(sent, receipt=dict(receipt, orcaSessionId=self.request)),
                        dict(sent, receipt=dict(receipt, requestId="--private-option"),
                             mutation=dict(mutation, requestId="--private-option")),
                        dict(sent, mutation=dict(mutation, requestId=self.session)),
                        dict(sent, mutation=dict(mutation, replayed=True))):
            with self.subTest(sent=invalid):
                self.assert_prompt_stops(wrapper, "send", FIXTURE_SEND=json.dumps({"ok": True, "result": invalid}))

    def test_dispatch_test_requires_the_matching_completion_and_exact_fresh_reply(self):
        wrapper = self.prompt_fixture()
        completion = json.loads(self.env["FIXTURE_WAIT"])["result"]
        for field, value in (("status", "timed_out"), ("outcome", "failed"),
                             ("requestId", self.session), ("orcaSessionId", self.request)):
            with self.subTest(completion=field):
                invalid = dict(completion, **{field: value})
                self.assert_prompt_stops(wrapper, "wait",
                                         FIXTURE_WAIT=json.dumps({"ok": True, "result": invalid}))
        chat = json.loads(self.env["FIXTURE_SHOW"])["result"]["places"][0]
        for invalid in (dict(chat, orcaSessionId=self.request), dict(chat, hostId="private-host"),
                        dict(chat, agent="codex"), dict(chat, worktreeId="folder:" + self.request),
                        dict(chat, workspace="private-workspace"), dict(chat, mainAgentState="running"),
                        dict(chat, lastAssistantMessage="private-history"),
                        dict(chat, lastAssistantMessage="private-prefix @nonce@")):
            with self.subTest(reply=invalid):
                shown = {"ok": True, "result": {"places": [invalid]}}
                self.assert_prompt_stops(wrapper, "show", FIXTURE_SHOW=json.dumps(shown))

    def test_dispatch_actions_without_receipt_never_install(self):
        fixture = self.harness()
        for existing in (False, True):
            if existing:
                self.install_dir.mkdir()
            for action in ("dispatch-check", "dispatch-test"):
                with self.subTest(action=action, existing=existing):
                    absent = self.run_adapter(action, script=fixture,
                                              env={"FIXTURE_ACTION": action,
                                                   "FIXTURE_INSTALL_DIR": str(self.install_dir)})
                    self.assertNotEqual(absent.returncode, 0)
                    self.assertIn("no managed installation", absent.stderr)
                    self.assertEqual(self.install_dir.exists(), existing)
                    self.assertFalse(self.log.exists())
                    self.assertFalse((self.home / ".local").exists())

    def test_host_inventory_checks_local_registrations_without_connecting(self):
        wrapper = self.host_fixture()
        summary = self.run_adapter("hosts", script=wrapper)
        self.assertEqual(summary.returncode, 0, summary.stdout + summary.stderr)
        self.assertIn("1 SSH and 1 local WSL hosts", summary.stdout)
        self.assertNotIn("gpu", summary.stdout)
        self.assertNotIn("private-host", summary.stdout)
        hosts = self.root / "hosts.tsv"
        hosts.write_text("ssh|gpu\nwsl|Ubuntu\n")
        result = self.run_adapter("hosts", "-HostsFile", str(hosts), "-RequireRegistered", script=wrapper)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SSH gpu: registered", result.stdout)
        self.assertIn("WSL Ubuntu: registered", result.stdout)
        self.assertIn("WSL 2 distros: 1", result.stdout)
        self.assertNotIn("private-host", result.stdout + result.stderr)
        self.assertFalse((self.home / ".ssh").exists())
        hosts.write_text("ssh|private-host\nwsl|Legacy\nwsl|Missing\n")
        missing = self.run_adapter("hosts", "-HostsFile", str(hosts), "-RequireRegistered", script=wrapper)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("SSH private-host: pending", missing.stdout)
        self.assertIn("WSL Legacy: requires WSL 2", missing.stdout)
        self.assertIn("WSL Missing: not installed", missing.stdout)
        self.assertIn("Add WSL distro", missing.stdout)

        inventory = json.loads(self.env["FIXTURE_HOSTS"])
        inventory["result"]["hosts"].append({"kind": "ssh", "id": "ssh-2", "name": "GPU"})
        hosts.write_text("ssh|gpu\n")
        duplicate = self.run_adapter("hosts", "-HostsFile", str(hosts), "-RequireRegistered",
                                     script=wrapper, env={"FIXTURE_HOSTS": json.dumps(inventory)})
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertIn("SSH gpu: ambiguous name", duplicate.stdout)

    def test_hosts_publish_only_explicit_ssh_aliases_and_preserve_device_files(self):
        wrapper = self.host_fixture()
        hosts = self.root / "host choices.tsv"
        hosts.write_text("# Windows desktop\nssh|gpu\nssh|remote|remote.example.invalid|worker|2222\nwsl|Ubuntu\n")
        ssh = self.home / ".ssh"
        dry = self.run_adapter("hosts", "-HostsFile", str(hosts), script=wrapper)
        self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
        self.assertFalse(ssh.exists())
        args = ("hosts", "-HostsFile", str(hosts), "-Configure")
        configured = self.run_adapter(*args, script=wrapper)
        self.assertEqual(configured.returncode, 0, configured.stdout + configured.stderr)
        self.assertEqual((ssh / "config").read_text().strip(), "Include dotfiles-orca.conf")
        fragment = ssh / "dotfiles-orca.conf"
        content = fragment.read_bytes()
        self.assertIn("Host remote\n    HostName remote.example.invalid\n    User worker\n    Port 2222",
                      fragment.read_text())
        self.assertNotIn("Host gpu", fragment.read_text())
        self.assertIn("SSH remote: pending", configured.stdout)
        stamp = fragment.stat().st_mtime_ns
        device = b"Host local-box\r\n    HostName managed.elsewhere.invalid\r\n"
        (ssh / "config").write_bytes(device)
        repeat = self.run_adapter(*args, script=wrapper)
        self.assertEqual(repeat.returncode, 0, repeat.stdout + repeat.stderr)
        self.assertIn("Include dotfiles-orca.conf", repeat.stdout)
        self.assertEqual((ssh / "config").read_bytes(), device)
        self.assertEqual((fragment.read_bytes(), fragment.stat().st_mtime_ns), (content, stamp))
        hosts.write_text("ssh|remote|other.example.invalid|worker|22\n")
        updated = self.run_adapter(*args, script=wrapper)
        self.assertEqual(updated.returncode, 0, updated.stdout + updated.stderr)
        self.assertIn("HostName other.example.invalid", fragment.read_text())
        self.assertEqual((ssh / "config").read_bytes(), device)
        fragment.write_bytes(device)
        refused = self.run_adapter(*args, script=wrapper)
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(fragment.read_bytes(), device)

    def test_hosts_require_a_managed_cli_and_valid_inventory_before_writes(self):
        hosts = self.root / "hosts.tsv"
        hosts.write_text("ssh|gpu|gpu.example.invalid|user|22\n")
        args = ("hosts", "-HostsFile", str(hosts), "-Configure")
        absent = self.run_adapter(*args)
        self.assertNotEqual(absent.returncode, 0)
        self.assertIn("no managed installation", absent.stderr)
        self.assertFalse(self.install_dir.exists())
        wrapper = self.host_fixture()
        invalid = self.run_adapter(*args, script=wrapper, env={"FIXTURE_HOSTS": "private-invalid-output"})
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("cannot read the local Orca host list", invalid.stderr)
        self.assertNotIn("private-invalid-output", invalid.stdout + invalid.stderr)
        self.assertFalse((self.home / ".ssh").exists())

    def test_hosts_do_not_write_through_an_ssh_directory_junction(self):
        wrapper = self.host_fixture()
        hosts = self.root / "hosts.tsv"
        hosts.write_text("ssh|gpu|gpu.example.invalid|user|22\n")
        junction = ("New-Item -ItemType Junction -Path (Join-Path $env:USERPROFILE '.ssh') "
                    "-Value $env:LOCALAPPDATA -ErrorAction Stop | Out-Null")
        subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", junction],
                       env=self.env, check=True, timeout=30)
        try:
            refused = self.run_adapter("hosts", "-HostsFile", str(hosts), "-Configure", script=wrapper)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("reparse point", refused.stderr)
            self.assertFalse((self.local / "config").exists())
            self.assertFalse((self.local / "dotfiles-orca.conf").exists())
        finally:
            (self.home / ".ssh").rmdir()

    def test_hosts_validate_all_rows_before_publishing(self):
        wrapper = self.host_fixture()
        hosts = self.root / "hosts.tsv"
        for invalid in ("ssh|bad*|node|user|22", "ssh|test|bad address|user|22",
                        "ssh|test|node|user|65536", "ssh|GPU", "wsl|--exec", "ProxyCommand whoami"):
            with self.subTest(row=invalid):
                hosts.write_text(f"ssh|gpu|gpu.example.invalid|user|22\n{invalid}\n")
                result = self.run_adapter("hosts", "-HostsFile", str(hosts), "-Configure", script=wrapper)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("line 2", result.stderr)
                self.assertNotIn(invalid, result.stdout + result.stderr)
                self.assertFalse((self.home / ".ssh").exists())
        missing = self.run_adapter("hosts", "-Configure", script=wrapper)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("HostsFile", missing.stderr)
        self.assertFalse((self.home / ".ssh").exists())

    def test_preserves_unrecorded_directory_and_rejects_oversized_path(self):
        self.install_dir.mkdir()
        marker = self.install_dir / "device-owned"
        marker.write_text("keep")
        result = self.run_adapter("install")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("preserving existing files", result.stderr)
        self.assertEqual(marker.read_text(), "keep")
        self.assertFalse(self.log.exists())

        long_dir = self.root / ("x" * 60)
        result = subprocess.run([POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive", "-File",
                                 str(SOURCE / "deployment/orca.ps1"), "-Action", "install",
                                 "-InstallDir", str(long_dir)],
                                env=self.env, cwd=SOURCE, capture_output=True, text=True,
                                timeout=60, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("at most 79 characters", result.stderr)
        self.assertFalse(long_dir.exists())

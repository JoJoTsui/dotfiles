"""Exercise the standalone installer and worker launcher without network."""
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
        if (args.Length == 1 && args[0] == "--version") {
            Console.WriteLine("orca " + version);
            return 0;
        }
        if (args.Length == 2 && args[0] == "serve" && args[1] == "--help") return 0;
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

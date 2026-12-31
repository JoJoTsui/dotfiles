"""Exercise the opt-in Windows app adapter in a disposable account tree."""

import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

SOURCE = (
    Path(__file__).resolve().parents[1] / "deployment/collaboration/windows-apps.ps1"
)
POWERSHELL = shutil.which("powershell") or ""
CSC = (
    Path(os.environ.get("WINDIR", r"C:\Windows"))
    / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
)
MAGPIE_URL = "https://github.com/yetone/magpie-releases/releases/download/v0.1.7905/magpie-windows-amd64.exe"
LARK_URL = "https://github.com/larksuite/cli/releases/download/v1.0.102/lark-cli-1.0.102-windows-amd64.zip"


@unittest.skipUnless(
    os.name == "nt" and POWERSHELL and CSC.exists(), "Windows PowerShell 5.1 and csc"
)
class CollaborationAppsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools = tempfile.TemporaryDirectory(prefix="apps-")
        cls.addClassCleanup(tools.cleanup)
        cls.tools = Path(tools.name)
        source = cls.tools / "app.cs"
        for name, product, version, target in (
            ("magpie", "magpie", "0.1.7905", "winexe"),
            ("newer", "magpie", "0.1.8100", "winexe"),
            ("cli", "magpie", "0.1.8100", "exe"),
            ("Feishu", "Feishu", "7.0.0", "winexe"),
        ):
            source.write_text(
                f'using System.Reflection; [assembly: AssemblyProduct("{product}")] '
                f'[assembly: AssemblyFileVersion("{version}")] '
                "class App { static void Main() {} }"
            )
            subprocess.run(
                [
                    str(CSC),
                    "/nologo",
                    "/platform:x64",
                    f"/target:{target}",
                    f"/out:{name}.exe",
                    source.name,
                ],
                cwd=cls.tools,
                check=True,
                timeout=30,
            )
        source.write_text(
            r"""using System;
using System.IO;
[assembly: System.Reflection.AssemblyFileVersion("1.106.6.0")]
[assembly: System.Reflection.AssemblyProduct("Tailscale")]
class App {
    static int Main(string[] args) {
        File.AppendAllText("trace", String.Join(" ", args) + "\n");
        if (Environment.GetEnvironmentVariable("CLI_FAILURE") != null) {
            Console.Error.WriteLine("private error");
            return 1;
        }
        Console.WriteLine(Environment.GetEnvironmentVariable("STATUS_JSON"));
        return 0;
    }
}"""
        )
        subprocess.run([str(CSC), "/nologo", "/platform:x64", "/out:tailscale.exe", source.name],
                       cwd=cls.tools, check=True, timeout=30)
        with zipfile.ZipFile(cls.tools / "lark.zip", "w") as archive:
            archive.write(cls.tools / "tailscale.exe", "lark-cli.exe")
            archive.writestr("README.md", "example")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="gui-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.local = self.root / "Local"
        self.appdata = self.root / "Roaming"
        self.local.mkdir()
        self.appdata.mkdir()
        self.magpie = self.local / "Programs/magpie/magpie.exe"
        self.shortcut = (
            self.appdata / "Microsoft/Windows/Start Menu/Programs/Magpie.lnk"
        )
        self.chatgpt = self.local / "Store/app/ChatGPT.exe"
        self.feishu = self.local / "Feishu/app/Feishu.exe"
        self.lark = self.root / ".local/bin/lark-cli.exe"
        self.trace = self.root / "trace"
        self.trace.touch()
        (self.root / "collaboration").mkdir()
        shutil.copyfile(SOURCE, self.root / "collaboration/windows-apps.ps1")
        (self.root / "windows-releases.ps1").write_text(
            r"""function Save-ReleaseDownload($Url, $Destination) {
    Trace "download $Url"
    $asset = if ($env:TEST_LARK) { 'lark.zip' } else { 'magpie.exe' }
    [IO.File]::Copy("$env:TOOLS/$asset", $Destination)
    if ($env:DISCONNECT) { throw 'temporary-private-url' }
}
"""
        )
        (self.root / "orca.ps1").write_text(
            """param($Action)
Trace "Orca $Action"
if ($env:FAIL_ORCA) { exit 11 }
"Orca $Action"
"""
        )

    def run_apps(self, install=False, **options):
        script = self.root / "run.ps1"
        script.write_text(
            r"""$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0
Import-Module Microsoft.PowerShell.Utility
function Trace($Message) { Add-Content -LiteralPath "$env:USERPROFILE/trace" -Value $Message }
function Assert-CollaborationPath($Path, $Root) {
    if (-not $Path.StartsWith("$Root\")) { throw 'outside test home' }
    if ($Path -eq $env:REPARSE) { throw 'reparse point' }
}
function Get-StartApps($Name) {
    if ($Name -eq $env:REGISTERED) { [pscustomobject]@{ Name = $Name } }
}
function Get-FileHash($LiteralPath, $Algorithm) {
    if ($Algorithm -ne 'SHA256' -or -not [IO.File]::Exists($LiteralPath)) { throw 'bad hash input' }
    $hash = '6d60e350575799c5b952225efea9f16dce986dc99667b3cfc11bc16ab4b2d028'
    if ($env:TEST_LARK) {
        if ($LiteralPath.EndsWith('.zip')) {
            $hash = 'd8a1fcc6ab2e6b082c98d63ffaf9fb109575d8bcbf445475af8965de6efe570e'
        } elseif (!$env:BAD_MEMBER) {
            $hash = '3bb5daa8a0a0da937ce03640ccb46150124f6eb01657df43c83c112d07a0766a'
        }
    }
    if ($env:CORRUPT) { $hash = 'unexpected' }
    [pscustomobject]@{ Hash = $hash }
}
function Start-Process { throw 'unexpected launch' }
function Get-AppxPackage($Name) {
    if ($Name -ne 'OpenAI.Codex') { throw 'unexpected Store probe' }
    $location = "$env:LOCALAPPDATA/Store"
    if (Test-Path -LiteralPath $location) {
        $app = [pscustomobject]@{
            PackageFamilyName = 'OpenAI.Codex_2p2nqsd0c76g0'
            Architecture = 'X64'
            Status = 'Ok'
            InstallLocation = $location
            Version = '1.2.3'
        }
        if ($env:CLASSIC) { $app.PackageFamilyName = 'OpenAI.ChatGPT-Desktop_2p2nqsd0c76g0' }
        if ($env:NO_VERSION) { $app.Version = '' }
        $app
    }
}
function Get-AuthenticodeSignature($LiteralPath) {
    if (-not [IO.File]::Exists($LiteralPath)) { throw 'missing signature input' }
    $cert = [pscustomobject]@{}
    $cert | Add-Member ScriptMethod GetNameInfo {
        if ($env:WRONG_SIGNER) { return 'Other publisher' }
        if ($env:TEST_TAILSCALE) { return 'Tailscale Inc.' }
        'Beijing Feishu Technology Co.,Ltd.'
    }
    [pscustomobject]@{ Status = 'Valid'; SignerCertificate = $cert }
}
function winget.exe {
    Trace "winget $args"
    $global:LASTEXITCODE = 0
    if ($env:CANCEL) { $global:LASTEXITCODE = 1; return }
    if ($env:INCOMPLETE) { return }
    if ($args -contains '9PLM9XGG6VKS') {
        $file = "$env:LOCALAPPDATA/Store/app/ChatGPT.exe"
    } elseif ($args -contains 'ByteDance.Feishu') {
        $file = "$env:LOCALAPPDATA/Feishu/app/Feishu.exe"
    } elseif ($args -contains 'Tailscale.Tailscale') {
        $file = "$env:ProgramFiles/Tailscale/tailscale.exe"
        [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($file)) | Out-Null
        [IO.File]::Copy("$env:TOOLS/tailscale.exe", $file)
        return
    } else { throw 'unknown package' }
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($file)) | Out-Null
    [IO.File]::Copy("$env:TOOLS/Feishu.exe", $file)
}
if ($env:OTHER_LINK) {
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:OTHER_LINK)
    $link.TargetPath = "$env:TOOLS/cli.exe"
    if ($env:LINK_ARGS) {
        $link.TargetPath = "$env:LOCALAPPDATA\Programs\magpie\magpie.exe"
        $link.Arguments = $env:LINK_ARGS
    }
    $link.Save()
}
. "$PSScriptRoot/collaboration/windows-apps.ps1"
if ($env:TEST_LARK) {
    Invoke-CollaborationLarkCli -Install:([bool]$env:INSTALL)
    exit 0
}
if ($env:TEST_TAILSCALE) {
    function Wait-ForSetup($Message) { Write-Output $Message; exit 2 }
    Invoke-CollaborationTailscale -Install:([bool]$env:INSTALL)
    exit 0
}
Invoke-CollaborationApps -Install:([bool]$env:INSTALL)
"""
        )
        return subprocess.run(
            [
                POWERSHELL,
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
            ],
            cwd=self.root,
            check=False,
            env={
                "SystemRoot": os.environ["SystemRoot"],
                "PATHEXT": ".EXE;.CMD",
                "TEMP": str(self.root),
                "TMP": str(self.root),
                "USERPROFILE": str(self.root),
                "LOCALAPPDATA": str(self.local),
                "APPDATA": str(self.appdata),
                "TOOLS": str(self.tools),
                "ProgramFiles": str(self.root / "Program Files"),
                "INSTALL": "yes" if install else "",
                **options,
            },
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_lark_installs_once_and_checks_only_the_local_version(self):
        env = {"TEST_LARK": "1", "STATUS_JSON": "lark-cli version 1.0.102"}
        missing = self.run_apps(**env)
        self.assertNotEqual(missing.returncode, 0)
        self.assertFalse(self.lark.parent.exists())
        self.assertEqual(self.trace.read_text(), "")
        for install in (True, True, False):
            result = self.run_apps(install=install, **env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("1.0.102", result.stdout)
            self.assertEqual(list(self.lark.parent.iterdir()), [self.lark])
        self.assertEqual(self.trace.read_text().splitlines(), [
            f"download {LARK_URL}", "--version", "--version", "--version",
        ])

    def test_lark_rejects_bad_downloads_before_running_or_publishing(self):
        for option in ("CORRUPT", "BAD_MEMBER", "DISCONNECT"):
            with self.subTest(option=option):
                failed = self.run_apps(install=True, TEST_LARK="1", **{option: "1"})
                self.assertNotEqual(failed.returncode, 0)
                self.assertNotIn("temporary-private-url", failed.stderr)
                self.assertEqual(list(self.lark.parent.iterdir()), [])
        self.assertEqual(self.trace.read_text().splitlines(), [f"download {LARK_URL}"] * 3)

    def test_lark_does_not_publish_an_unusable_executable(self):
        refused = self.run_apps(install=True, TEST_LARK="1", REPARSE=str(self.lark))
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(self.trace.read_text(), "")
        failed = self.run_apps(install=True, TEST_LARK="1", CLI_FAILURE="yes")
        self.assertNotEqual(failed.returncode, 0)
        self.assertNotIn("private", failed.stdout + failed.stderr)
        self.assertEqual(list(self.lark.parent.iterdir()), [])
        self.assertEqual(self.trace.read_text().splitlines(), [f"download {LARK_URL}", "--version"])

    def test_lark_preserves_the_native_path_command(self):
        existing = self.root / "lark-cli.exe"
        shutil.copyfile(self.tools / "tailscale.exe", existing)
        env = {"TEST_LARK": "1", "PATH": str(self.root)}
        result = self.run_apps(install=True, STATUS_JSON="lark-cli version 1.0.103", **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1.0.103", result.stdout)
        for version in ("lark-cli version 1.0.101", "private malformed version"):
            result = self.run_apps(install=True, STATUS_JSON=version, **env)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("private", result.stdout + result.stderr)
        self.assertFalse(self.lark.parent.exists())
        self.assertEqual(existing.read_bytes(), (self.tools / "tailscale.exe").read_bytes())
        self.assertEqual(self.trace.read_text().splitlines(), ["--version"] * 3)

    def test_tailscale_installs_once_and_never_prints_peers_or_auth_links(self):
        missing = self.run_apps(TEST_TAILSCALE="1")
        self.assertNotEqual(missing.returncode, 0)
        self.assertEqual(self.trace.read_text(), "")
        pending = self.run_apps(install=True, TEST_TAILSCALE="1",
                                STATUS_JSON='{"BackendState":"NeedsLogin","AuthURL":"private login"}')
        self.assertEqual(pending.returncode, 2, pending.stderr)
        self.assertIn("system tray", pending.stdout)
        self.assertNotIn("private", pending.stdout + pending.stderr)
        for install in (True, False):
            ready = self.run_apps(install=install, TEST_TAILSCALE="1",
                                  STATUS_JSON='{\n  "BackendState": "Running",\n  "Peer": {"name":"private"}\n}')
            self.assertEqual(ready.returncode, 0, ready.stderr)
            self.assertIn("Running", ready.stdout)
            self.assertNotIn("private", ready.stdout + ready.stderr)
        self.assertEqual(self.trace.read_text().splitlines(), [
            "winget install --id Tailscale.Tailscale --exact --source winget --silent --no-upgrade",
            "status --json --peers=false", "status --json --peers=false", "status --json --peers=false",
        ])
        for options in ({"CLI_FAILURE": "yes"}, {"STATUS_JSON": "private malformed response"}):
            result = self.run_apps(TEST_TAILSCALE="1", **options)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertNotIn("private", result.stdout + result.stderr)
        before = self.trace.read_bytes()
        failed = self.run_apps(install=True, TEST_TAILSCALE="1", WRONG_SIGNER="1")
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(self.trace.read_bytes(), before)

    def test_missing_magpie_status_is_read_only(self):
        result = self.run_apps()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Magpie GUI", result.stderr)
        self.assertFalse(self.magpie.parent.exists())
        self.assertFalse(self.shortcut.parent.exists())
        self.assertEqual(self.trace.read_text(), "")

    def test_registered_apps_outside_expected_paths_block_duplicate_install(self):
        result = self.run_apps(install=True, REGISTERED="Magpie")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Magpie", result.stderr)
        self.assertFalse(self.magpie.exists())
        self.chatgpt.parent.mkdir(parents=True)
        self.chatgpt.touch()
        result = self.run_apps(install=True, REGISTERED="Feishu")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Feishu", result.stderr)
        self.assertNotIn("winget", self.trace.read_text())

    def test_existing_shortcut_for_a_server_command_is_preserved(self):
        self.shortcut.parent.mkdir(parents=True)
        result = self.run_apps(
            install=True, OTHER_LINK=str(self.shortcut), LINK_ARGS="serve"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("shortcut", result.stderr)
        self.assertTrue(self.shortcut.exists())
        self.assertFalse(self.magpie.exists())
        self.assertEqual(self.trace.read_text(), "")

    def test_publish_magpie_once_and_stop_on_orca_failure(self):
        for attempt in range(2):
            result = self.run_apps(install=True, FAIL_ORCA="yes")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Orca", result.stderr)
            self.assertEqual(
                self.magpie.read_bytes(), (self.tools / "magpie.exe").read_bytes()
            )
            self.assertTrue(self.shortcut.is_file())
            self.assertFalse((self.shortcut.parent / "Startup").exists())
            self.assertEqual(
                self.trace.read_text().splitlines(),
                [f"download {MAGPIE_URL}"] + ["Orca install"] * (attempt + 1),
            )

    def test_install_resume_and_status_preserve_newer_magpie_and_exact_packages(self):
        self.magpie.parent.mkdir(parents=True)
        shutil.copyfile(self.tools / "newer.exe", self.magpie)
        for install in (True, True, False):
            result = self.run_apps(install=install)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("0.1.8100", result.stdout)
            self.assertIn("ChatGPT", result.stdout)
            self.assertIn("Feishu", result.stdout)
        self.assertEqual(
            self.magpie.read_bytes(), (self.tools / "newer.exe").read_bytes()
        )
        self.assertTrue(self.chatgpt.is_file())
        self.assertTrue(self.feishu.is_file())
        calls = self.trace.read_text().splitlines()
        self.assertEqual(calls[0], "Orca install")
        self.assertEqual(calls[3:], ["Orca install", "Orca status"])
        for call, package, source in (
            (calls[1], "9PLM9XGG6VKS", "msstore"),
            (calls[2], "ByteDance.Feishu", "winget"),
        ):
            self.assertTrue(call.startswith("winget install "))
            self.assertIn(f"--id {package}", call)
            self.assertIn(f"--source {source}", call)
            for flag in ("--exact", "--silent", "--no-upgrade"):
                self.assertIn(flag, call.split())
            self.assertNotIn("--accept-", call)
            self.assertNotIn("--disable-interactivity", call)

    def test_failed_download_leaves_no_binary_or_shortcut(self):
        for option, reason in (("CORRUPT", "SHA-256"), ("DISCONNECT", "download")):
            with self.subTest(option=option):
                result = self.run_apps(install=True, **{option: "yes"})
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("temporary-private-url", result.stderr)
                self.assertIn(reason, result.stderr)
                self.assertEqual(list(self.magpie.parent.iterdir()), [])
                self.assertFalse(self.shortcut.exists())
        self.assertEqual(
            self.trace.read_text().splitlines(), [f"download {MAGPIE_URL}"] * 2
        )

    def test_incomplete_app_is_preserved_for_review(self):
        self.chatgpt.parent.mkdir(parents=True)
        self.chatgpt.touch()
        self.feishu.parent.mkdir(parents=True)
        updater = self.feishu.parent / "Updater.exe"
        updater.touch()
        result = self.run_apps(install=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Feishu", result.stderr)
        self.assertTrue(updater.is_file())
        self.assertFalse(self.feishu.exists())
        self.assertNotIn("winget", self.trace.read_text())

    def test_existing_cli_or_unrelated_app_is_preserved(self):
        self.magpie.parent.mkdir(parents=True)
        for binary in ("cli.exe", "Feishu.exe"):
            with self.subTest(binary=binary):
                source = self.tools / binary
                shutil.copyfile(source, self.magpie)
                result = self.run_apps(install=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("magpie", result.stderr.lower())
                self.assertEqual(self.magpie.read_bytes(), source.read_bytes())
                self.assertFalse(self.shortcut.exists())
                self.assertEqual(self.trace.read_text(), "")

    def test_unsafe_paths_and_foreign_shortcuts_block_before_install(self):
        for path in (self.magpie, self.shortcut):
            result = self.run_apps(install=True, REPARSE=str(path))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("reparse point", result.stderr)
        self.shortcut.parent.mkdir(parents=True)
        result = self.run_apps(install=True, OTHER_LINK=str(self.shortcut))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Magpie shortcut", result.stderr)
        self.assertTrue(self.shortcut.exists())
        self.assertFalse(self.magpie.exists())
        self.assertEqual(self.trace.read_text(), "")

    def test_uncertain_existing_package_identity_never_starts_winget(self):
        self.magpie.parent.mkdir(parents=True)
        shutil.copyfile(self.tools / "newer.exe", self.magpie)
        self.chatgpt.parent.mkdir(parents=True)
        self.chatgpt.touch()
        self.feishu.parent.mkdir(parents=True)
        shutil.copyfile(self.tools / "Feishu.exe", self.feishu)
        for option, name in (
            ("CLASSIC", "ChatGPT"),
            ("NO_VERSION", "ChatGPT"),
            ("WRONG_SIGNER", "Feishu"),
        ):
            with self.subTest(option=option):
                result = self.run_apps(install=True, **{option: "yes"})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(name, result.stderr)
        self.assertNotIn("winget", self.trace.read_text())

    def test_winget_cancellation_or_missing_result_stops_before_feishu(self):
        for option in ("CANCEL", "INCOMPLETE"):
            with self.subTest(option=option):
                result = self.run_apps(install=True, **{option: "yes"})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ChatGPT", result.stderr)
                self.assertFalse(self.feishu.exists())
        calls = self.trace.read_text()
        self.assertEqual(calls.count("9PLM9XGG6VKS"), 2)
        self.assertNotIn("ByteDance.Feishu", calls)

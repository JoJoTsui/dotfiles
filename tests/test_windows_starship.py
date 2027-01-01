"""Native interactive prompts in a disposable Windows home."""
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
POWERSHELL = shutil.which("powershell.exe")
CHEZMOI = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")


@unittest.skipUnless(os.name == "nt" and POWERSHELL, "requires native Windows PowerShell")
class WindowsStarshipTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dotfiles-prompts-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "device with spaces"
        runtime = self.root / "runtime"
        runtime.mkdir()
        self.env = {key: os.environ[key] for key in (
            "SystemRoot", "SystemDrive", "ComSpec", "PATH", "PATHEXT", "TEMP", "TMP", "PROCESSOR_ARCHITECTURE",
            "ProgramFiles", "ProgramFiles(x86)", "WINDIR", "OS", "PSModulePath",
        ) if key in os.environ}
        self.env.update(USERPROFILE=str(runtime), HOME=str(runtime), LOCALAPPDATA=str(runtime / "local"),
                        APPDATA=str(runtime / "roaming"), DOTFILES_SKILLS_DIR=str(SOURCE / "tests/fixtures/skill-library"))

    def apply(self, bundles, error=None, role="workstation"):
        assert POWERSHELL and CHEZMOI
        result = subprocess.run(
            [POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(SOURCE / "bootstrap.ps1"), "-TargetHome", str(self.home), "-ApplyOnly",
             "-Bundles", bundles, "-Agents", "none", "-Role", role],
            cwd=self.root, env=dict(self.env, DOTFILES_CHEZMOI_BIN=CHEZMOI), capture_output=True,
            text=True, check=False, timeout=180)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(CHEZMOI, "requires Chezmoi")
    def test_launchers_without_desktop_bundle(self):
        self.apply("none")
        for name in ("powershell", "pwsh", "cmd"):
            self.assertTrue((self.home / f".local/bin/dotfiles-{name}.cmd").is_file())
        self.assertTrue((self.home / ".config/starship.toml").is_file())
        self.assertTrue((self.home / ".config/dotfiles/starship/start.ps1").is_file())
        self.assertTrue((self.home / ".local/state/dotfiles/clink/default_settings").is_file())
        self.assertFalse((self.home / ".orca/settings.json").exists())
        paths = (self.home / "AppData/Local/Packages").glob("Microsoft.WindowsTerminal*/LocalState/settings.json")
        self.assertEqual(list(paths), [])

    @unittest.skipUnless(CHEZMOI, "requires Chezmoi")
    def test_remote_compute_skips_orca_desktop_settings(self):
        self.apply("desktop", role="remote-compute")
        self.assertFalse((self.home / ".orca").exists())
        self.assertFalse((self.home / ".local/state/dotfiles/client-settings/orca-settings.json").exists())

    @unittest.skipUnless(CHEZMOI, "requires Chezmoi")
    def test_malformed_terminal_profiles_are_preserved(self):
        terminal = self.home / "AppData/Local/Microsoft/Windows Terminal/settings.json"
        terminal.parent.mkdir(parents=True)
        original = b'{"profiles": "personal-value"}'
        terminal.write_bytes(original)
        diagnostic = self.apply("desktop", error="Windows Terminal profiles must be an object")
        self.assertNotIn("personal-value", diagnostic)
        self.assertEqual(terminal.read_bytes(), original)

    @unittest.skipUnless(CHEZMOI, "requires Chezmoi")
    def test_non_desktop_only_connects_unconfigured_nushell_profiles(self):
        local = self.home / "AppData/Local"
        untouched = local / "Microsoft/Windows Terminal/settings.json"
        untouched.parent.mkdir(parents=True)
        original = b'{\n  // keep this comment\n  "copyOnSelect": true,\n}\n'
        untouched.write_bytes(original)
        terminal = local / "Packages/Microsoft.WindowsTerminalPreview_8wekyb3d8bbwe/LocalState/settings.json"
        terminal.parent.mkdir(parents=True)
        custom = {"source": "nu", "commandline": "nu --config custom.nu"}
        terminal.write_text(json.dumps({"profiles": {"list": [{"source": "nu"}, custom]}}))
        self.apply("none")
        self.assertEqual(untouched.read_bytes(), original)
        launcher = self.home / ".local/bin/dotfiles-shell.cmd"
        self.assertEqual(json.loads(terminal.read_text(encoding="utf-8-sig")),
                         {"profiles": {"list": [{"source": "nu", "commandline": f'"{launcher}"'}, custom]}})

    @unittest.skipUnless(CHEZMOI, "requires Chezmoi")
    def test_desktop_seeds_portable_defaults_once(self):
        path = self.home / "AppData/Local/Packages/Microsoft.WindowsTerminal_8wekyb3d8bbwe/LocalState/settings.json"
        backups = self.home / ".local/state/dotfiles/backups/windows-terminal"
        self.env["ProgramFiles"] = str(self.root / "programs")
        self.env["ProgramW6432"] = self.env["ProgramFiles"]
        self.env["ProgramFiles(x86)"] = str(self.root / "programs-x86")
        self.apply("desktop")
        settings = json.loads(path.read_text(encoding="utf-8-sig"))
        self.assertEqual(settings["theme"], "Catppuccin Mocha")
        self.assertEqual(settings["copyFormatting"], "none")
        self.assertFalse(settings["copyOnSelect"])
        self.assertEqual(settings["defaultInputScope"], "alphanumericHalfWidth")
        self.assertEqual(settings["profiles"]["defaults"], {
            "colorScheme": "Catppuccin Mocha", "font": {"face": "CaskaydiaMono Nerd Font Mono"},
            "opacity": 65, "useAcrylic": True,
        })
        self.assertEqual(settings["defaultProfile"], "{61c54bbd-c2c6-5271-96e7-009a87ff44bf}")
        self.assertNotIn("initialRows", settings)
        self.assertNotIn("initialCols", settings)
        self.assertEqual([row["name"] for row in settings["schemes"]], ["Catppuccin Mocha"])
        self.assertEqual([row["name"] for row in settings["themes"]], ["Catppuccin Mocha"])
        before = path.read_bytes()
        self.apply("desktop")
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(backups.exists())

    @unittest.skipUnless(CHEZMOI, "requires Chezmoi")
    def test_fresh_terminal_keeps_the_generated_powershell_core_default(self):
        pwsh = self.home / ".dotnet/tools/pwsh.exe"
        pwsh.parent.mkdir(parents=True)
        pwsh.write_bytes(b"fixture")
        self.apply("desktop")
        path = self.home / "AppData/Local/Packages/Microsoft.WindowsTerminal_8wekyb3d8bbwe/LocalState/settings.json"
        settings = json.loads(path.read_bytes())
        self.assertEqual(settings["defaultProfile"], "{574e775e-4f2a-5b96-ac1e-a2962a402336}")
        self.assertNotIn(settings["defaultProfile"], [row["guid"] for row in settings["profiles"]["list"]])

    @unittest.skipUnless(CHEZMOI, "requires Chezmoi")
    def test_percent_in_home_uses_available_short_cache_path(self):
        self.home = self.root / "shell 100% !"
        self.home.mkdir()
        short = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetShortPathNameW(str(self.home), short, len(short))
        if not length or "%" in short.value:
            self.skipTest("volume does not supply a percent-free short name")
        self.apply("none")
        self.assertTrue((self.home / ".local/bin/dotfiles-cmd.cmd").is_file())

    @unittest.skipUnless(CHEZMOI, "requires Chezmoi")
    def test_public_apply_adds_shells_without_replacing_device_profiles(self):
        terminal = self.home / "AppData/Local/Microsoft/Windows Terminal/settings.json"
        device = {"name": "Personal", "guid": "{1137420c-2cb0-4bff-a71f-88e3a48ea49d}",
                  "commandline": "powershell.exe -NoExit"}
        terminal.parent.mkdir(parents=True)
        defaults = {"font": {"size": 16}, "colorScheme": "Nord", "opacity": 90, "useAcrylic": False}
        initial = {"defaultProfile": device["guid"], "profiles": {"defaults": defaults, "list": [device]},
                   "theme": "dark", "copyOnSelect": True, "copyFormatting": "all", "initialRows": 83}
        original = json.dumps(initial).encode()
        terminal.write_bytes(original)
        personal = self.home / "Documents/WindowsPowerShell/Microsoft.PowerShell_profile.ps1"
        personal.parent.mkdir(parents=True)
        personal.write_text("Write-Output 'device profile'\n")
        clink = self.home / "AppData/Local/clink/starship.lua"
        clink.parent.mkdir(parents=True)
        clink.write_text("-- device prompt\n")

        self.apply("desktop")
        orca = self.home / ".orca/settings.json"
        self.assertEqual(json.loads(orca.read_text())["terminal.darkTheme"], "Catppuccin Mocha")
        baseline = self.home / ".local/state/dotfiles/client-settings/orca-settings.json"
        defaults_orca = orca.read_bytes()
        self.assertEqual(baseline.read_bytes(), defaults_orca)
        device_orca = '{\n  // local preference\n  "terminal.darkTheme": "Nord",\n}\n'
        orca.write_text(device_orca)
        before_orca = orca.stat().st_mtime_ns
        settings = json.loads(terminal.read_text(encoding="utf-8-sig"))
        profiles = settings["profiles"]["list"]
        self.assertIn(device, profiles)
        for key in ("defaultProfile", "theme", "copyOnSelect", "copyFormatting", "initialRows"):
            self.assertEqual(settings[key], initial[key])
        self.assertEqual(settings["profiles"]["defaults"],
                         dict(defaults, font={"face": "CaskaydiaMono Nerd Font Mono", "size": 16}))
        self.assertTrue(all(row["colorScheme"] == "Catppuccin Mocha" for row in profiles[1:]))
        for key, shell in (("ctrl+shift+1", "powershell"), ("ctrl+shift+2", "cmd")):
            bindings = [row for row in settings.get("keybindings", []) if row["keys"] == key]
            self.assertEqual(len(bindings), 1, key)
            action, = (row for row in settings["actions"] if row.get("id") == bindings[0]["id"])
            self.assertEqual(action["command"]["action"], "newTab")
            target, = (row for row in profiles if row["guid"] == action["command"]["profile"])
            self.assertIn(str(self.home / f".local/bin/dotfiles-{shell}.cmd"), target["commandline"])
        for name in ("powershell", "cmd", "pwsh"):
            launcher = self.home / f".local/bin/dotfiles-{name}.cmd"
            self.assertTrue(launcher.is_file(), launcher)
            expected = name != "pwsh" or bool(shutil.which("pwsh.exe"))
            self.assertEqual(sum(str(launcher) in row["commandline"] for row in profiles), int(expected))
        self.assertFalse((self.home / ".local/share/dotfiles/clink").exists())
        profiles[-1]["font"] = {"size": 17}
        profiles[-1]["colorScheme"] = "Nord"
        settings["profiles"]["defaults"]["font"]["face"] = "Device Font"
        customized = ("// device comment\n" + json.dumps(settings)).encode()
        terminal.write_bytes(customized)
        self.apply("desktop")
        self.assertEqual(terminal.read_bytes(), customized)
        backups = self.home / ".local/state/dotfiles/backups/windows-terminal"
        self.assertEqual([p.read_bytes() for p in backups.glob("*.json")], [original])
        self.assertEqual(personal.read_text(), "Write-Output 'device profile'\n")
        self.assertEqual(clink.read_text(), "-- device prompt\n")
        self.assertEqual(orca.read_text(), device_orca)
        self.assertEqual(orca.stat().st_mtime_ns, before_orca)
        self.assertEqual(baseline.read_bytes(), defaults_orca)

    @unittest.skipUnless(CHEZMOI, "requires Chezmoi")
    def test_desktop_preserves_personal_terminal_shortcuts(self):
        packages = self.home / "AppData/Local/Packages"
        stable = packages / "Microsoft.WindowsTerminal_8wekyb3d8bbwe/LocalState/settings.json"
        preview = packages / "Microsoft.WindowsTerminalPreview_8wekyb3d8bbwe/LocalState/settings.json"
        personal = [{"keys": "shift+ctrl+1", "id": "Terminal.Paste"},
                    {"keys": "ctrl+shift+2", "id": "unbound"}]
        legacy = {"keys": "ctrl+shift+2", "command": "copy"}
        for path, settings in ((stable, {"keybindings": personal}), (preview, {"actions": [legacy]})):
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(settings), encoding="utf-8")

        self.apply("desktop")
        stable_settings = json.loads(stable.read_text(encoding="utf-8-sig"))
        self.assertNotIn("defaultProfile", stable_settings)
        self.assertEqual(stable_settings["keybindings"], personal)
        self.assertFalse(stable_settings.get("actions"))
        preview_settings = json.loads(preview.read_text(encoding="utf-8-sig"))
        self.assertIn(legacy, preview_settings["actions"])
        self.assertEqual([key["keys"] for key in preview_settings["keybindings"]], ["ctrl+shift+1"])

    def test_clink_checks_archive_members_and_running_version_before_reuse(self):
        release = next(row for row in json.loads((SOURCE / "deployment/windows-assets.json").read_text())
                       if row["name"] == "clink")
        archive = self.root / "test.zip"
        with zipfile.ZipFile(archive, "w") as payload:
            for name in (release["entry"], "clink_dll_x64.dll", "LICENSE", "unused.lua"):
                payload.writestr(name, name)
        release["sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
        target = self.home / release["target"] / release["version"]
        harness = self.root / "install.ps1"
        harness.write_text(r"""
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0
$Source = $env:TEST_SOURCE
$TargetHome = $env:TEST_HOME
$env:TEMP = Join-Path $TargetHome '.cache/tmp'
function Stop-Deployment($Message) { throw $Message }
. (Join-Path $Source 'deployment/windows.ps1')
. (Join-Path $Source 'deployment/windows-starship.ps1')
$exceptions = @($env:TEST_RELEASE | ConvertFrom-Json)
function Invoke-WebRequest([switch]$UseBasicParsing, $Uri, $OutFile, $TimeoutSec) {
    if ($Uri -ne $exceptions[0].url) { throw 'unexpected URL' }
    'download'
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'test.zip') -Destination $OutFile
}
function Invoke-Tool($Executable, $Arguments, [switch]$Quiet) {
    if (-not (Test-Path -LiteralPath $Executable) -or $Arguments[0] -ne '--version') { throw 'unexpected probe' }
    [Console]::WriteLine('probe')
    return $env:TEST_VERSION
}
Install-WindowsStarshipClink
""", encoding="utf-8")

        def install(version=release["version"] + ".b2497f", error=None):
            assert POWERSHELL
            run = subprocess.run(
                [POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(harness)],
                cwd=self.root, env=dict(self.env, TEST_SOURCE=str(SOURCE), TEST_HOME=str(self.home), TEST_VERSION=version,
                                    TEST_RELEASE=json.dumps(release)),
                capture_output=True, text=True, timeout=45, check=False)
            if error:
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(error, run.stderr)
            else:
                self.assertEqual(run.returncode, 0, run.stderr)
            return run.stdout.splitlines()

        self.assertEqual(install(version="0.1.2", error="pinned version"), ["download", "probe"])
        self.assertFalse(target.exists())
        self.assertEqual(install(), ["download", "probe"])
        self.assertFalse((target / "unused.lua").exists())
        self.assertEqual(install(), ["probe"])
        self.assertEqual(install(version="0.1.2", error="pinned version"), ["probe"])
        library = target / "clink_dll_x64.dll"
        library.write_bytes(b"device-owned")
        self.assertEqual(install(error="modified Clink file"), [])
        self.assertEqual(library.read_bytes(), b"device-owned")
        (target / "clink.zip").write_bytes(b"replacement")
        self.assertEqual(install(error="unverified Clink installation"), [])
        self.assertEqual((target / "clink.zip").read_bytes(), b"replacement")

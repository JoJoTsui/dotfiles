"""Exercise the WinGet adapter with a private, stateful source mock."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
POWERSHELL = os.environ.get("DOTFILES_TEST_POWERSHELL") or shutil.which("pwsh") or shutil.which("powershell")
UPSTREAM = "https://cdn.winget.microsoft.com/cache"
MIRROR = "https://mirrors.ustc.edu.cn/winget-source"


@unittest.skipUnless(POWERSHELL, "requires PowerShell")
class WinGetMirrors(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.runner = self.root / "fixture.ps1"
        self.runner.write_text(r"""
$ErrorActionPreference = 'Stop'
$env:PATH = ''
$global:sourceState = @{
    Name = 'winget'; Arg = $env:UPSTREAM; Type = 'Microsoft.PreIndexed.Package'
    Identifier = 'Microsoft.Winget.Source_8wekyb3d8bbwe'; TrustLevel = @('Trusted', 'StoreOrigin')
    Explicit = $false
}
switch ($env:SCENARIO) {
    'private' { $global:sourceState.Arg = 'https://device.invalid/custom' }
    'explicit' { $global:sourceState.Explicit = $true }
    'trust' { $global:sourceState.TrustLevel = @() }
    'identity' { $global:sourceState.Identifier = 'other' }
}
function global:winget.exe {
    $global:LASTEXITCODE = 0
    Add-Content -LiteralPath calls.txt -Value ($args -join ' ') -Encoding ASCII
    switch ($args[1]) {
        'export' { $global:sourceState | ConvertTo-Json -Compress }
        'remove' { $global:sourceState.Arg = '' }
        'add' {
            if ($env:SCENARIO -in 'failure','rollback') { $global:LASTEXITCODE = 1; return }
            $global:sourceState.Arg = $args[5]
            $global:sourceState.TrustLevel = @()
            if ($env:SCENARIO -eq 'delta') {
                $global:sourceState.Identifier = 'Microsoft.Winget.Source.Delta_8wekyb3d8bbwe'
                $global:sourceState.Arg += '/'
            }
            if ($env:SCENARIO -eq 'mismatch') { $global:sourceState.Arg = 'wrong' }
        }
        'reset' {
            if ($env:SCENARIO -eq 'rollback') { $global:LASTEXITCODE = 1; return }
            $global:sourceState.Arg = $env:UPSTREAM
            $global:sourceState.Identifier = 'Microsoft.Winget.Source_8wekyb3d8bbwe'
            $global:sourceState.TrustLevel = @('Trusted', 'StoreOrigin')
        }
        default { throw 'unexpected operation' }
    }
}
foreach ($action in $args) {
    if ($action -eq 'default') { & $env:ADAPTER }
    else { & $env:ADAPTER -Action $action }
}
""", encoding="ascii")

    def invoke(self, *actions, scenario="normal"):
        log = self.root / "calls.txt"
        log.write_text("")
        result = subprocess.run(
            [POWERSHELL, "-NoProfile", "-NonInteractive", "-File", str(self.runner), *actions],
            cwd=self.root, text=True, check=False, capture_output=True, timeout=30,
            env=dict(os.environ, ADAPTER=str(SOURCE / "deployment/mirrors/winget.ps1"),
                     UPSTREAM=UPSTREAM, SCENARIO=scenario))
        calls = log.read_text().splitlines()
        self.assertTrue(calls, result.stderr)
        for call in calls:
            self.assertRegex(call, r"^source (?:export|remove|add|reset) --name winget .*--disable-interactivity$")
        return result, [line for line in calls if not line.startswith("source export")]

    def test_preview_and_idempotent_round_trip(self):
        result, changed = self.invoke("default")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(MIRROR, result.stdout)
        self.assertEqual(changed, [])
        result, changed = self.invoke("Apply", "Apply", "Restore", "Restore")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(changed, [
            "source remove --name winget --disable-interactivity",
            f"source add --name winget --arg {MIRROR} --disable-interactivity",
            "source reset --name winget --force --disable-interactivity"])

    def test_custom_sources_are_preserved(self):
        for scenario in ("private", "explicit", "trust", "identity"):
            with self.subTest(scenario=scenario):
                result, changed = self.invoke("Apply", scenario=scenario)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(changed, [])

    def test_delta_index_can_be_verified_and_restored(self):
        result, changed = self.invoke("Apply", "Restore", scenario="delta")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(changed), 3)

    def test_failed_switch_and_failed_rollback_are_distinct(self):
        for scenario in ("failure", "mismatch", "rollback"):
            with self.subTest(scenario=scenario):
                result, changed = self.invoke("Apply", scenario=scenario)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(changed[-1], "source reset --name winget --force --disable-interactivity")
                self.assertIn("rollback could" if scenario == "rollback" else "Restored and verified", result.stderr)

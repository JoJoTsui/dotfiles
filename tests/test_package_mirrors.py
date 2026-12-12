"""Check mirror consumers against the shared catalog without downloading packages."""
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

SOURCE = Path(__file__).resolve().parents[1]
DATA = tomllib.loads((SOURCE / ".chezmoidata.toml").read_text())
PS = os.environ.get("DOTFILES_TEST_POWERSHELL") or shutil.which("pwsh") or shutil.which("powershell")
CHEZMOI = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
NU = shutil.which("nu")


def expected(profile):
    urls = DATA["mirrors"][profile]
    return {name: urls[key] for name, key in DATA["mirrorEnv"].items() if key in urls}


class PackageMirrors(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "mirror device"
        self.home.mkdir()
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "DEPLOY_SOURCE": str(SOURCE)}
        if os.name == "nt":
            self.env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(self.home), PATH=os.environ["PATH"])

    @unittest.skipUnless(os.name == "posix", "requires Bash")
    def test_bootstrap_defaults_and_regional_proxy_coverage(self):
        for profile in ("tuna", "upstream"):
            output = subprocess.check_output(
                ["/bin/bash", "-euc", ("source deployment/profile.sh; resolve_mirror_environment; "
                 "apply_mirror_environment; env")], cwd=SOURCE, env=dict(self.env, DEPLOY_MIRROR=profile), text=True)
            actual = dict(s.split("=", 1) for s in output.splitlines() if "=" in s)
            self.assertEqual({k: actual[k] for k in DATA["mirrorEnv"] if k in actual}, expected(profile))
        bypass = subprocess.check_output(
            ["/bin/bash", "dot_local/bin/executable_with-proxy", "--print-no-proxy"], cwd=SOURCE,
            env=dict(self.env, DOTFILES_MIRROR="tuna"), text=True).strip().split(",")
        urls = DATA["mirrors"]["tuna"]
        regional = [v.split(",")[0] for v in urls.values() if isinstance(v, str)]
        regional.extend(urls["condaCustomChannels"].values())
        regional.extend(row[0] for row in urls["condaMirrors"].values())
        for endpoint in regional:
            self.assertIn(urlsplit(endpoint).hostname, bypass)

    @unittest.skipUnless(PS, "requires PowerShell")
    def test_windows_catalog_and_pinned_rustup_fallback(self):
        script = r"""
$ErrorActionPreference = 'Stop'
$Source = $env:DEPLOY_SOURCE
function Stop-Deployment($Message) { throw $Message }
. (Join-Path $Source 'deployment/windows.ps1')
$asset = Get-Content -Raw (Join-Path $Source 'deployment/windows-assets.json') | ConvertFrom-Json
$rust = $asset | Where-Object name -eq rustup
function Invoke-WebRequest($Uri, $OutFile, $TimeoutSec, [switch]$UseBasicParsing) {
    $script:requests += $Uri
    if ($script:requests.Count -eq 1 -and $failFirst) { throw 'transfer failure' }
    [IO.File]::WriteAllText($OutFile, 'invalid')
}
foreach ($profileName in 'upstream','tuna') {
    $selection = @{ mirror = $profileName }
    $mirrorDefaults = Get-MirrorEnvironment $profileName
    foreach ($failFirst in $false,$true) {
        $script:requests = @()
        try { Download-Verified $rust (Join-Path $env:HOME 'test.exe'); throw 'bad digest accepted' }
        catch { if ($_.Exception.Message -notlike '*SHA-256 mismatch*') { throw } }
        @{ profile = $profileName; defaults = $mirrorDefaults; requests = $script:requests } | ConvertTo-Json -Compress
    }
}
"""
        rows = subprocess.check_output([PS, "-NoProfile", "-Command", script], env=self.env, text=True).splitlines()
        self.assertEqual(len(rows), 4)
        for i, line in enumerate(rows):
            row = json.loads(line)
            values = {k: v for k, v in expected(row["profile"]).items() if "BREW_" not in k}
            self.assertEqual(row["defaults"], values)
            self.assertEqual(len(row["requests"]), 1 + i % 2)
            self.assertTrue(row["requests"][0].startswith(values["RUSTUP_UPDATE_ROOT"] + "/archive/"))
            if i % 2:
                self.assertTrue(row["requests"][1].startswith("https://static.rust-lang.org/rustup/archive/"))

    @unittest.skipUnless(CHEZMOI and NU and os.name == "posix", "requires Chezmoi and Nushell")
    def test_shell_profiles_and_package_config_precedence(self):
        env = dict(self.env, DOTFILES_CHEZMOI_BIN=CHEZMOI,
                   DOTFILES_SKILLS_DIR=str(SOURCE / "tests/fixtures/skill-library"))
        clients = [name for name in ("npm", "pnpm") if shutil.which(name)]
        for profile in ("tuna", "upstream"):
            subprocess.run(["/bin/bash", "bootstrap.sh", "--home", self.home, "--platform", "linux", "--apply-only"],
                           cwd=SOURCE, env=dict(env, DOTFILES_MIRROR=profile), check=True, capture_output=True)
            nu = [NU, "--config", self.home / ".config/nushell/config.nu",
                  "--env-config", self.home / ".config/nushell/env.nu", "-c"]
            values = json.loads(subprocess.check_output(
                [*nu, "$env | select --optional " + " ".join(DATA["mirrorEnv"]) + " | to json"], env=env))
            self.assertEqual({k: v for k, v in values.items() if v is not None}, expected(profile))
            cargo = tomllib.loads((self.home / ".cargo/config.toml").read_text())
            maven = ElementTree.parse(self.home / ".config/dotfiles/maven-settings.xml")
            if profile == "tuna":
                self.assertEqual(cargo["source"]["mirror"]["registry"], "sparse+https://rsproxy.cn/index/")
                self.assertEqual(maven.findtext(".//{*}mirrorOf"), "central")
                self.assertEqual(maven.findtext(".//{*}url"), DATA["mirrors"]["tuna"]["mavenCentral"])
            else:
                self.assertNotIn("source", cargo)
                self.assertIsNone(maven.find(".//{*}mirror"))
            for client in clients:
                project = self.home / "project"
                project.mkdir(exist_ok=True)
                (project / "package.json").write_text("{}")
                command = ["/bin/sh", "-ec", f'. "$HOME/.env_core"; {client} config get registry']
                npm_env = dict(env, PATH=os.environ["PATH"])
                for config in (None, self.home / ".npmrc", project / ".npmrc"):
                    if config:
                        config.write_text("registry=https://device.invalid/\n")
                    try:
                        url = subprocess.check_output(command, cwd=project, env=npm_env, text=True)
                        self.assertEqual(url.strip().rstrip("/"), "https://device.invalid" if config else
                                         expected(profile)["DOTFILES_NPM_REGISTRY"])
                    finally:
                        if config:
                            config.unlink()

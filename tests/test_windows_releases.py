"""Native Windows release resolution, adoption, and publication fixtures.

These fixtures run the deployment's own PowerShell functions with the three
network seams and the probe replaced. They prove the decision, the receipt,
and the publication transaction under a real PowerShell; native Windows
PowerShell 5.1 and an actual Windows filesystem remain a separate gate.

The policy rows are the real ``deployment/releases.tsv`` Windows rows, so a
policy change that breaks the native seam is visible here. Adoption rows are
fixture rows in the same six-column schema as the shared table, because the
real historical digests describe bytes this fixture never downloads.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
import zipfile

SOURCE = Path(__file__).resolve().parents[1]
POWERSHELL = os.environ.get("DOTFILES_TEST_POWERSHELL") or shutil.which("pwsh") or shutil.which("powershell")
MANAGERS = ("pixi", "chezmoi")
# The components the native seam resolves: the two managers the first stage
# installs plus the PortableGit vendor tree.
MANAGED = MANAGERS + ("git-bash",)
ADOPTION_HEADER = "# component|target|version|archive|member|reason\n"


def policy_rows():
    """The real catalog's Windows rows for the components this seam migrates."""
    rows = {}
    for line in (SOURCE / "deployment/releases.tsv").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split("|")
        if fields[2] == "windows-x86_64" and fields[0] in MANAGED:
            rows[fields[0]] = fields
    return rows


def row_text():
    return "".join("|".join(row) + "\n" for row in policy_rows().values())


def asset_version(version):
    """Git for Windows publishes the numeric version without `.windows`."""
    return version.replace(".windows.", ".")


def asset(component, version):
    fields = policy_rows()[component]
    return (fields[7].replace("{version_asset}", asset_version(version)).replace("{version}", version)
            .replace("{token}", fields[3]))


def listing_url(component, version):
    """The expanded-asset listing of the release the asset belongs to."""
    url = asset(component, version)
    base = url.split("/releases/download/")[0]
    return f"{base}/releases/expanded_assets/v{version}"


def listing_html(component, version, digest, name=None):
    """A release listing row that binds one digest to one exact asset."""
    path = asset(component, version)[len("https://github.com/"):]
    name = name or path.rsplit("/", 1)[-1]
    return ("<div class=\"Box\"><ul>"
            f"<li class=\"Box-row\"><a href=\"/{path}\">{name}</a>"
            f"<clipboard-copy role=\"button\" aria-label=\"Copy to clipboard digest for {name}\" "
            f"value=\"sha256:{digest}\">sha256:{digest}</clipboard-copy></li>"
            "</ul></div>")


def evidence_url(component, version):
    fields = policy_rows()[component]
    if ";" not in fields[8]:
        # The listing evidence names no URL: it is derived from the asset.
        return listing_url(component, version)
    kind, rest = fields[8].split(";", 1)
    if kind == "sha256-sidecar":
        return rest.replace("{version}", version).replace("{token}", fields[3]).replace("{asset}", asset(component, version))
    url, name = rest.split(";", 1)
    return url.replace("{version}", version).replace("{token}", fields[3])


def latest_url(component):
    return policy_rows()[component][6]


def chezmoi_bytes(version):
    return f"chezmoi-fixture:{version}".encode()


def git_bash_bytes(version):
    return f"git-fixture:{version}".encode()


def pixi_archive(version):
    """A ZIP whose sole pixi.exe is the installed member."""
    payload = f"pixi-fixture:{version}".encode()
    buffer = __import__("io").BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("pixi.exe", payload)
    return buffer.getvalue(), payload


def sha(data):
    return hashlib.sha256(data).hexdigest()


HARNESS = r"""param()
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0
$Source = $env:DOTFILES_FIXTURE_SOURCE
$TargetHome = $env:DOTFILES_FIXTURE_HOME
$script:FailureCode = 1
function Stop-Deployment([string]$Message) { throw $Message }
. (Join-Path $Source 'deployment/windows-releases.ps1')
. (Join-Path $Source 'deployment/windows.ps1')
$script:ReleaseUpdateScope = $env:DOTFILES_FIXTURE_UPDATE
$config = [IO.File]::ReadAllText($env:DOTFILES_FIXTURE_CONFIG) | ConvertFrom-Json
function Write-FixtureLog([string]$Value) { [IO.File]::AppendAllText($env:DOTFILES_FIXTURE_LOG, $Value + "`n") }
function Get-FixtureMap([string]$Name, [string]$Url) {
    $map = $config.$Name
    if ($null -eq $map) { throw "unexpected network request: $Url" }
    $entry = $map.PSObject.Properties[$Url]
    if ($null -eq $entry) { throw "unexpected network request: $Url" }
    Write-FixtureLog $Url
    return $entry.Value
}
function Get-ReleaseRedirectUrl([string]$Url) { return (Get-FixtureMap 'redirects' $Url) }
function Get-ReleaseText([string]$Url) { return (Get-FixtureMap 'texts' $Url) }
function Save-ReleaseDownload([string]$Url, [string]$Destination) {
    $path = Get-FixtureMap 'downloads' $Url
    Write-FixtureLog ('staged:' + [IO.Path]::GetFileName($Destination))
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($Destination)) | Out-Null
    [IO.File]::Copy($path, $Destination, $true)
}
function Invoke-ReleaseProbe([string]$Executable, [string[]]$Arguments) {
    Write-FixtureLog ('probe:' + $Executable)
    $text = [IO.File]::ReadAllText($Executable)
    if ($text -match '^chezmoi-fixture:([0-9][0-9A-Za-z.+_~-]*)') {
        return ('chezmoi version v' + $matches[1] + ', commit fixture, built by tests')
    }
    if ($text -match '^pixi-fixture:([0-9][0-9A-Za-z.+_~-]*)') { return ('pixi ' + $matches[1]) }
    if ($text -match '^git-fixture:([0-9][0-9A-Za-z.+_~-]*)') { return ('git version ' + $matches[1]) }
    throw 'probe payload is not a verified fixture'
}
# The published vendor tree reports the version through the same process
# boundary, so the publication's own version check uses the fixture probe.
function Invoke-Tool([string]$Executable, [string[]]$Arguments, [switch]$Quiet) {
    return (Invoke-ReleaseProbe $Executable $Arguments)
}
# The 7-Zip self-extractor is a process boundary. The fixture replaces it
# with a synthetic staged tree, so the deployment's staging, verification,
# publication, and recovery run unchanged.
function Expand-PortableGitArchive([string]$Archive, [string]$Destination) {
    [IO.Directory]::CreateDirectory((Join-Path $Destination 'bin')) | Out-Null
    foreach ($launcher in @('bin/git.exe', 'bin/bash.exe', 'git-bash.exe')) {
        if ($launcher -eq $env:DOTFILES_FIXTURE_MISSING_LAUNCHER) { continue }
        [IO.File]::Copy($env:DOTFILES_FIXTURE_GITBASH, (Join-Path $Destination $launcher))
    }
}
# The pinned path downloads through its own verified seam.
function Download-Verified($Asset, [string]$Destination) {
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($Destination)) | Out-Null
    [IO.File]::Copy($env:DOTFILES_FIXTURE_PINNED_ARCHIVE, $Destination, $true)
}
$rows = Read-ReleasePolicy (Join-Path $Source 'deployment/releases.tsv')
Assert-ManagedReleaseTarget $rows
$adoptionRows = Read-ReleaseAdoption (Join-Path $Source $script:ReleaseAdoptionCatalog)
# A role fixture holds the public lease for the whole transaction, and a hold
# fixture pauses inside the receipt write after the live replacement.
$script:FixtureLease = $null
if ($env:DOTFILES_FIXTURE_ROLE) { $script:FixtureLease = Enter-ReleaseLease $TargetHome }
if ($env:DOTFILES_FIXTURE_ROLE -eq 'hold') {
    $script:FixtureWriteRecord = ${function:Write-ReleaseRecord}
    function Write-ReleaseRecord([string]$TargetRoot, $Record) {
        [IO.File]::WriteAllText($env:DOTFILES_FIXTURE_PAUSED, 'paused')
        while (-not [IO.File]::Exists($env:DOTFILES_FIXTURE_RESUME)) { Start-Sleep -Milliseconds 50 }
        & $script:FixtureWriteRecord $TargetRoot $Record
    }
}
# A publication that cannot write its record must restore what it displaced.
if ($env:DOTFILES_FIXTURE_REFUSE_RECORD) {
    function Write-ReleaseRecord([string]$TargetRoot, $Record) { throw 'fixture: the installation record was refused' }
}
if (-not $env:DOTFILES_FIXTURE_ACTION) { Install-ReleaseManager $env:DOTFILES_FIXTURE_COMPONENT $rows $adoptionRows }

function New-FixtureRecord([string]$Version) {
    return [pscustomobject]@{
        component = 'chezmoi'; provider = 'github-tag'; target = 'windows-x86_64'
        version = $Version; artifact = 'https://example.invalid/archive'
        evidence = ('sha256:' + ('a' * 64) + '@https://example.invalid/archive')
        probe = ('chezmoi version v' + $Version); accepted = '2026-01-01T00:00:00Z'; leaf = ('a' * 64)
    }
}
$leafPath = Join-Path $TargetHome '.local/bin/chezmoi.exe'
switch ($env:DOTFILES_FIXTURE_ACTION) {
    'publish-missing-stage' {
        Publish-ManagedRelease 'chezmoi' (Join-Path $env:DOTFILES_FIXTURE_STAGED 'absent') $leafPath ('b' * 64) (New-FixtureRecord '2.73.3')
    }
    'publish-staged-hash-failure' {
        $script:FixtureRealDigest = ${function:Get-ReleaseFileDigest}
        function Get-ReleaseFileDigest([string]$Path) {
            if ($Path -like '*.stage-*') { return ('0' * 64) }
            return (& $script:FixtureRealDigest $Path)
        }
        Publish-ManagedRelease 'chezmoi' $env:DOTFILES_FIXTURE_STAGED $leafPath ('c' * 64) (New-FixtureRecord '2.73.3')
    }
    'publish-refused-record' {
        $stagedDigest = (Get-ReleaseFileDigest $env:DOTFILES_FIXTURE_STAGED)
        function Write-ReleaseRecord([string]$TargetRoot, $Record) { throw 'fixture: the installation record was refused' }
        Publish-ManagedRelease 'chezmoi' $env:DOTFILES_FIXTURE_STAGED $leafPath $stagedDigest (New-FixtureRecord '2.73.3')
    }
    'publish-existing-receipt' {
        $stagedDigest = (Get-ReleaseFileDigest $env:DOTFILES_FIXTURE_STAGED)
        Publish-ManagedRelease 'chezmoi' $env:DOTFILES_FIXTURE_STAGED $leafPath $stagedDigest (New-FixtureRecord '2.73.3')
    }
    'publish-interrupted' {
        $stagedDigest = (Get-ReleaseFileDigest $env:DOTFILES_FIXTURE_STAGED)
        function Write-ReleaseRecord([string]$TargetRoot, $Record) { [Environment]::Exit(9) }
        Publish-ManagedRelease 'chezmoi' $env:DOTFILES_FIXTURE_STAGED $leafPath $stagedDigest (New-FixtureRecord '2.73.3')
    }
    'pinned' {
        $asset = [pscustomobject]@{
            name = 'git-bash'; version = $env:DOTFILES_FIXTURE_PIN
            url = $env:DOTFILES_FIXTURE_PIN_URL; sha256 = $env:DOTFILES_FIXTURE_PIN_SHA256
            kind = 'portable-git'; entry = 'PortableGit.exe'; target = '.local/share/dotfiles/git-bash'
        }
        Install-PortableGit $asset (Join-Path $TargetHome '.local/share/dotfiles/git-bash')
    }
    'assert-update-state' {
        Assert-ReleaseUpdateState $env:DOTFILES_FIXTURE_UPDATE $rows
    }
    'mark-recovery' {
        Set-PortableGitRecovery $env:DOTFILES_FIXTURE_RECOVERY
    }
    'prepare-release-state' {
        Initialize-DeploymentState -ReleaseOnly $true
    }
    '' { }
    default { throw ('unknown fixture action: ' + $env:DOTFILES_FIXTURE_ACTION) }
}
"""


@unittest.skipUnless(POWERSHELL, "set DOTFILES_TEST_POWERSHELL for the native Windows release fixtures")
class ReleaseFixtureTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-windows-releases-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.make_source()
        self.home = self.root / "home"
        self.home.mkdir()
        self.log = self.root / "requests.log"
        self.fixture = self.root / "fixture"
        self.fixture.mkdir()
        self.harness = self.root / "harness.ps1"
        self.harness.write_text(HARNESS, encoding="utf-8")
        self.redirects = {}
        self.texts = {}
        self.downloads = {}
        self.env = os.environ.copy()
        for name in tuple(self.env):
            if name.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "CARGO_", "RUSTUP_", "ATUIN_", "UV_")):
                self.env.pop(name)
        temporary = self.home / ".cache/tmp"
        temporary.mkdir(parents=True)
        self.env.update(TEMP=str(temporary), TMP=str(temporary))

    # ------------------------------------------------------------------
    # Fixtures
    # ------------------------------------------------------------------

    def make_source(self, catalog=None, adoption=None):
        source = self.root / "source"
        (source / "deployment").mkdir(parents=True)
        for name in ("windows.ps1", "windows-releases.ps1"):
            shutil.copy2(SOURCE / "deployment" / name, source / "deployment" / name)
        (source / "deployment/releases.tsv").write_text(catalog if catalog is not None else row_text())
        (source / "deployment/windows-adoption.tsv").write_text(
            adoption if adoption is not None else ADOPTION_HEADER)
        return source

    def serve_chezmoi(self, version, digest=None):
        payload = chezmoi_bytes(version)
        artifact = asset("chezmoi", version)
        digest = digest or sha(payload)
        self.redirects[latest_url("chezmoi")] = f"https://github.com/twpayne/chezmoi/releases/tag/v{version}"
        self.texts[evidence_url("chezmoi", version)] = f"{digest}  {artifact.rsplit('/', 1)[1]}\n"
        path = self.fixture / f"chezmoi-{version}.exe"
        path.write_bytes(payload)
        self.downloads[artifact] = str(path)
        return payload

    def serve_pixi(self, version, digest=None):
        archive, member = pixi_archive(version)
        artifact = asset("pixi", version)
        digest = digest or sha(archive)
        self.redirects[latest_url("pixi")] = f"https://github.com/prefix-dev/pixi/releases/tag/v{version}"
        self.texts[evidence_url("pixi", version)] = f"{digest}  {artifact.rsplit('/', 1)[1]}\n"
        path = self.fixture / f"pixi-{version}.zip"
        path.write_bytes(archive)
        self.downloads[artifact] = str(path)
        return archive, member

    def adopt(self, component, version, archive_digest=None, member_digest=None):
        payload = chezmoi_bytes(version) if component == "chezmoi" else pixi_archive(version)[1]
        archive_digest = archive_digest or sha(payload)
        member_digest = member_digest or sha(payload)
        line = f"{component}|windows-x86_64|{version}|{archive_digest}|{member_digest}|fixture evidence\n"
        (self.source / "deployment/windows-adoption.tsv").write_text(ADOPTION_HEADER + line)
        return payload

    def accept_pixi(self, version):
        """Seed the accepted installation and leaf a device would already have."""
        archive, member = pixi_archive(version)
        artifact = asset("pixi", version)
        self.place_leaf(member, "pixi")
        self.write_record(
            f"pixi|github-tag|windows-x86_64|{version}|{artifact}|sha256:{sha(archive)}@{artifact}|"
            f"pixi {version}|2026-01-01T00:00:00Z|{sha(member)}\n")
        return member

    def git_bash_entry(self):
        return self.home / ".local/share/dotfiles/git-bash"

    def git_bash_recovery(self):
        return self.home / ".local/share/dotfiles/.git-bash.previous"

    def git_bash_member(self, version):
        """The staged member fixture the deployment publishes on a cold install."""
        path = self.fixture / f"git-member-{version}"
        path.write_bytes(git_bash_bytes(version))
        return path

    def serve_git_bash(self, version, digest=None, listing_name=None, listing=None):
        """The official tag text, the release listing, and the self-extractor."""
        archive = f"portablegit-fixture:{version}".encode()
        artifact = asset("git-bash", version)
        digest = digest or sha(archive)
        self.texts[latest_url("git-bash")] = f"v{version}\n"
        self.texts[listing_url("git-bash", version)] = (
            listing if listing is not None else listing_html("git-bash", version, digest, listing_name))
        path = self.fixture / f"PortableGit-{version}.7z.exe"
        path.write_bytes(archive)
        self.downloads[artifact] = str(path)
        return archive

    def accept_git_bash(self, version):
        """Seed the accepted runtime tree and receipt a device would already have."""
        member = git_bash_bytes(version)
        for launcher in ("bin/git.exe", "bin/bash.exe", "git-bash.exe"):
            path = self.git_bash_entry() / launcher
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(member)
        archive = f"portablegit-fixture:{version}".encode()
        artifact = asset("git-bash", version)
        self.write_record(
            f"git-bash|gitforwindows-tag|windows-x86_64|{version}|{artifact}|"
            f"sha256:{sha(archive)}@{artifact}|git version {version}|2026-01-01T00:00:00Z|{sha(member)}\n")
        return member

    def config(self):
        path = self.root / "config.json"
        path.write_text(json.dumps({"redirects": self.redirects, "texts": self.texts,
                                    "downloads": self.downloads}), encoding="utf-8")
        return path

    def clear_network(self):
        self.redirects.clear()
        self.texts.clear()
        self.downloads.clear()

    def fixture_environment(self, component="chezmoi", update="", action="", staged=None,
                            role="", paused=None, resume=None, gitbash=None,
                            missing_launcher="", refuse_record=False, recovery=None):
        environment = dict(self.env,
                           DOTFILES_FIXTURE_SOURCE=str(self.source),
                           DOTFILES_FIXTURE_HOME=str(self.home),
                           DOTFILES_FIXTURE_UPDATE=update,
                           DOTFILES_FIXTURE_CONFIG=str(self.config()),
                           DOTFILES_FIXTURE_LOG=str(self.log),
                           DOTFILES_FIXTURE_COMPONENT=component,
                           DOTFILES_FIXTURE_ACTION=action,
                           DOTFILES_FIXTURE_ROLE=role,
                           DOTFILES_FIXTURE_MISSING_LAUNCHER=missing_launcher)
        if staged is not None:
            environment["DOTFILES_FIXTURE_STAGED"] = str(staged)
        if paused is not None:
            environment["DOTFILES_FIXTURE_PAUSED"] = str(paused)
        if resume is not None:
            environment["DOTFILES_FIXTURE_RESUME"] = str(resume)
        if gitbash is not None:
            environment["DOTFILES_FIXTURE_GITBASH"] = str(gitbash)
        if recovery is not None:
            environment["DOTFILES_FIXTURE_RECOVERY"] = str(recovery)
        if refuse_record:
            environment["DOTFILES_FIXTURE_REFUSE_RECORD"] = "1"
        return environment

    def start(self, **kwargs):
        return subprocess.Popen([POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive",
                                 "-File", str(self.harness)],
                                env=self.fixture_environment(**kwargs), cwd=self.root,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def invoke(self, component="chezmoi", update="", action="", staged=None, role="",
               gitbash=None, missing_launcher="", refuse_record=False, recovery=None):
        if self.log.exists():
            self.log.unlink()
        result = subprocess.run([POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive",
                                 "-File", str(self.harness)],
                                env=self.fixture_environment(component=component, update=update,
                                                             action=action, staged=staged, role=role,
                                                             gitbash=gitbash,
                                                             missing_launcher=missing_launcher,
                                                             refuse_record=refuse_record,
                                                             recovery=recovery),
                                cwd=self.root, capture_output=True,
                                text=True, timeout=120)
        return result

    def logged(self):
        if not self.log.exists():
            return []
        return [line for line in self.log.read_text(encoding="utf-8").splitlines() if line]

    def requests(self):
        return [line for line in self.logged() if not line.startswith(("probe:", "staged:"))]

    def staged(self):
        return [line[len("staged:"):] for line in self.logged() if line.startswith("staged:")]

    def probes(self):
        return [line[len("probe:"):] for line in self.logged() if line.startswith("probe:")]

    def record(self, component="chezmoi", target="windows-x86_64"):
        path = self.home / ".local/state/dotfiles/installations.tsv"
        if not path.exists():
            return None
        columns = ("component", "provider", "target", "version", "artifact",
                   "evidence", "probe", "accepted", "leaf")
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            fields = line.split("|")
            self.assertIn(len(fields), (8, 9), line)
            if fields[0] == component and fields[2] == target:
                return dict(zip(columns, fields + [""] * (9 - len(fields))))
        return None

    def leaf_path(self, component="chezmoi"):
        relative = ".local/bin/chezmoi.exe" if component == "chezmoi" else ".pixi/bin/pixi.exe"
        return self.home / relative

    def leaf(self, component="chezmoi"):
        path = self.leaf_path(component)
        return path if path.exists() else None

    def place_leaf(self, payload, component="chezmoi"):
        path = self.leaf_path(component)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        return path

    def assert_preserved(self, path, payload):
        self.assertEqual(path.read_bytes(), payload)
        leftovers = [entry.name for entry in path.parent.iterdir() if entry.name != path.name]
        self.assertEqual(leftovers, [])

    # ------------------------------------------------------------------
    # Manager-scoped preflight
    # ------------------------------------------------------------------

    def test_a_manager_update_preflight_ignores_unrelated_device_aliases(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "device.exe").write_bytes(b"device binary\n")
        outside_directory = self.root / "outside-directory"
        outside_directory.mkdir()
        try:
            (self.home / ".codex").symlink_to(outside_directory, target_is_directory=True)
            bun = self.home / ".bun/bin/bun.exe"
            bun.parent.mkdir(parents=True)
            bun.symlink_to(outside / "device.exe")
            chezmoi = self.home / ".local/bin/chezmoi.exe"
            chezmoi.parent.mkdir(parents=True)
            chezmoi.symlink_to(outside / "device.exe")
        except OSError:
            self.skipTest("OS policy prohibits creating the test symlink")
        result = self.invoke(action="assert-update-state", update="pixi")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_manager_update_preflight_keeps_the_selected_manager_strict(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "device.exe").write_bytes(b"device binary\n")
        try:
            pixi = self.home / ".pixi/bin/pixi.exe"
            pixi.parent.mkdir(parents=True)
            pixi.symlink_to(outside / "device.exe")
        except OSError:
            self.skipTest("OS policy prohibits creating the test symlink")
        result = self.invoke(action="assert-update-state", update="pixi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlink or reparse", result.stderr)
        # The unselected manager's own path is outside this run's guard.
        self.assertEqual(self.invoke(action="assert-update-state", update="chezmoi").returncode, 0)

    def test_a_manager_update_preflight_rejects_the_receipt_alias(self):
        outside = self.root / "outside-receipt.tsv"
        outside.write_text("# header\n", encoding="utf-8")
        state = self.home / ".local/state/dotfiles"
        state.mkdir(parents=True)
        try:
            (state / "installations.tsv").symlink_to(outside)
        except OSError:
            self.skipTest("OS policy prohibits creating the test symlink")
        result = self.invoke(action="assert-update-state", update="pixi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlink or reparse", result.stderr)

    def test_a_release_update_prepares_no_unrelated_state(self):
        config = self.root / "outside-config"
        config.mkdir()
        (config / "device.toml").write_bytes(b"device\n")
        local = self.root / "outside-local"
        local.mkdir()
        (local / "device.bin").write_bytes(b"device\n")
        try:
            (self.home / ".config").symlink_to(config, target_is_directory=True)
            (self.home / ".local").symlink_to(local, target_is_directory=True)
        except OSError:
            self.skipTest("OS policy prohibits creating the test symlink")
        result = self.invoke(action="prepare-release-state")
        self.assertEqual(result.returncode, 0, result.stderr)
        # The unrelated aliases stay untouched; the release-only preparer
        # creates nothing, not even the ordinary state directories.
        self.assertEqual(sorted(entry.name for entry in config.iterdir()), ["device.toml"])
        self.assertEqual(sorted(entry.name for entry in local.iterdir()), ["device.bin"])
        self.assertEqual((config / "device.toml").read_bytes(), b"device\n")
        self.assertFalse((self.home / ".local/bin").exists())

    def test_a_cold_manager_update_creates_only_its_own_parents(self):
        config = self.root / "outside-config"
        config.mkdir()
        sentinel = config / "device.toml"
        sentinel.write_bytes(b"device\n")
        try:
            (self.home / ".config").symlink_to(config, target_is_directory=True)
        except OSError:
            self.skipTest("OS policy prohibits creating the test symlink")
        archive, member = self.serve_pixi("0.85.0")
        result = self.invoke("pixi", update="pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.leaf("pixi").read_bytes(), member)
        self.assertEqual(sorted(entry.name for entry in config.iterdir()), ["device.toml"])
        self.assertEqual(sentinel.read_bytes(), b"device\n")

    # ------------------------------------------------------------------
    # Cold install, warm reuse, and record shape
    # ------------------------------------------------------------------

    def test_cold_chezmoi_install_verifies_and_records_both_digests(self):
        payload = self.serve_chezmoi("2.74.2")
        result = self.invoke("chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.leaf().read_bytes(), payload)
        self.assertEqual(self.staged(), ["artifact.exe"])
        self.assertEqual(len(self.probes()), 1)
        self.assertTrue(self.probes()[0].endswith("artifact.exe"), self.probes()[0])
        row = self.record()
        self.assertEqual(row["component"], "chezmoi")
        self.assertEqual(row["provider"], "github-tag")
        self.assertEqual(row["target"], "windows-x86_64")
        self.assertEqual(row["version"], "2.74.2")
        self.assertEqual(row["artifact"], asset("chezmoi", "2.74.2"))
        self.assertEqual(row["evidence"], f"sha256:{sha(payload)}@{asset('chezmoi', '2.74.2')}")
        self.assertEqual(row["probe"], "chezmoi version v2.74.2")
        self.assertRegex(row["accepted"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertEqual(row["leaf"], sha(payload))
        self.assertEqual(self.requests(), [latest_url("chezmoi"),
                                          evidence_url("chezmoi", "2.74.2"),
                                          asset("chezmoi", "2.74.2")])

    def test_a_zip_records_the_archive_and_the_installed_member_separately(self):
        archive, member = self.serve_pixi("0.85.0")
        result = self.invoke("pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.staged(), ["artifact.zip"])
        self.assertTrue(self.probes()[0].endswith("pixi.exe"), self.probes()[0])
        self.assertEqual(self.leaf("pixi").read_bytes(), member)
        row = self.record("pixi")
        self.assertEqual(row["evidence"], f"sha256:{sha(archive)}@{asset('pixi', '0.85.0')}")
        self.assertEqual(row["leaf"], sha(member))
        self.assertNotEqual(row["evidence"].split("@")[0], "sha256:" + row["leaf"])

    def test_warm_apply_reuses_the_accepted_installation_without_a_request(self):
        payload = self.serve_chezmoi("2.74.2")
        self.assertEqual(self.invoke("chezmoi").returncode, 0)
        self.clear_network()
        result = self.invoke("chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("chezmoi: reusing the accepted installation 2.74.2", result.stdout)
        self.assertEqual(self.requests(), [])
        self.assertEqual(self.leaf().read_bytes(), payload)
        self.assertEqual(self.record()["version"], "2.74.2")

    # ------------------------------------------------------------------
    # Preservation of unproven device state
    # ------------------------------------------------------------------

    def test_an_unproven_device_file_is_preserved_and_never_executed(self):
        payload = b"device-owned-binary\n"
        self.place_leaf(payload)
        self.serve_chezmoi("2.74.2")
        result = self.invoke("chezmoi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot prove", result.stderr)
        self.assertEqual(self.probes(), [])
        self.assertEqual(self.requests(), [])
        self.assertEqual(self.leaf().read_bytes(), payload)
        self.assertIsNone(self.record())

    def test_a_modified_leaf_is_repaired_from_the_exact_recorded_artifact(self):
        self.serve_chezmoi("2.74.2")
        self.assertEqual(self.invoke("chezmoi").returncode, 0)
        self.leaf().write_bytes(b"tampered\n")
        self.clear_network()
        self.serve_chezmoi("2.74.2")
        self.redirects.clear()  # a repair fetches the accepted artifact, never metadata
        self.texts.clear()
        result = self.invoke("chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("repaired the accepted installation 2.74.2", result.stdout)
        self.assertEqual(self.leaf().read_bytes(), chezmoi_bytes("2.74.2"))
        self.assertEqual(self.requests(), [asset("chezmoi", "2.74.2")])
        self.assertEqual(self.record()["version"], "2.74.2")

    def test_an_accepted_artifact_that_no_longer_matches_the_policy_is_refused(self):
        self.serve_chezmoi("2.74.2")
        self.assertEqual(self.invoke("chezmoi").returncode, 0)
        self.leaf().write_bytes(b"tampered\n")
        catalog = (self.source / "deployment/releases.tsv").read_text()
        original = policy_rows()["chezmoi"][7]
        catalog = catalog.replace(original, original + "-renamed", 1)
        (self.source / "deployment/releases.tsv").write_text(catalog)
        self.clear_network()
        result = self.invoke("chezmoi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no longer matches", result.stderr)
        self.assertEqual(self.leaf().read_bytes(), b"tampered\n")
        self.assertEqual(self.requests(), [])

    # ------------------------------------------------------------------
    # Verification failures
    # ------------------------------------------------------------------

    def test_missing_trust_evidence_installs_nothing(self):
        payload = chezmoi_bytes("2.74.2")
        artifact = asset("chezmoi", "2.74.2")
        self.redirects[latest_url("chezmoi")] = "https://github.com/twpayne/chezmoi/releases/tag/v2.74.2"
        path = self.fixture / "chezmoi.exe"
        path.write_bytes(payload)
        self.downloads[artifact] = str(path)
        result = self.invoke("chezmoi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no digest", result.stderr)
        self.assertIsNone(self.leaf())
        self.assertIsNone(self.record())

    def test_a_wrong_digest_never_publishes_or_records(self):
        self.serve_chezmoi("2.74.2", digest="0" * 64)
        result = self.invoke("chezmoi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SHA-256 mismatch", result.stderr)
        self.assertIsNone(self.leaf())
        self.assertIsNone(self.record())

    def test_a_failed_update_preserves_the_previous_release(self):
        self.serve_chezmoi("2.74.1")
        self.assertEqual(self.invoke("chezmoi").returncode, 0)
        previous = self.leaf().read_bytes()
        self.clear_network()
        self.serve_chezmoi("2.74.2", digest="0" * 64)
        result = self.invoke("chezmoi", update="chezmoi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SHA-256 mismatch", result.stderr)
        self.assertEqual(self.leaf().read_bytes(), previous)
        self.assertEqual(self.record()["version"], "2.74.1")
        self.assert_preserved(self.leaf(), previous)

    # ------------------------------------------------------------------
    # Explicit update
    # ------------------------------------------------------------------

    def test_an_explicit_update_resolves_once_and_advances(self):
        self.serve_chezmoi("2.74.1")
        self.assertEqual(self.invoke("chezmoi").returncode, 0)
        self.clear_network()
        payload = self.serve_chezmoi("2.74.2")
        result = self.invoke("chezmoi", update="chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("updated to 2.74.2", result.stdout)
        self.assertEqual(self.leaf().read_bytes(), payload)
        self.assertEqual(self.record()["version"], "2.74.2")
        self.assertEqual(self.requests(), [latest_url("chezmoi"),
                                          evidence_url("chezmoi", "2.74.2"),
                                          asset("chezmoi", "2.74.2")])

    def test_an_update_that_points_backward_preserves_the_accepted_release(self):
        self.serve_chezmoi("2.74.2")
        self.assertEqual(self.invoke("chezmoi").returncode, 0)
        payload = self.leaf().read_bytes()
        self.clear_network()
        self.serve_chezmoi("2.74.1")
        result = self.invoke("chezmoi", update="chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("accepted installation 2.74.2 is preserved", result.stdout)
        self.assertEqual(self.leaf().read_bytes(), payload)
        self.assertEqual(self.record()["version"], "2.74.2")
        self.assertEqual(self.requests(), [latest_url("chezmoi")])

    def test_an_unorderable_update_preserves_the_accepted_release(self):
        # A pre-release suffix is not a dotted numeric version, so the
        # comparator cannot order it. It must not replace an accepted 9.9.9
        # with 9.9.8-rc.1.
        member = self.accept_pixi("9.9.9")
        self.redirects[latest_url("pixi")] = "https://github.com/prefix-dev/pixi/releases/tag/v9.9.8-rc.1"
        result = self.invoke("pixi", update="pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("accepted installation 9.9.9 is preserved", result.stdout)
        self.assertEqual(self.requests(), [latest_url("pixi")])
        self.assertEqual(self.leaf("pixi").read_bytes(), member)
        self.assertEqual(self.record("pixi")["version"], "9.9.9")

    def test_an_equal_numeric_update_repairs_the_exact_accepted_release(self):
        # 9.9.9.0 is the same numeric release as 9.9.9. The exact accepted
        # version stays the decision's version: the broken leaf is repaired
        # from the receipt's 9.9.9 artifact, not replaced by a candidate.
        member = self.accept_pixi("9.9.9")
        self.leaf("pixi").write_bytes(b"tampered\n")
        self.redirects[latest_url("pixi")] = "https://github.com/prefix-dev/pixi/releases/tag/v9.9.9.0"
        archive, _ = pixi_archive("9.9.9")
        path = self.fixture / "pixi-9.9.9.zip"
        path.write_bytes(archive)
        self.downloads[asset("pixi", "9.9.9")] = str(path)
        result = self.invoke("pixi", update="pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("repaired the accepted installation 9.9.9", result.stdout)
        self.assertEqual(self.requests(), [latest_url("pixi"), asset("pixi", "9.9.9")])
        self.assertEqual(self.leaf("pixi").read_bytes(), member)
        self.assertEqual(self.record("pixi")["version"], "9.9.9")

    def test_an_unorderable_update_preserves_a_proven_legacy_installation(self):
        member = pixi_archive("9.9.9")[1]
        self.place_leaf(member, "pixi")
        self.adopt("pixi", "9.9.9")
        self.redirects[latest_url("pixi")] = "https://github.com/prefix-dev/pixi/releases/tag/v9.9.8-rc.1"
        result = self.invoke("pixi", update="pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("adopted the proven managed installation 9.9.9", result.stdout)
        self.assertIn("accepted installation 9.9.9 is preserved", result.stdout)
        self.assertEqual(self.requests(), [latest_url("pixi")])
        self.assertEqual(self.leaf("pixi").read_bytes(), member)
        row = self.record("pixi")
        self.assertEqual(row["provider"], "adopted")
        self.assertEqual(row["version"], "9.9.9")

    def test_an_update_that_resolves_to_the_accepted_release_repairs_it(self):
        self.serve_chezmoi("2.74.2")
        self.assertEqual(self.invoke("chezmoi").returncode, 0)
        self.leaf().write_bytes(b"tampered\n")
        self.clear_network()
        self.serve_chezmoi("2.74.2")
        result = self.invoke("chezmoi", update="chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("repaired the accepted installation 2.74.2", result.stdout)
        self.assertEqual(self.leaf().read_bytes(), chezmoi_bytes("2.74.2"))

    # ------------------------------------------------------------------
    # Historical adoption
    # ------------------------------------------------------------------

    def test_a_proven_legacy_installation_is_adopted_without_network_then_repaired(self):
        payload = chezmoi_bytes("2.73.3")
        self.place_leaf(payload)
        self.adopt("chezmoi", "2.73.3")
        result = self.invoke("chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("adopted the proven managed installation 2.73.3", result.stdout)
        self.assertEqual(self.requests(), [])
        self.assertEqual(self.leaf().read_bytes(), payload)
        row = self.record()
        self.assertEqual(row["provider"], "adopted")
        self.assertEqual(row["version"], "2.73.3")
        self.assertEqual(row["evidence"], f"sha256:{sha(payload)}@{asset('chezmoi', '2.73.3')}")
        self.assertEqual(row["leaf"], sha(payload))
        # The accepted identity is repaired from the same bytes it names.
        self.leaf().unlink()
        self.clear_network()
        path = self.fixture / "adopted.exe"
        path.write_bytes(payload)
        self.downloads[asset("chezmoi", "2.73.3")] = str(path)
        result = self.invoke("chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("repaired the accepted installation 2.73.3", result.stdout)
        self.assertEqual(self.leaf().read_bytes(), payload)
        self.assertEqual(self.requests(), [asset("chezmoi", "2.73.3")])

    def test_a_legacy_version_claim_without_the_historical_bytes_is_preserved(self):
        payload = b"device-owned-version-claim:2.73.3\n"
        self.place_leaf(payload)
        self.adopt("chezmoi", "2.73.3")
        result = self.invoke("chezmoi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot prove", result.stderr)
        self.assertEqual(self.probes(), [])
        self.assertEqual(self.leaf().read_bytes(), payload)
        self.assertIsNone(self.record())

    # ------------------------------------------------------------------
    # Receipt validation and compatibility
    # ------------------------------------------------------------------

    def write_record(self, line, header="# component|provider|target|version|artifact|evidence|probe|accepted|leaf\n"):
        path = self.home / ".local/state/dotfiles/installations.tsv"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(header + line, encoding="utf-8")
        return path

    def test_a_malformed_receipt_stops_before_anything_is_downloaded_or_written(self):
        path = self.write_record("chezmoi|github-tag|windows-x86_64|2.74.2|https://x|sha256:abc|probe|now\n")
        payload = chezmoi_bytes("2.74.2")
        self.serve_chezmoi("2.74.2")
        result = self.invoke("chezmoi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid installation record", result.stderr)
        self.assertEqual(self.requests(), [])
        self.assertIsNone(self.leaf())
        self.assertIn("sha256:abc", path.read_text())

    def test_an_unselected_receipt_field_error_does_not_block_the_selected_manager(self):
        # The same receipt the plan now stops reading for an unselected
        # component: its field error belongs to chezmoi, and a pixi-only
        # update neither reads nor rewrites that identity.
        path = self.write_record("chezmoi|github-tag|windows-x86_64|2.74.2|https://x|sha256:abc|probe|now\n")
        archive, member = self.serve_pixi("0.85.0")
        result = self.invoke("pixi", update="pixi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.leaf("pixi").read_bytes(), member)
        self.assertEqual(self.record("pixi")["version"], "0.85.0")
        # Publishing keeps the unselected row's own bytes, unresolved.
        self.assertIn("sha256:abc", path.read_text())

    def test_an_unselected_receipt_structural_error_still_stops_the_selected_manager(self):
        path = self.write_record("chezmoi|GitHub-Tag|windows-x86_64|2.74.2|https://x|sha256:abc|probe|now\n")
        self.serve_pixi("0.85.0")
        result = self.invoke("pixi", update="pixi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid installation record provider", result.stderr)
        self.assertEqual(self.requests(), [])
        self.assertIsNone(self.leaf("pixi"))
        self.assertIn("GitHub-Tag", path.read_text())

    def test_a_directory_at_the_receipt_path_stops_before_any_write(self):
        path = self.home / ".local/state/dotfiles/installations.tsv"
        path.mkdir(parents=True)
        self.serve_chezmoi("2.74.2")
        result = self.invoke("chezmoi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not a regular file", result.stderr)
        self.assertEqual(self.requests(), [])
        self.assertIsNone(self.leaf())

    def test_an_eight_field_receipt_is_readable_and_repair_records_the_leaf(self):
        payload = chezmoi_bytes("2.74.2")
        artifact = asset("chezmoi", "2.74.2")
        self.write_record(
            f"chezmoi|github-tag|windows-x86_64|2.74.2|{artifact}|sha256:{sha(payload)}@{artifact}|chezmoi version v2.74.2|now\n",
            header="# component|provider|target|version|artifact|evidence|probe|accepted\n")
        self.clear_network()
        path = self.fixture / "older-receipt.exe"
        path.write_bytes(payload)
        self.downloads[artifact] = str(path)
        result = self.invoke("chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("repaired the accepted installation 2.74.2", result.stdout)
        row = self.record()
        self.assertEqual(row["version"], "2.74.2")
        self.assertEqual(row["leaf"], sha(payload))
        self.assertEqual(self.leaf().read_bytes(), payload)
        self.assertEqual(self.requests(), [artifact])

    def test_a_receipt_for_another_target_is_not_reused(self):
        payload = chezmoi_bytes("2.74.2")
        artifact = asset("chezmoi", "2.74.2")
        self.write_record(
            f"chezmoi|github-tag|linux-x86_64|1.0.0|{artifact}|sha256:{'a' * 64}@{artifact}|chezmoi version v1.0.0|now|{'a' * 64}\n")
        self.serve_chezmoi("2.74.2")
        result = self.invoke("chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"accepted 2.74.2", result.stdout)
        self.assertEqual(self.requests(), [latest_url("chezmoi"),
                                          evidence_url("chezmoi", "2.74.2"),
                                          artifact])
        self.assertEqual(self.record()["version"], "2.74.2")
        self.assertEqual(self.record()["target"], "windows-x86_64")

    # ------------------------------------------------------------------
    # Policy and adoption table validation
    # ------------------------------------------------------------------

    def test_a_policy_without_a_windows_row_is_rejected_before_any_download(self):
        rows = policy_rows()
        catalog = "".join("|".join(row).replace("windows-x86_64", "linux-x86_64", 1) + "\n"
                          for row in rows.values())
        (self.source / "deployment/releases.tsv").write_text(catalog)
        self.serve_chezmoi("2.74.2")
        result = self.invoke("chezmoi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no windows-x86_64 row for", result.stderr)
        self.assertEqual(self.requests(), [])
        self.assertIsNone(self.leaf())

    def test_a_malformed_policy_record_is_rejected_before_any_download(self):
        row = policy_rows()["chezmoi"]
        (self.source / "deployment/releases.tsv").write_text("|".join(row[:-1]) + "\n")
        self.serve_chezmoi("2.74.2")
        result = self.invoke("chezmoi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("expected 10 columns", result.stderr)
        self.assertEqual(self.requests(), [])
        self.assertIsNone(self.leaf())

    def test_a_malformed_adoption_record_is_rejected_before_any_write(self):
        (self.source / "deployment/windows-adoption.tsv").write_text(
            ADOPTION_HEADER + "chezmoi|windows-x86_64|2.73.3|not-a-digest\n")
        result = self.invoke("chezmoi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("expected 6 columns", result.stderr)
        self.assertEqual(self.requests(), [])
        self.assertIsNone(self.leaf())

    def test_shared_adoption_rows_for_other_components_and_targets_are_ignored(self):
        payload = chezmoi_bytes("2.73.3")
        self.place_leaf(payload)
        digest = sha(payload)
        # The shared table after consolidation: an overlapping Linux row and
        # an unrelated component beside the Windows evidence. The Linux row's
        # digests are not the Windows component's, so a reader that took the
        # first row would adopt the wrong bytes (or reject the plan).
        table = (ADOPTION_HEADER
                 + f"pixi|linux-x86_64|9.9.9|{'1' * 64}|{'2' * 64}|unrelated Linux evidence\n"
                 + f"chezmoi|windows-x86_64|2.73.3|{digest}|{digest}|prior Windows bootstrap\n"
                 + f"mihomo|windows-x86_64|9.9.9|{'3' * 64}|{'4' * 64}|a component this seam does not manage\n")
        (self.source / "deployment/windows-adoption.tsv").write_text(table)
        result = self.invoke("chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("adopted the proven managed installation 2.73.3", result.stdout)
        self.assertEqual(self.requests(), [])
        self.assertEqual(self.record()["leaf"], digest)

    def test_the_shared_adoption_path_is_a_one_line_swap(self):
        payload = chezmoi_bytes("2.73.3")
        self.place_leaf(payload)
        digest = sha(payload)
        # Consolidation moves the rows into the shared six-column table and
        # changes the catalog constant. Nothing else in the reader changes.
        module = self.source / "deployment/windows-releases.ps1"
        module.write_text(module.read_text().replace(
            "$script:ReleaseAdoptionCatalog = 'deployment/windows-adoption.tsv'",
            "$script:ReleaseAdoptionCatalog = 'deployment/release-adoption.tsv'"))
        (self.source / "deployment/windows-adoption.tsv").unlink()
        (self.source / "deployment/release-adoption.tsv").write_text(
            ADOPTION_HEADER
            + f"pixi|linux-x86_64|9.9.9|{'1' * 64}|{'2' * 64}|unrelated Linux evidence\n"
            + f"chezmoi|windows-x86_64|2.73.3|{digest}|{digest}|prior Windows bootstrap\n")
        result = self.invoke("chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("adopted the proven managed installation 2.73.3", result.stdout)
        self.assertEqual(self.record()["version"], "2.73.3")

    # ------------------------------------------------------------------
    # Publication transaction
    # ------------------------------------------------------------------

    def test_a_pre_publication_copy_failure_keeps_the_live_binary(self):
        payload = b"live-binary\n"
        self.place_leaf(payload)
        result = self.invoke(action="publish-missing-stage", staged=self.root / "absent")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.leaf().read_bytes(), payload)
        self.assert_preserved(self.leaf(), payload)
        self.assertIsNone(self.record())

    def test_a_pre_publication_stage_digest_failure_keeps_the_live_binary(self):
        payload = b"live-binary\n"
        self.place_leaf(payload)
        staged = self.root / "staged.exe"
        staged.write_bytes(b"staged-candidate\n")
        result = self.invoke(action="publish-staged-hash-failure", staged=staged)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("did not copy intact", result.stderr)
        self.assertEqual(self.leaf().read_bytes(), payload)
        self.assert_preserved(self.leaf(), payload)
        self.assertIsNone(self.record())

    def test_a_refused_receipt_write_restores_the_previous_binary(self):
        payload = b"live-binary\n"
        self.place_leaf(payload)
        staged = self.root / "staged.exe"
        staged.write_bytes(b"staged-candidate\n")
        result = self.invoke(action="publish-refused-record", staged=staged)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("installation record was refused", result.stderr)
        self.assertEqual(self.leaf().read_bytes(), payload)
        self.assert_preserved(self.leaf(), payload)
        self.assertIsNone(self.record())

    def test_publication_refuses_an_invalid_existing_receipt_without_a_live_file(self):
        staged = self.root / "staged.exe"
        payload = b"chezmoi-fixture:2.73.3"
        staged.write_bytes(payload)
        digest = sha(payload)
        artifact = "https://example.invalid/archive"
        valid = (f"chezmoi|github-tag|windows-x86_64|2.73.3|{artifact}|sha256:{digest}@{artifact}|"
                 f"chezmoi version v2.73.3|2026-01-01T00:00:00Z|{digest}\n")
        for name, line, expected in (
            ("duplicate", valid + valid, "duplicate installation record"),
            ("provider", valid.replace("|github-tag|", "|GitHub-Tag|"),
             "invalid installation record provider"),
        ):
            with self.subTest(case=name):
                self.write_record(line)
                result = self.invoke(action="publish-existing-receipt", staged=staged)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)
                self.assertIsNone(self.leaf())
                self.assertEqual(
                    [entry.name for entry in (self.home / ".local/bin").iterdir()], [])

    def test_an_interrupted_publication_recovers_the_accepted_release_offline(self):
        self.serve_chezmoi("2.74.1")
        self.assertEqual(self.invoke("chezmoi").returncode, 0)
        accepted = self.leaf().read_bytes()
        candidate = chezmoi_bytes("2.74.2")
        staged = self.root / "candidate.exe"
        staged.write_bytes(candidate)
        # A kill between the atomic replacement and the receipt write must
        # leave the live manager present, with the accepted bytes backed up.
        interrupted = self.invoke(action="publish-interrupted", staged=staged)
        self.assertEqual(interrupted.returncode, 9, interrupted.stderr)
        self.assertEqual(self.leaf().read_bytes(), candidate)
        self.assertEqual(self.record()["version"], "2.74.1")
        backups = [entry for entry in (self.home / ".local/bin").iterdir()
                   if entry.name.startswith(".chezmoi.exe.previous-")]
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), accepted)
        # The retry restores the digest-checked backup and needs no request.
        self.clear_network()
        result = self.invoke("chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("restored the accepted installation from an interrupted publication", result.stdout)
        self.assertIn("reusing the accepted installation 2.74.1", result.stdout)
        self.assertEqual(self.requests(), [])
        self.assertEqual(self.leaf().read_bytes(), accepted)
        self.assertEqual(self.record()["version"], "2.74.1")
        # The source backup is not consumed: matching bytes do not prove the
        # path is this transaction's, so recovery publishes from a copy.
        remaining = [entry for entry in (self.home / ".local/bin").iterdir()
                     if entry.name != "chezmoi.exe"]
        self.assertEqual(len(remaining), 1)
        self.assertTrue(remaining[0].name.startswith(".chezmoi.exe.previous-"))
        self.assertEqual(remaining[0].read_bytes(), accepted)

    def test_an_interrupted_cold_publication_preserves_the_candidate(self):
        candidate = chezmoi_bytes("2.74.2")
        staged = self.root / "candidate.exe"
        staged.write_bytes(candidate)
        interrupted = self.invoke(action="publish-interrupted", staged=staged)
        self.assertEqual(interrupted.returncode, 9, interrupted.stderr)
        # With no receipt, the candidate stays exactly where the interrupted
        # publication put it; a retry neither adopts nor deletes it.
        self.assertEqual(self.leaf().read_bytes(), candidate)
        self.assertIsNone(self.record())
        result = self.invoke("chezmoi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot prove", result.stderr)
        self.assertEqual(self.probes(), [])
        self.assertEqual(self.leaf().read_bytes(), candidate)
        self.assertIsNone(self.record())

    def test_two_applies_cannot_interleave_publication_and_receipt(self):
        self.serve_chezmoi("2.74.1")
        self.assertEqual(self.invoke("chezmoi").returncode, 0)
        self.serve_chezmoi("2.74.2")
        paused = self.root / "holder-paused"
        resume = self.root / "holder-resume"
        processes = []
        holder = self.start(component="chezmoi", update="chezmoi", role="hold",
                            paused=paused, resume=resume)
        processes.append(holder)
        try:
            deadline = time.time() + 60
            while not paused.exists() and holder.poll() is None and time.time() < deadline:
                time.sleep(0.05)
            self.assertTrue(paused.exists(), "the held apply did not reach its receipt write")
            # The held apply has replaced the live bytes and has not written
            # the receipt: the exact window a second apply must not enter.
            self.assertEqual(self.leaf().read_bytes(), chezmoi_bytes("2.74.2"))
            self.assertEqual(self.record()["version"], "2.74.1")
            other = self.start(component="chezmoi", role="plain")
            processes.append(other)
            time.sleep(1.0)
            self.assertIsNone(other.poll(), "a second apply entered the transaction")
            resume.write_text("resume\n", encoding="utf-8")
            holder_stdout, holder_stderr = holder.communicate(timeout=120)
            self.assertEqual(holder.returncode, 0, holder_stderr)
            self.assertIn("updated to 2.74.2", holder_stdout)
            other_stdout, other_stderr = other.communicate(timeout=120)
            self.assertEqual(other.returncode, 0, other_stderr)
            self.assertIn("waiting for another deployment to finish", other_stdout)
            self.assertIn("reusing the accepted installation 2.74.2", other_stdout)
            self.assertEqual(self.record()["version"], "2.74.2")
            self.assertEqual(self.leaf().read_bytes(), chezmoi_bytes("2.74.2"))
            self.assertEqual(
                [entry.name for entry in (self.home / ".local/bin").iterdir()
                 if entry.name != "chezmoi.exe"], [])
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()

    def test_a_symlinked_backup_is_never_published_as_the_manager(self):
        self.serve_chezmoi("2.74.1")
        self.assertEqual(self.invoke("chezmoi").returncode, 0)
        accepted = chezmoi_bytes("2.74.1")
        self.leaf().write_bytes(b"tampered\n")
        outside = self.root / "device-bytes.exe"
        outside.write_bytes(accepted)
        backup = self.home / ".local/bin/.chezmoi.exe.previous-0123456789abcdef0123456789abcdef"
        try:
            backup.symlink_to(outside)
        except OSError:
            self.skipTest("OS policy prohibits creating the test symlink")
        self.clear_network()
        result = self.invoke("chezmoi")
        self.assertNotEqual(result.returncode, 0)  # a repair would need the network
        self.assertTrue(backup.is_symlink())
        self.assertEqual(outside.read_bytes(), accepted)
        self.assertEqual(self.leaf().read_bytes(), b"tampered\n")
        self.assertEqual(self.probes(), [])

    def test_a_successful_update_keeps_an_unowned_backup_file(self):
        self.serve_chezmoi("2.74.1")
        self.assertEqual(self.invoke("chezmoi").returncode, 0)
        personal = self.home / ".local/bin/.chezmoi.exe.previous-personal"
        personal.write_bytes(b"device-owned\n")
        self.serve_chezmoi("2.74.2")
        result = self.invoke("chezmoi", update="chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        directory = self.home / ".local/bin"
        self.assertEqual(personal.read_bytes(), b"device-owned\n")
        self.assertEqual(
            [entry.name for entry in directory.iterdir() if entry.name != "chezmoi.exe"],
            [".chezmoi.exe.previous-personal"])

    def test_a_merely_matching_personal_copy_is_preserved_during_recovery(self):
        for live_state in ("missing", "mismatched"):
            with self.subTest(live=live_state):
                if self.home.exists():
                    shutil.rmtree(self.home)
                self.home.mkdir()
                (self.home / ".cache/tmp").mkdir(parents=True)
                accepted = self.serve_chezmoi("2.74.1")
                self.assertEqual(self.invoke("chezmoi").returncode, 0)
                personal = self.home / ".local/bin/.chezmoi.exe.previous-my-copy"
                personal.write_bytes(accepted)
                if live_state == "missing":
                    self.leaf().unlink()
                else:
                    self.leaf().write_bytes(b"tampered\n")
                self.clear_network()
                result = self.invoke("chezmoi")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("restored the accepted installation", result.stdout)
                self.assertIn("reusing the accepted installation 2.74.1", result.stdout)
                self.assertEqual(self.requests(), [])
                self.assertEqual(self.leaf().read_bytes(), accepted)
                self.assertEqual(personal.read_bytes(), accepted)
                self.assertEqual(
                    sorted(entry.name for entry in (self.home / ".local/bin").iterdir()),
                    [".chezmoi.exe.previous-my-copy", "chezmoi.exe"])

    def test_a_missing_live_manager_is_restored_from_its_backup_offline(self):
        accepted = self.serve_chezmoi("2.74.1")
        self.assertEqual(self.invoke("chezmoi").returncode, 0)
        leaf = self.leaf()
        backup = leaf.parent / ".chezmoi.exe.previous-0123456789abcdef0123456789abcdef"
        leaf.replace(backup)
        self.assertFalse(leaf.exists())
        self.clear_network()
        result = self.invoke("chezmoi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("restored the accepted installation from an interrupted publication", result.stdout)
        self.assertIn("reusing the accepted installation 2.74.1", result.stdout)
        self.assertEqual(leaf.read_bytes(), accepted)
        self.assertEqual(self.requests(), [])
        self.assertEqual(
            [entry.name for entry in leaf.parent.iterdir() if entry.name != "chezmoi.exe"],
            [backup.name])
        self.assertEqual(backup.read_bytes(), accepted)


    # ------------------------------------------------------------------
    # PortableGit provider slice
    # ------------------------------------------------------------------

    def test_portablegit_cold_install_publishes_the_exact_self_extractor(self):
        version = "2.56.1.windows.2"
        archive = self.serve_git_bash(version)
        result = self.invoke("git-bash", gitbash=self.git_bash_member(version))
        self.assertEqual(result.returncode, 0, result.stderr)
        entry = self.git_bash_entry()
        for launcher in ("bin/git.exe", "bin/bash.exe", "git-bash.exe"):
            self.assertEqual((entry / launcher).read_bytes(), git_bash_bytes(version))
        self.assertEqual(self.staged(), ["artifact.7z.exe"])
        row = self.record("git-bash")
        self.assertEqual(row["component"], "git-bash")
        self.assertEqual(row["provider"], "gitforwindows-tag")
        self.assertEqual(row["version"], version)
        self.assertEqual(row["artifact"], asset("git-bash", version))
        self.assertEqual(row["evidence"], f"sha256:{sha(archive)}@{asset('git-bash', version)}")
        self.assertEqual(row["probe"], f"git version {version}")
        self.assertEqual(row["leaf"], sha(git_bash_bytes(version)))
        self.assertEqual(self.requests(), [latest_url("git-bash"),
                                          listing_url("git-bash", version),
                                          asset("git-bash", version)])
        # The staged member is proven before publication, and the publication
        # proves the published member again under its own rollback scope.
        self.assertEqual(len(self.probes()), 2)
        self.assertTrue(self.probes()[0].replace("\\", "/").endswith("bin/git.exe"), self.probes()[0])
        self.assertTrue(self.probes()[1].replace("\\", "/").endswith("git-bash/bin/git.exe"), self.probes()[1])
        self.assertFalse(self.git_bash_recovery().exists())

    def pinned_environment(self, version):
        """The pinned asset record and archive the legacy path installs from."""
        # An ordinary run has already applied the source, so the managed data
        # directory the runtime is installed into exists.
        self.git_bash_entry().parent.mkdir(parents=True, exist_ok=True)
        archive = self.fixture / "pinned-portablegit.7z.exe"
        archive.write_bytes(b"pinned-portablegit-archive")
        self.env.update(DOTFILES_FIXTURE_PIN=version,
                        DOTFILES_FIXTURE_PIN_URL=asset("git-bash", version),
                        DOTFILES_FIXTURE_PIN_SHA256=sha(b"pinned-portablegit-archive"),
                        DOTFILES_FIXTURE_PINNED_ARCHIVE=str(archive))

    def test_the_pinned_path_records_the_runtime_it_publishes(self):
        pin = "2.56.0.windows.2"
        self.pinned_environment(pin)
        result = self.invoke(action="pinned", gitbash=self.git_bash_member(pin))
        self.assertEqual(result.returncode, 0, result.stderr)
        row = self.record("git-bash")
        self.assertEqual(row["provider"], "adopted")
        self.assertEqual(row["version"], pin)
        self.assertEqual(row["artifact"], asset("git-bash", pin))
        self.assertEqual(row["leaf"], sha(git_bash_bytes(pin)))
        # The release path can prove the runtime the pinned path installed, so
        # a later explicit update advances it instead of meeting a tree it
        # cannot own.
        result = self.invoke("git-bash")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"reusing the accepted installation {pin}", result.stdout)

    def test_the_pinned_path_leaves_a_recorded_runtime_alone(self):
        accepted = "2.56.1.windows.2"
        member = self.accept_git_bash(accepted)
        pin = "2.56.0.windows.2"
        self.pinned_environment(pin)
        result = self.invoke(action="pinned", gitbash=self.git_bash_member(pin))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("the installation record owns this runtime", result.stdout)
        # An ordinary apply can no longer move an accepted release back to the
        # repository pin: the runtime and its record are untouched.
        self.assertEqual((self.git_bash_entry() / "bin/git.exe").read_bytes(), member)
        self.assertEqual(self.record("git-bash")["version"], accepted)
        self.assertFalse(self.git_bash_recovery().exists())

    def test_an_ordinary_run_hands_a_recorded_runtime_to_the_release_path(self):
        text = (SOURCE / "deployment/windows.ps1").read_text(encoding="utf-8")
        self.assertRegex(
            text,
            r"if \(\$null -ne \(Read-ReleaseRecord \$TargetHome 'git-bash' \(Get-ReleaseTarget\)\)\) \{\s*"
            r"\$script:Step = 'install-managers\.git-bash'\s*Install-ReleaseManager 'git-bash' \$rows \$adoptionRows")

    def test_portablegit_requires_the_listing_digest_of_the_exact_asset(self):
        version = "2.56.1.windows.2"
        digest = "b" * 64
        cases = {
            "another asset": listing_html("git-bash", version, digest, "PortableGit-2.56.1.2-32-bit.7z.exe"),
            "repeated row": (listing_html("git-bash", version, digest)
                             + listing_html("git-bash", version, digest)),
            "no digest": ("<ul><li><a href=\"/git-for-windows/git/releases/download/"
                          f"v{version}/PortableGit-2.56.1.2-64-bit.7z.exe\">asset</a></li></ul>"),
        }
        for name, listing in cases.items():
            with self.subTest(case=name):
                self.serve_git_bash(version, digest=digest, listing=listing)
                result = self.invoke("git-bash", gitbash=self.git_bash_member(version))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("no digest", result.stderr)
                self.assertEqual(self.staged(), [])
                self.assertEqual(self.probes(), [])
                self.assertIsNone(self.record("git-bash"))
                self.assertFalse(self.git_bash_entry().exists())

    def test_portablegit_needs_the_publisher_listing_not_a_signature_claim(self):
        catalog = (self.source / "deployment/releases.tsv").read_text(encoding="utf-8")
        row = "|".join(policy_rows()["git-bash"])
        self.assertIn(row, catalog)
        (self.source / "deployment/releases.tsv").write_text(
            catalog.replace(row, row.replace("|github-listing|", "|authenticode;Johannes Schindelin|")),
            encoding="utf-8")
        result = self.invoke("git-bash", gitbash=self.git_bash_member("2.56.1.windows.2"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PortableGit evidence", result.stderr)
        self.assertEqual(self.requests(), [])
        self.assertFalse(self.git_bash_entry().exists())

    def test_portablegit_warm_apply_reuses_the_runtime_without_a_request(self):
        version = "2.56.1.windows.2"
        member = self.accept_git_bash(version)
        self.clear_network()
        result = self.invoke("git-bash")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"reusing the accepted installation {version}", result.stdout)
        self.assertEqual(self.requests(), [])
        self.assertEqual(len(self.probes()), 1)
        self.assertEqual((self.git_bash_entry() / "bin/git.exe").read_bytes(), member)

    def test_portablegit_repairs_the_member_from_the_recorded_self_extractor(self):
        version = "2.56.1.windows.2"
        member = self.accept_git_bash(version)
        (self.git_bash_entry() / "bin/git.exe").write_bytes(b"tampered\n")
        self.clear_network()
        archive = f"portablegit-fixture:{version}".encode()
        path = self.fixture / f"PortableGit-{version}.7z.exe"
        path.write_bytes(archive)
        self.downloads[asset("git-bash", version)] = str(path)
        result = self.invoke("git-bash", gitbash=self.git_bash_member(version))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("repaired the accepted installation", result.stdout)
        # A repair fetches the accepted artifact, never the channel or listing.
        self.assertEqual(self.requests(), [asset("git-bash", version)])
        self.assertEqual((self.git_bash_entry() / "bin/git.exe").read_bytes(), member)
        self.assertEqual(self.record("git-bash")["leaf"], sha(member))

    def test_portablegit_preserves_an_unproven_device_tree(self):
        version = "2.56.1.windows.2"
        self.serve_git_bash(version)
        entry = self.git_bash_entry()
        (entry / "bin").mkdir(parents=True)
        (entry / "bin/git.exe").write_bytes(git_bash_bytes("9.9.9"))
        (entry / "device-note.txt").write_bytes(b"device tree\n")
        for update in ("", "git-bash"):
            with self.subTest(update=update):
                result = self.invoke("git-bash", update=update, gitbash=self.git_bash_member(version))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("cannot prove", result.stderr)
                self.assertEqual(self.staged(), [])
                self.assertEqual(self.probes(), [])
                self.assertIsNone(self.record("git-bash"))
                self.assertEqual((entry / "bin/git.exe").read_bytes(), git_bash_bytes("9.9.9"))
                self.assertEqual((entry / "device-note.txt").read_bytes(), b"device tree\n")
                self.assertEqual(sorted(path.name for path in entry.iterdir()), ["bin", "device-note.txt"])

    def test_portablegit_preserves_a_file_at_the_managed_tree(self):
        version = "2.56.1.windows.2"
        self.serve_git_bash(version)
        entry = self.git_bash_entry()
        entry.parent.mkdir(parents=True)
        entry.write_bytes(b"device file\n")
        result = self.invoke("git-bash", update="git-bash", gitbash=self.git_bash_member(version))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("a file occupies", result.stderr)
        self.assertEqual(entry.read_bytes(), b"device file\n")
        self.assertEqual(self.staged(), [])

    def test_portablegit_update_replaces_the_tree_and_keeps_the_link_target(self):
        old, new = "2.56.1.windows.2", "2.56.2.windows.1"
        self.accept_git_bash(old)
        outside = self.root / "vendor/Atlassian.Bitbucket.dll"
        outside.parent.mkdir(parents=True)
        outside.write_bytes(b"fixture DLL")
        link = self.git_bash_entry() / "ucrt64/bin/Atlassian.Bitbucket.dll"
        link.parent.mkdir(parents=True)
        try:
            link.symlink_to(outside)
        except OSError:
            self.skipTest("OS policy prohibits creating the test symlink")
        self.serve_git_bash(new)
        result = self.invoke("git-bash", update="git-bash", gitbash=self.git_bash_member(new))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"updated to {new}", result.stdout)
        self.assertEqual((self.git_bash_entry() / "bin/git.exe").read_bytes(), git_bash_bytes(new))
        # The vendor link is removed as a link; the device file behind it stays.
        self.assertFalse(link.is_symlink())
        self.assertEqual(outside.read_bytes(), b"fixture DLL")
        self.assertFalse(self.git_bash_recovery().exists())
        self.assertEqual(self.record("git-bash")["version"], new)
        self.assertEqual(self.requests(), [latest_url("git-bash"),
                                          listing_url("git-bash", new),
                                          asset("git-bash", new)])

    def test_portablegit_refused_record_write_restores_the_previous_runtime(self):
        old, new = "2.56.1.windows.2", "2.56.2.windows.1"
        member = self.accept_git_bash(old)
        receipt = (self.home / ".local/state/dotfiles/installations.tsv").read_text(encoding="utf-8")
        self.serve_git_bash(new)
        result = self.invoke("git-bash", update="git-bash", gitbash=self.git_bash_member(new),
                             refuse_record=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("record was refused", result.stderr)
        self.assertEqual((self.git_bash_entry() / "bin/git.exe").read_bytes(), member)
        self.assertFalse(self.git_bash_recovery().exists())
        self.assertEqual((self.home / ".local/state/dotfiles/installations.tsv").read_text(encoding="utf-8"),
                         receipt)

    def test_portablegit_staged_tree_without_a_launcher_preserves_the_runtime(self):
        old, new = "2.56.1.windows.2", "2.56.2.windows.1"
        member = self.accept_git_bash(old)
        self.serve_git_bash(new)
        result = self.invoke("git-bash", update="git-bash", gitbash=self.git_bash_member(new),
                             missing_launcher="git-bash.exe")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing its launcher", result.stderr)
        # Only the accepted runtime was probed; the staged tree never was.
        self.assertEqual(len(self.probes()), 1)
        self.assertTrue(self.probes()[0].replace("\\", "/").endswith("git-bash/bin/git.exe"))
        self.assertEqual((self.git_bash_entry() / "bin/git.exe").read_bytes(), member)
        self.assertEqual(self.record("git-bash")["version"], old)

    def test_portablegit_restores_the_accepted_runtime_after_an_interrupted_publication(self):
        old, new = "2.56.1.windows.2", "2.56.2.windows.1"
        member = self.accept_git_bash(old)
        entry = self.git_bash_entry()
        # The interrupted state: the accepted runtime in the owned recovery,
        # an unverified candidate at the managed path, the receipt unchanged.
        for launcher in ("bin/git.exe", "bin/bash.exe", "git-bash.exe"):
            (entry / launcher).write_bytes(git_bash_bytes(new))
        recovery = self.git_bash_recovery()
        for launcher in ("bin/git.exe", "bin/bash.exe", "git-bash.exe"):
            path = recovery / launcher
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(member)
        marked = self.invoke(action="mark-recovery", recovery=recovery)
        self.assertEqual(marked.returncode, 0, marked.stderr)
        self.clear_network()
        result = self.invoke("git-bash")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("restored the accepted installation from an interrupted publication", result.stdout)
        self.assertIn(f"reusing the accepted installation {old}", result.stdout)
        self.assertEqual(self.requests(), [])
        self.assertEqual((entry / "bin/git.exe").read_bytes(), member)
        self.assertFalse(recovery.exists())
        self.assertEqual(self.record("git-bash")["version"], old)


class PortableGitProviderTests(unittest.TestCase):
    """The PortableGit policy row names its provider and its evidence."""

    def test_the_policy_names_the_official_tag_and_the_listing_evidence(self):
        row = policy_rows()["git-bash"]
        self.assertEqual(len(row), 10)
        self.assertEqual(row[0], "git-bash")
        self.assertEqual(row[1], "gitforwindows-tag")
        self.assertEqual(row[2], "windows-x86_64")
        self.assertEqual(row[3], "64")
        self.assertEqual(row[4], "stable")
        self.assertEqual(row[5], "latest")
        self.assertEqual(row[6], "https://gitforwindows.org/latest-tag.txt")
        self.assertEqual(
            row[7],
            "https://github.com/git-for-windows/git/releases/download/v{version}/"
            "PortableGit-{version_asset}-{token}-bit.7z.exe")
        self.assertEqual(row[8], "github-listing")
        self.assertEqual(row[9], "git version {version}")

    def test_the_policy_carries_no_repository_digest_for_portablegit(self):
        # The publisher's release listing is the only digest, and it moves with
        # the release. A committed digest would be a rolling pin this
        # repository cannot keep current.
        row = policy_rows()["git-bash"]
        self.assertNotRegex("|".join(row), r"[0-9a-f]{64}")

    def test_the_listing_binding_names_one_exact_asset(self):
        version = "2.56.1.windows.2"
        digest = "c" * 64
        listing = listing_html("git-bash", version, digest)
        self.assertIn("value=\"sha256:" + digest + "\"", listing)
        self.assertIn(f"v{version}/PortableGit-2.56.1.2-64-bit.7z.exe", listing)
        self.assertNotEqual(listing_url("git-bash", version), latest_url("git-bash"))

class AdoptionEvidenceTests(unittest.TestCase):
    """The repository's historical Windows evidence is the prior bootstrap's."""

    def rows(self):
        path = SOURCE / "deployment/windows-adoption.tsv"
        rows = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            fields = line.split("|")
            self.assertEqual(len(fields), 6, line)
            rows[fields[0]] = fields
        return rows

    def test_the_windows_adoption_rows_agree_with_the_prior_pins(self):
        assets = json.loads((SOURCE / "deployment/windows-assets.json").read_text(encoding="utf-8"))
        pins = {entry["name"]: entry for entry in assets}
        rows = self.rows()
        self.assertEqual(set(rows), {"pixi", "chezmoi"})
        pixi = rows["pixi"]
        self.assertEqual(pixi[1], "windows-x86_64")
        self.assertEqual(pixi[2], pins["pixi"]["version"])
        self.assertEqual(pixi[3], pins["pixi"]["sha256"])
        self.assertRegex(pixi[4], r"^[0-9a-f]{64}$")
        self.assertNotEqual(pixi[3], pixi[4])
        chezmoi = rows["chezmoi"]
        self.assertEqual(chezmoi[1], "windows-x86_64")
        self.assertEqual(chezmoi[2], pins["chezmoi"]["version"])
        self.assertEqual(chezmoi[3], pins["chezmoi"]["sha256"])
        self.assertEqual(chezmoi[3], chezmoi[4])

    def test_the_final_catalog_is_one_shared_six_column_table(self):
        # Consolidation: the two Windows rows move unchanged into the shared
        # table once this branch carries its six-column migration. The row
        # grammar is already the shared one, so nothing else changes.
        rows = self.rows()
        for fields in rows.values():
            self.assertEqual(len(fields), 6)
            self.assertIn(fields[1], ("windows-x86_64",))
        module = (SOURCE / "deployment/windows-releases.ps1").read_text(encoding="utf-8")
        self.assertIn("ReleaseAdoptionCatalog", module)
        self.assertIn("release-adoption.tsv", module)  # the consolidation target is named


@unittest.skipUnless(POWERSHELL, "set DOTFILES_TEST_POWERSHELL for the public Windows plans")
class PublicPlanTests(unittest.TestCase):
    """The public adapter keeps its offline plan and its scoped update."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-windows-plans-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device home"
        self.runtime = self.root / "powershell runtime"
        self.runtime.mkdir()
        self.env = os.environ.copy()
        for name in tuple(self.env):
            if name.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "CARGO_", "RUSTUP_", "ATUIN_", "UV_")):
                self.env.pop(name)
        self.env.update(HOME=str(self.runtime), USERPROFILE=str(self.runtime),
                        APPDATA=str(self.runtime / "roaming"),
                        LOCALAPPDATA=str(self.runtime / "local"),
                        DOTFILES_SKILLS_DIR=str(SOURCE / "tests/fixtures/skill-library"))

    def deploy(self, *arguments, env=None, home=None):
        return subprocess.run([POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive", "-File",
                               str(SOURCE / "bootstrap.ps1"), "-TargetHome", str(home or self.home), *arguments],
                              cwd=SOURCE, env=env or self.env, capture_output=True,
                              text=True, timeout=120)

    def plan(self, *arguments, env=None):
        result = self.deploy("-Plan", *arguments, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def record_for_home(self):
        path = self.home / ".local/state/dotfiles/installations.tsv"
        return path if path.exists() else None

    def seed_receipt(self, rows):
        state = self.home / ".local/state/dotfiles"
        state.mkdir(parents=True, exist_ok=True)
        columns = "component|provider|target|version|artifact|evidence|probe|accepted|leaf"
        (state / "installations.tsv").write_text("# " + columns + "\n" + "".join(row + "\n" for row in rows),
                                                 encoding="utf-8")

    def test_the_plan_reports_accepted_identities_from_the_isolated_home(self):
        artifact = "https://github.com/twpayne/chezmoi/releases/download/v9.9.9/chezmoi-windows-amd64.exe"
        self.seed_receipt([
            f"pixi|github-tag|windows-x86_64|9.9.8|{asset('pixi', '9.9.8')}|sha256:{'a' * 64}@{asset('pixi', '9.9.8')}|pixi 9.9.8|2026-01-01T00:00:00Z|{'b' * 64}",
            f"chezmoi|github-tag|windows-x86_64|9.9.9|{artifact}|sha256:{'c' * 64}@{artifact}|chezmoi version v9.9.9|2026-01-01T00:00:00Z|{'d' * 64}",
        ])
        before = sorted(path.relative_to(self.home).as_posix() for path in self.home.rglob("*"))
        plan = self.plan()
        after = sorted(path.relative_to(self.home).as_posix() for path in self.home.rglob("*"))
        self.assertEqual(before, after)
        # An ordinary plan still reports the whole managed command set, not
        # only the release components.
        self.assertIn("pixi", plan["tools"])
        self.assertIn("chezmoi", plan["tools"])
        self.assertIn("rtk", plan["tools"])
        self.assertEqual(plan["managers"]["pixi"], "9.9.8")
        self.assertEqual(plan["managers"]["chezmoi"], "9.9.9")
        releases = plan["releases"]
        self.assertEqual(releases["target"], "windows-x86_64")
        self.assertIsNone(releases["update"])
        components = {entry["component"]: entry for entry in releases["components"]}
        self.assertEqual(components["pixi"]["accepted"], "9.9.8")
        self.assertEqual(components["pixi"]["policy"], "latest")
        self.assertEqual(components["pixi"]["provider"], "github-tag")
        self.assertEqual(components["pixi"]["entry"], ".pixi/bin/pixi.exe")
        self.assertEqual(components["chezmoi"]["accepted"], "9.9.9")
        # PortableGit is a managed component too; without a receipt its
        # accepted identity is unresolved.
        self.assertEqual(components["git-bash"]["accepted"], "latest")
        self.assertEqual(components["git-bash"]["provider"], "gitforwindows-tag")
        self.assertEqual(components["git-bash"]["entry"], ".local/share/dotfiles/git-bash")
        self.assertEqual(plan["managers"]["git-bash"], "latest")

    def test_a_first_run_plan_creates_no_home_and_reports_no_accepted_release(self):
        plan = self.plan()
        self.assertFalse(self.home.exists())
        components = {entry["component"]: entry for entry in plan["releases"]["components"]}
        for component in MANAGED:
            self.assertEqual(components[component]["accepted"], "latest")
        self.assertEqual(plan["managers"]["pixi"], "latest")
        self.assertEqual(plan["managers"]["chezmoi"], "latest")
        self.assertEqual(plan["managers"]["git-bash"], "latest")

    def test_a_malformed_receipt_fails_the_plan_before_it_reports(self):
        self.seed_receipt(["chezmoi|github-tag|windows-x86_64|9.9.9|https://x|sha256:abc|probe|now"])
        before = sorted(path.relative_to(self.home).as_posix() for path in self.home.rglob("*"))
        result = self.deploy("-Plan")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid installation record", result.stderr)
        after = sorted(path.relative_to(self.home).as_posix() for path in self.home.rglob("*"))
        self.assertEqual(before, after)

    def test_a_receipt_alias_outside_the_home_fails_the_plan(self):
        outside = self.root / "outside-receipt.tsv"
        outside.write_text("# component|provider|target|version|artifact|evidence|probe|accepted|leaf\n")
        state = self.home / ".local/state/dotfiles"
        state.mkdir(parents=True)
        try:
            (state / "installations.tsv").symlink_to(outside)
        except OSError:
            self.skipTest("OS policy prohibits creating the test symlink")
        result = self.deploy("-Plan")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlink or reparse", result.stderr)
        self.assertEqual(outside.read_text(), "# component|provider|target|version|artifact|evidence|probe|accepted|leaf\n")

    def receipt_row(self, component="chezmoi", provider="github-tag", version="9.9.9"):
        artifact = asset(component, version)
        digest = sha(chezmoi_bytes(version)) if component == "chezmoi" else sha(pixi_archive(version)[1])
        return (f"{component}|{provider}|windows-x86_64|{version}|{artifact}|"
                f"sha256:{'a' * 64}@{artifact}|{component} version v{version}|"
                f"2026-01-01T00:00:00Z|{digest}")

    def test_a_receipt_with_duplicate_rows_fails_the_plan(self):
        row = self.receipt_row()
        self.seed_receipt([row, row])
        result = self.deploy("-Plan")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("duplicate installation record", result.stderr)

    def test_a_receipt_with_an_unknown_provider_fails_the_plan(self):
        self.seed_receipt([self.receipt_row(provider="GitHub-Tag")])
        result = self.deploy("-Plan")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid installation record provider", result.stderr)

    def test_a_plan_refuses_a_home_behind_an_ancestor_alias(self):
        # The apply preflight refuses an aliased parent; the plan reads the
        # receipt before that preflight, so it must apply the same guard.
        real = self.root / "real device"
        (real / "home").mkdir(parents=True)
        alias = self.root / "device alias"
        try:
            alias.symlink_to(real, target_is_directory=True)
        except OSError:
            self.skipTest("OS policy prohibits creating the test symlink")
        result = self.deploy("-Plan", home=alias / "home")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlink or reparse", result.stderr)

    def test_the_scoped_prepare_uses_the_confined_helper(self):
        text = (SOURCE / "bootstrap.ps1").read_text(encoding="utf-8")
        self.assertRegex(
            text,
            r"Initialize-DeploymentState -ReleaseOnly:\(\[bool\]\$script:ReleaseUpdateScope\)")

    def test_the_public_apply_reads_receipts_under_the_manager_lease(self):
        text = (SOURCE / "bootstrap.ps1").read_text(encoding="utf-8")
        plan = text.index("if ($Plan)")
        lease = text.index("$script:ReleaseLease = Enter-ReleaseLease $TargetHome")
        self.assertRegex(text, r"\$script:ReleaseLease = Enter-ReleaseLease \$TargetHome")
        # The only bootstrap receipt read belongs to the plan and happens
        # before the apply branch; the apply reads under the lease.
        self.assertLess(plan, text.index("Read-ReleaseRecord"))
        self.assertLess(text.index("Read-ReleaseRecord"), lease)
        # The read-only state preflight runs before the lease creates its path.
        self.assertLess(text.index("$script:Step = 'validate-state'"), lease)
        self.assertIn("$script:ReleaseLease.Dispose()", text)

    def test_an_explicit_release_update_plans_only_the_manager_stage(self):
        for scope in ("pixi", "chezmoi", "git-bash", "all"):
            with self.subTest(scope=scope):
                plan = self.plan("-ReleaseUpdate", scope)
                self.assertEqual(plan["steps"], ["install-managers"])
                self.assertEqual(plan["actions"], ["install-managers"])
                self.assertEqual(plan["releases"]["update"], scope)
                self.assertFalse(self.home.exists())
        plan = self.plan("-ReleaseUpdate", "pixi,chezmoi")
        self.assertEqual(plan["steps"], ["install-managers"])
        self.assertEqual(plan["releases"]["update"], "pixi,chezmoi")

    def test_a_release_update_plan_selects_only_its_managers(self):
        plan = self.plan("-ReleaseUpdate", "pixi")
        self.assertEqual(plan["steps"], ["install-managers"])
        self.assertFalse(plan["magpie"]["cli"])
        self.assertIn("release update", plan["magpie"]["reason"])
        self.assertIsNone(plan["magpie"]["version"])
        self.assertEqual(plan["agents"], [])
        self.assertEqual(plan["bundles"], [])
        self.assertEqual(plan["packages"], [])
        self.assertEqual(plan["exceptions"], [])
        self.assertFalse(self.home.exists())
        # The legacy flags keep their existing meaning outside the update.
        full = self.plan()
        self.assertTrue(full["magpie"]["cli"])
        self.assertTrue(full["agents"])
        opt_out = self.plan("-NoMagpie")
        self.assertFalse(opt_out["magpie"]["cli"])

    def test_a_scoped_plan_reports_only_its_selected_manager(self):
        artifact = "https://github.com/twpayne/chezmoi/releases/download/v9.9.9/chezmoi-windows-amd64.exe"
        git_bash = "2.56.1.windows.2"
        self.seed_receipt([
            f"pixi|github-tag|windows-x86_64|9.9.8|{asset('pixi', '9.9.8')}|sha256:{'a' * 64}@{asset('pixi', '9.9.8')}|pixi 9.9.8|2026-01-01T00:00:00Z|{'b' * 64}",
            f"chezmoi|github-tag|windows-x86_64|9.9.9|{artifact}|sha256:{'c' * 64}@{artifact}|chezmoi version v9.9.9|2026-01-01T00:00:00Z|{'d' * 64}",
            f"git-bash|gitforwindows-tag|windows-x86_64|{git_bash}|{asset('git-bash', git_bash)}|"
            f"sha256:{'e' * 64}@{asset('git-bash', git_bash)}|git version {git_bash}|"
            f"2026-01-01T00:00:00Z|{'f' * 64}",
        ])
        before = sorted(path.relative_to(self.home).as_posix() for path in self.home.rglob("*"))
        accepted = {"pixi": "9.9.8", "chezmoi": "9.9.9", "git-bash": git_bash}
        commands = {"pixi": ["pixi"], "chezmoi": ["chezmoi"], "git-bash": ["git", "bash"]}
        cases = {
            "pixi": ["pixi"],
            "chezmoi": ["chezmoi"],
            "git-bash": ["git-bash"],
            "pixi,chezmoi": ["pixi", "chezmoi"],
            "all": ["pixi", "chezmoi", "git-bash"],
        }
        for scope, components in cases.items():
            with self.subTest(scope=scope):
                plan = self.plan("-ReleaseUpdate", scope)
                tools = []
                for component in components:
                    tools += commands[component]
                self.assertEqual(plan["tools"], tools)
                for component in ("pixi", "chezmoi", "git-bash"):
                    expected = accepted[component] if component in components else None
                    self.assertEqual(plan["managers"][component], expected)
                self.assertEqual(plan["releases"]["update"], scope)
                self.assertEqual([entry["component"] for entry in plan["releases"]["components"]],
                                 components)
        after = sorted(path.relative_to(self.home).as_posix() for path in self.home.rglob("*"))
        self.assertEqual(before, after)

    def test_a_scoped_plan_ignores_an_unselected_receipt_field_error(self):
        # The apply that a scoped plan describes reads only its own record, so
        # an unselected record with an unreadable field cannot fail the plan.
        row = "chezmoi|github-tag|windows-x86_64|9.9.9|https://x|sha256:abc|probe|now"
        self.seed_receipt([row])
        plan = self.plan("-ReleaseUpdate", "pixi")
        self.assertEqual(plan["tools"], ["pixi"])
        self.assertEqual(plan["releases"]["update"], "pixi")
        # A plan that does report that record still refuses it, and so does the
        # ordinary plan that reads every managed component.
        for arguments in (("-ReleaseUpdate", "chezmoi"), ()):
            with self.subTest(arguments=arguments):
                result = self.deploy("-Plan", *arguments)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("invalid installation record", result.stderr)

    def test_a_scoped_plan_keeps_structural_receipt_safety(self):
        # Scope narrows the identity this plan reports, never the record's
        # structure: a row no component can read still stops the plan.
        cases = {
            "unknown provider": "chezmoi|GitHub-Tag|windows-x86_64|9.9.9|https://x|sha256:abc|probe|now",
            "unknown target": "chezmoi|github-tag|beos-x86_64|9.9.9|https://x|sha256:abc|probe|now",
            "short row": "chezmoi|github-tag|windows-x86_64",
        }
        for name, row in cases.items():
            with self.subTest(case=name):
                self.seed_receipt([row])
                result = self.deploy("-Plan", "-ReleaseUpdate", "pixi")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("installation record", result.stderr)
        self.seed_receipt([self.receipt_row(), self.receipt_row()])
        result = self.deploy("-Plan", "-ReleaseUpdate", "pixi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("duplicate installation record", result.stderr)

    def manager_only_source(self):
        """A source tree with the manager catalogs and nothing optional."""
        source = self.root / "manager-only source"
        (source / "deployment").mkdir(parents=True)
        for name in (".chezmoi.toml.tmpl", ".chezmoidata.toml"):
            shutil.copy2(SOURCE / name, source / name)
        for name in ("windows.ps1", "windows-releases.ps1", "releases.tsv",
                     "stages.tsv", "windows-adoption.tsv"):
            shutil.copy2(SOURCE / "deployment" / name, source / "deployment" / name)
        return source

    def test_a_release_update_plan_needs_no_optional_catalog(self):
        source = self.manager_only_source()
        result = self.deploy("-Plan", "-ReleaseUpdate", "pixi", "-Source", str(source))
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual(plan["steps"], ["install-managers"])
        self.assertFalse(plan["magpie"]["cli"])
        self.assertEqual(plan["agents"], [])
        # The same source cannot satisfy an ordinary full plan: those stages
        # still need their own catalogs.
        result = self.deploy("-Plan", "-Source", str(source))
        self.assertNotEqual(result.returncode, 0)

    def test_invalid_release_update_scopes_are_rejected_before_any_write(self):
        cases = (
            ("-ReleaseUpdate", ""),
            ("-ReleaseUpdate", "unknown"),
            ("-ReleaseUpdate", "bun"),
            ("-ReleaseUpdate", "pixi,,chezmoi"),
            ("-ReleaseUpdate", "pixi,"),
            ("-ReleaseUpdate", " pixi"),
            ("-ApplyOnly", "-ReleaseUpdate", "pixi"),
            ("-AgentsOnly", "-ReleaseUpdate", "pixi"),
            ("-AgentUpdate", "-ReleaseUpdate", "pixi"),
        )
        for arguments in cases:
            with self.subTest(arguments=arguments):
                result = self.deploy("-Plan", *arguments)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ReleaseUpdate", result.stderr)
                self.assertFalse(self.home.exists())

    def test_apply_only_keeps_the_manager_stage_and_never_installs_pixi(self):
        plan = self.plan("-ApplyOnly")
        self.assertEqual(plan["steps"], ["install-managers", "apply-source"])
        self.assertEqual(plan["actions"], ["apply-source"])
        self.assertIsNone(plan["releases"]["update"])
        self.assertFalse(self.home.exists())
        chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        if not chezmoi:
            return
        result = self.deploy("-ApplyOnly", env=dict(self.env, DOTFILES_CHEZMOI_BIN=chezmoi))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.home / ".config/chezmoi").exists())
        # The source renders the device Pixi configuration; the manager stage
        # in apply-only mode never installs the Pixi executable or receipt.
        self.assertTrue((self.home / ".pixi/config.toml").exists())
        self.assertFalse((self.home / ".pixi/bin/pixi.exe").exists())
        self.assertIsNone(self.record_for_home())


if __name__ == "__main__":
    unittest.main()

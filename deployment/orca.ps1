# Windows PowerShell 5.1. Silent setup into a verified user directory and probe
# the bundled CLI.
[CmdletBinding()]
param(
    [ValidateSet('install', 'update', 'status', 'hosts')]
    [string]$Action = 'install',
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs/Orca'),
    [string]$HostsFile,
    [switch]$Configure,
    [switch]$RequireRegistered
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

function Stop-Deployment([string]$Message) { throw ('dotfiles: orca: ' + $Message) }
if ($Action -ne 'hosts' -and ($HostsFile -or $Configure -or $RequireRegistered)) {
    Stop-Deployment 'host options require -Action hosts'
}
if (($Configure -or $RequireRegistered) -and -not $HostsFile) {
    Stop-Deployment '-Configure and -RequireRegistered need an explicit -HostsFile'
}
function Test-ReparsePath([string]$Path) {
    return (([IO.File]::GetAttributes($Path) -band [IO.FileAttributes]::ReparsePoint) -ne 0)
}
. (Join-Path $PSScriptRoot 'windows-releases.ps1')
$machine = $env:PROCESSOR_ARCHITEW6432
if (-not $machine) { $machine = $env:PROCESSOR_ARCHITECTURE }
if ($machine -ne 'AMD64') { Stop-Deployment 'Orca requires x64 Windows' }
if (-not $InstallDir -or -not [IO.Path]::IsPathRooted($InstallDir)) {
    Stop-Deployment 'InstallDir must be an absolute Windows path'
}
if ($InstallDir -match '["\r\n]') { Stop-Deployment 'InstallDir contains unsupported characters' }
$InstallDir = [IO.Path]::GetFullPath($InstallDir)
if ($InstallDir -match '^[A-Za-z]:\\$' -or $InstallDir -eq '\') {
    Stop-Deployment 'InstallDir must be below a drive or share root'
}
$InstallDir = $InstallDir.TrimEnd('\')
if ($InstallDir.Length -gt 79 -or $InstallDir.Contains(';')) {
    Stop-Deployment 'InstallDir must be at most 79 characters and contain no semicolon'
}
if ([IO.Directory]::Exists($InstallDir) -and (Test-ReparsePath $InstallDir)) {
    Stop-Deployment 'the installation directory is a reparse point'
}
$target = 'windows-x86_64'
$rows = Read-ReleasePolicy (Join-Path $PSScriptRoot 'orca/releases.tsv')
$row = Get-ReleaseRow $rows 'orca' $target
if (-not $row) { Stop-Deployment "missing release policy for $target" }
$cli = Join-Path $InstallDir 'resources/bin/orca.exe'
$state = Join-Path $env:USERPROFILE '.local/state/dotfiles/orca-installation.json'
function Get-OrcaDesktopVersion {
    $desktop = Join-Path $InstallDir 'Orca.exe'
    if (-not [IO.File]::Exists($desktop)) { Stop-Deployment "missing desktop at $desktop" }
    if (Test-ReparsePath $desktop) { Stop-Deployment 'the desktop executable is a reparse point' }
    # Orca.exe can carry a generic product version. The app registration
    # reports the release and identifies this installation by its icon path.
    $apps = Get-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*' -Name DisplayName,DisplayIcon,DisplayVersion -ErrorAction SilentlyContinue
    foreach ($app in $apps) {
        if (-not $app.PSObject.Properties['DisplayName'] -or $app.DisplayName -ne 'Orca' -or
            -not $app.PSObject.Properties['DisplayIcon']) { continue }
        $icon = ([string]$app.DisplayIcon -replace ',\s*-?\d+$', '').Trim('"')
        if ($icon -ne $desktop) { continue }
        if (-not $app.PSObject.Properties['DisplayVersion'] -or $app.DisplayVersion -notmatch '^\d+\.\d+\.\d+$') {
            Stop-Deployment 'invalid desktop release in the Orca registration'
        }
        return $app.DisplayVersion
    }
}
function Confirm-Orca([string]$Version, [switch]$Existing) {
    $desktopVersion = Get-OrcaDesktopVersion
    if (-not [IO.File]::Exists($cli)) { Stop-Deployment "missing bundled CLI at $cli" }
    if (Test-ReparsePath $cli) { Stop-Deployment "the bundled CLI is a reparse point at $cli" }
    $observed = & $cli --version
    if ($LASTEXITCODE -or "$observed" -notmatch '^(?:orca\s+)?v?(\d+\.\d+\.\d+)$') {
        Stop-Deployment 'cannot determine bundled CLI version'
    }
    $cliVersion = $Matches[1]
    if ($desktopVersion -and $desktopVersion -ne $cliVersion) {
        Stop-Deployment "version mismatch: desktop $desktopVersion, bundled CLI $cliVersion"
    }
    if ($cliVersion -ne $Version -and
        (-not $Existing -or -not $desktopVersion -or -not (Test-ReleaseVersionAdvances $cliVersion $Version))) {
        Stop-Deployment "bundled CLI $cliVersion does not match expected release $Version"
    }
    & $cli serve --help *> $null
    if ($LASTEXITCODE) { Stop-Deployment 'bundled CLI failed its serve probe' }
    if (-not $desktopVersion) { $desktopVersion = 'unverified (no matching registration)' }
    $drift = if ($cliVersion -ne $Version) { ", recorded $Version" } else { '' }
    return [pscustomobject]@{
        Version = $cliVersion
        Summary = "Orca $cliVersion (desktop $desktopVersion, bundled CLI $cliVersion$drift)"
    }
}
function Save-OrcaDownload([string]$Url, [string]$Destination) {
    $attempt = 1
    while ($true) {
        try {
            if ([IO.File]::Exists($Destination)) { Remove-Item -LiteralPath $Destination -Force }
            Save-ReleaseDownload $Url $Destination
            return
        } catch {
            if ([IO.File]::Exists($Destination)) { Remove-Item -LiteralPath $Destination -Force }
            if ($attempt -ge 3) { throw }
            $attempt += 1
            Start-Sleep -Seconds 2
        }
    }
}

$accepted = $null
if (Test-Path -LiteralPath $state) {
    if (Test-ReparsePath $state) { Stop-Deployment 'the installation record is a reparse point' }
    $accepted = Get-Content -LiteralPath $state -Raw | ConvertFrom-Json
    if ($accepted.component -cne 'orca' -or $accepted.cli -ne $cli) { Stop-Deployment 'invalid installation record' }
    $installed = Confirm-Orca $accepted.version -Existing
    Write-Output $installed.Summary
    if ($Action -eq 'hosts') {
        . (Join-Path $PSScriptRoot 'orca/hosts.ps1')
        Invoke-OrcaHosts -Cli $cli -HostsFile $HostsFile `
            -Configure:$Configure -RequireRegistered:$RequireRegistered
        return
    }
    if ($Action -ne 'update') {
        Write-Output 'Check SSH and WSL support with deployment/orca.ps1 -Action hosts'
        return
    }
} elseif ($Action -in @('status', 'hosts') -or (Test-Path -LiteralPath $cli) -or (Test-Path -LiteralPath $InstallDir)) {
    Stop-Deployment 'no managed installation found, preserving existing files'
}

$version = Get-ReleasePolicyVersion $row
if (-not $version) { Stop-Deployment 'cannot resolve latest stable release' }
if ($accepted -and -not (Test-ReleaseVersionAdvances $version $installed.Version)) { return }
$asset = Get-ReleaseCandidate $row $version
if ($asset.status -ne 'cold') { Stop-Deployment $asset.reason }
$installer = Join-Path ([IO.Path]::GetTempPath()) ("orca-" + [guid]::NewGuid() + ".exe")
try {
    Save-OrcaDownload $asset.artifact $installer
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $installer).Hash.ToLowerInvariant()
    if ($actual -cne $asset.digest) { Stop-Deployment 'installer SHA-256 mismatch' }
    if ((Get-AuthenticodeSignature -FilePath $installer).Status -ne 'Valid') {
        Stop-Deployment 'invalid installer signature'
    }
    # NSIS requires /D= last and unquoted so paths with spaces stay one switch.
    $process = Start-Process -FilePath $installer -ArgumentList ('/S /D=' + $InstallDir) -Wait -PassThru
    if ($process.ExitCode) { Stop-Deployment "setup exited with $($process.ExitCode)" }
    Write-Output (Confirm-Orca $version).Summary
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($state)) | Out-Null
    @{
        component = 'orca'
        version = $version
        artifact = $asset.artifact
        sha256 = $actual
        cli = $cli
        accepted = (Get-Date).ToUniversalTime().ToString('o')
    } | ConvertTo-Json -Compress | Set-Content -LiteralPath $state -Encoding UTF8
} finally {
    if ([IO.File]::Exists($installer)) { Remove-Item -LiteralPath $installer }
}

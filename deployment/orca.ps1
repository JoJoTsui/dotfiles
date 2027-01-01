# Windows PowerShell 5.1. Silent setup into a verified user directory and probe
# the bundled CLI.
[CmdletBinding()]
param(
    [ValidateSet('install', 'update', 'status', 'hosts', 'dispatch-check', 'dispatch-test')]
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
function Read-OrcaLocalResult([string[]]$Command) {
    $output = & $cli @Command --environment local --json 2>$null
    $json = $output -join "`n"
    if ($LASTEXITCODE -or $json -notmatch '^\s*\{') { throw 'local probe failed' }
    $reply = $json | ConvertFrom-Json
    if (-not [object]::Equals($reply.ok, $true) -or $reply.result -isnot [pscustomobject]) {
        throw 'invalid local reply'
    }
    return $reply.result
}
function Test-OrcaGuid($Value) {
    return ($Value -is [string] -and $Value -match '\A[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\z')
}
function Get-OrcaDispatchChat($Agents, $Session) {
    if ($Agents -isnot [array]) { throw 'invalid chat list' }
    $selected = @($Agents | Where-Object { [object]::Equals($_.orcaSessionId, $Session) })
    if ($selected.Count -ne 1) { throw 'expected a single dispatch chat' }
    $chat = $selected[0]
    if (-not [object]::Equals($chat.kind, 'chat') -or
        -not [object]::Equals($chat.hostId, 'local') -or
        -not [object]::Equals($chat.workspace, 'Feishu Dispatch') -or
        -not [object]::Equals($chat.state, 'done') -or
        -not [object]::Equals($chat.mainAgentState, 'done')) {
        throw 'invalid dispatch chat'
    }
    return $chat
}
function Invoke-OrcaDispatchTest($Workhorse) {
    try {
        $bots = Read-OrcaLocalResult 'bot', 'list'
        if ($bots.bots -isnot [array]) { throw 'invalid bot list' }
        $named = @($bots.bots | Where-Object { [object]::Equals($_.name, 'Feishu Dispatch') })
        if ($named.Count -ne 1 -or -not [object]::Equals($named[0].agent, $Workhorse.Agent) -or
            -not [object]::Equals($named[0].paused, $false)) {
            throw 'invalid dispatch bot'
        }
        $threads = Read-OrcaLocalResult 'bot', 'chats', '--bot', 'Feishu Dispatch', '--all'
        if ($threads.chats -isnot [array]) { throw 'invalid bot chat list' }
        $openHome = @($threads.chats | Where-Object {
            [object]::Equals($_.home, $true) -and [object]::Equals($_.closed, $false)
        })
        if ($openHome.Count -ne 1 -or -not (Test-OrcaGuid $openHome[0].id)) { throw 'invalid Home chat' }
        $list = Read-OrcaLocalResult 'agent', 'list'
        if (-not [object]::Equals($list.truncated, $false)) { throw 'incomplete chat list' }
        $chat = Get-OrcaDispatchChat $list.agents $openHome[0].id
        $folder = $chat.worktreeId
        if ($folder -isnot [string] -or $folder -cnotlike 'folder:*' -or
            -not (Test-OrcaGuid $folder.Substring('folder:'.Length))) { throw 'invalid bot folder' }
    } catch {
        Stop-Deployment 'expected an active OpenCode bot named Feishu Dispatch with one idle local Home chat'
    }
    try {
        $launch = Read-OrcaLocalResult 'agent', 'launch', '--worktree', $folder, '--surface', 'chat', `
            '--agent', $Workhorse.Agent, '--model', $Workhorse.Model, '--effort', $Workhorse.Effort, '--focus'
        $session = $launch.outcome.sessionId
        if (-not [object]::Equals($launch.worktreeId, $folder) -or
            -not [object]::Equals($launch.outcome.kind, 'structured') -or
            -not (Test-OrcaGuid $session) -or $threads.chats.id -contains $session -or
            $list.agents.orcaSessionId -contains $session) {
            throw 'invalid launch receipt'
        }
    } catch {
        Stop-Deployment 'could not verify a new local OpenCode chat in the Feishu Dispatch workspace'
    }
    Write-Host "Confirm the new blank Feishu Dispatch side chat shows $($Workhorse.Label) Max."
    Write-Host 'In that chat, set Permissions to Ask for approval.'
    try {
        $answer = Read-Host "Type 'send' to send one local test prompt"
    } catch {
        $answer = $null
    }
    if (-not [object]::Equals($answer, 'send')) {
        Stop-Deployment 'Interactive confirmation required. No prompt sent.'
    }
    $nonce = 'ORCA-' + [guid]::NewGuid().ToString()
    $prompt = "Do not use tools or send external messages. Reply with exactly $nonce"
    try {
        $sent = Read-OrcaLocalResult 'agent', 'send', $session, $prompt
        $receipt = $sent.receipt
        $request = $receipt.requestId
        if (-not [object]::Equals($sent.status, 'accepted') -or
            -not [object]::Equals($receipt.kind, 'chat') -or
            -not [object]::Equals($receipt.orcaSessionId, $session) -or
            -not [object]::Equals($receipt.delivery, 'admitted_submitted') -or
            -not (Test-OrcaGuid $request) -or
            -not [object]::Equals($sent.mutation.requestId, $request) -or
            -not [object]::Equals($sent.mutation.replayed, $false)) {
            throw 'invalid send receipt'
        }
        $result = Read-OrcaLocalResult 'agent', 'wait', $request, '--timeout', '60'
        if (-not [object]::Equals($result.status, 'done') -or
            -not [object]::Equals($result.outcome, 'success') -or
            -not [object]::Equals($result.requestId, $request) -or
            -not [object]::Equals($result.orcaSessionId, $session)) {
            throw 'unconfirmed completion'
        }
        $shown = Read-OrcaLocalResult 'agent', 'show', $session
        $reply = Get-OrcaDispatchChat $shown.places $session
        if (-not [object]::Equals($reply.worktreeId, $folder) -or
            -not [object]::Equals($reply.agent, $Workhorse.Agent) -or
            $reply.lastAssistantMessage -isnot [string] -or
            -not [object]::Equals($reply.lastAssistantMessage.Trim(), $nonce)) {
            throw 'unexpected reply'
        }
    } catch {
        Stop-Deployment 'could not verify the local OpenCode prompt. Check the Orca chat before sending another prompt.'
    }
    Write-Output "Local $($Workhorse.Label) prompt verified."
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
$dispatch = $Action -in @('dispatch-check', 'dispatch-test')
if (Test-Path -LiteralPath $state) {
    if (Test-ReparsePath $state) { Stop-Deployment 'the installation record is a reparse point' }
    $accepted = Get-Content -LiteralPath $state -Raw | ConvertFrom-Json
    if ($accepted.component -cne 'orca' -or $accepted.cli -ne $cli) { Stop-Deployment 'invalid installation record' }
    if ($dispatch) {
        $workhorse = @{
            Agent = 'opencode'
            Model = 'orca-minimax/minimax-cn/DeepSeek-Flash'
            Label = 'MiniMax via Magpie / DeepSeek V4.1 Flash 1214'
            Effort = 'max'
        }
        try {
            $installed = Confirm-Orca $accepted.version -Existing 2>$null
            $status = Read-OrcaLocalResult 'status'
            $runtime = $status.runtime
            if ($status.app -isnot [pscustomobject] -or $runtime -isnot [pscustomobject] -or
                -not [object]::Equals($status.app.running, $true) -or
                -not [object]::Equals($runtime.reachable, $true) -or
                -not [object]::Equals($runtime.state, 'ready') -or
                -not [object]::Equals($runtime.appVersion, $installed.Version)) {
                throw 'runtime unavailable'
            }
        } catch {
            Stop-Deployment 'cannot verify a ready local Orca runtime matching the installed version. Open the Windows app and retry.'
        }
        try {
            $inventory = Read-OrcaLocalResult 'agent', 'installed'
            if ($inventory.agents -isnot [array]) { throw 'invalid agent list' }
            $found = $false
            foreach ($agent in $inventory.agents) {
                if ($agent -isnot [pscustomobject] -or $agent.id -isnot [string]) { throw 'invalid agent' }
                if ([object]::Equals($agent.id, $workhorse.Agent)) { $found = $true }
            }
        } catch {
            Stop-Deployment 'cannot read the local Orca agent list'
        }
        if (-not $found) { Stop-Deployment 'OpenCode is not installed in local Orca' }
        try {
            $gateway = Invoke-RestMethod -Method Get -Uri 'http://127.0.0.1:3425/v1/models' -TimeoutSec 5 -MaximumRedirection 0
            if ($gateway.data -isnot [array]) { throw 'invalid gateway catalog' }
            $models = @($gateway.data | Where-Object { [object]::Equals($_.id, 'minimax-cn/DeepSeek-Flash') })
            if ($models.Count -ne 1 -or -not [object]::Equals($models[0].display_name, 'DeepSeek V4.1 Flash 1214') -or
                -not [object]::Equals($models[0].tool_call, $true) -or $models[0].reasoning_levels -isnot [array] -or
                $models[0].reasoning_levels -cnotcontains $workhorse.Effort) { throw 'incompatible gateway model' }
        } catch {
            Stop-Deployment 'check the local Magpie gateway on 127.0.0.1:3425 and MiniMax DeepSeek 1214 Max with tools'
        }
        try {
            $catalog = Read-OrcaLocalResult 'agent', 'models', '--agent', $workhorse.Agent, '--worktree', 'name:Feishu Dispatch'
            if (-not [object]::Equals($catalog.agent, $workhorse.Agent) -or $catalog.models -isnot [array]) {
                throw 'invalid model list'
            }
            $models = @($catalog.models | Where-Object { [object]::Equals($_.id, $workhorse.Model) })
            if ($models.Count -ne 1 -or -not [object]::Equals($models[0].label, $workhorse.Label) -or
                $models[0].efforts -isnot [array] -or
                -not ($models[0].efforts | Where-Object { [object]::Equals($_.value, $workhorse.Effort) })) {
                throw 'missing workhorse'
            }
        } catch {
            Stop-Deployment "cannot verify $($workhorse.Label) ($($workhorse.Effort)) in local Orca"
        }
        Write-Output $installed.Summary
        Write-Output "Local Orca runtime ready. $($workhorse.Label) ($($workhorse.Effort)) available."
        if ($Action -eq 'dispatch-test') { Invoke-OrcaDispatchTest $workhorse }
        Write-Output 'This local check does not test Feishu sign-in, owner-only DM delivery or ChatGPT Dot handoff.'
        return
    }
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
} elseif ($dispatch -or $Action -in @('status', 'hosts') -or (Test-Path -LiteralPath $cli) -or (Test-Path -LiteralPath $InstallDir)) {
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

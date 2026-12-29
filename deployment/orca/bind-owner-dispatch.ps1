[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^ses_[A-Za-z0-9_-]+\z')][string]$OwnerSessionId,
    [Parameter(Mandatory)][ValidatePattern('^[a-zA-Z0-9_][a-zA-Z0-9_.-]*@127\.0\.0\.1\z')][string]$SshTarget,
    [Parameter(Mandatory)][ValidateRange(1, 65535)][int]$SshPort
)

$ErrorActionPreference = 'Stop'
$orca = Join-Path $env:USERPROFILE '.orca'
$bots = Join-Path $orca 'bots'
$bot = Join-Path $bots 'feishu-dispatch'
$config = Join-Path $bot '.opencode'
$plugins = Join-Path $config 'plugins'
if (-not (Test-Path -LiteralPath (Join-Path $bot 'SOUL.md') -PathType Leaf)) {
    throw 'Create Feishu Dispatch on this account first.'
}
foreach ($dir in $orca, $bots, $bot, $config, $plugins) {
    if ([IO.Directory]::CreateDirectory($dir).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Refusing a linked bot or plugin directory.'
    }
}

$binding = Join-Path $config 'owner-dispatch.json'
$scriptPath = Join-Path $config 'herdr-prompt.sh'
$report = Join-Path $config 'herdr-sessions.py'
$plugin = Join-Path $plugins 'owner-dispatch.js'
$sha = [Security.Cryptography.SHA256]::Create()
try { $digest = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($OwnerSessionId)) }
finally { $sha.Dispose() }
$settings = [ordered]@{
    ownerSessionSha256 = [BitConverter]::ToString($digest).Replace('-', '').ToLowerInvariant()
    sshTarget = $SshTarget
    sshPort = $SshPort
    herdrPromptSha256 = (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot 'herdr-prompt.sh')).Hash.ToLowerInvariant()
    herdrSessionsSha256 = (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot 'herdr-sessions.py')).Hash.ToLowerInvariant()
} | ConvertTo-Json -Compress

foreach ($path in $binding, $scriptPath, $report, $plugin) {
    if (Test-Path -LiteralPath $path) {
        $item = Get-Item -Force -LiteralPath $path
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Refusing a linked or invalid dispatch file.'
        }
        if ($path -eq $binding) {
            if ([IO.File]::ReadAllText($path) -cne $settings) {
                throw 'The session, route or script changed. Review the existing binding before replacing it.'
            }
        } elseif ((Get-FileHash -LiteralPath $path).Hash -ne
                  (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot $item.Name)).Hash) {
            throw "Review the existing $($item.Name) before replacing it."
        }
    }
}

if (-not (Test-Path -LiteralPath $binding)) {
    $pending = Join-Path $config ([IO.Path]::GetRandomFileName())
    [IO.File]::WriteAllText($pending, $settings, [Text.UTF8Encoding]::new($false))
    [IO.File]::Move($pending, $binding)
}
foreach ($path in $scriptPath, $report, $plugin) {
    if (-not (Test-Path -LiteralPath $path)) {
        [IO.File]::Copy((Join-Path $PSScriptRoot ([IO.Path]::GetFileName($path))), $path, $false)
    }
}
Write-Output 'Feishu Dispatch tools installed. Existing approvals and instructions preserved.'

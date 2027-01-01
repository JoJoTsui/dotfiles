[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$DotAddress,
    [Parameter(Mandatory)][string]$ComputerName,
    [string]$MacComputerName
)

$ErrorActionPreference = 'Stop'

function Publish-File([string]$Path, [byte[]]$Bytes, [switch]$Replace) {
    $pending = Join-Path ([IO.Path]::GetDirectoryName($Path)) ([IO.Path]::GetRandomFileName())
    try {
        [IO.File]::WriteAllBytes($pending, $Bytes)
        if ($Replace) {
            [IO.File]::Replace($pending, $Path, [NullString]::Value)
        } else {
            [IO.File]::Move($pending, $Path)
        }
    } finally {
        [IO.File]::Delete($pending)
    }
}

function Assert-ComputerName([string]$Name, [string]$Other) {
    if ($Name.Length -gt 128 -or $Name.EndsWith(' ') -or
        $Name -cnotmatch '^[\p{L}\p{N}][\p{L}\p{N} ._-]*\z') {
        throw 'Specify a computer name using letters, numbers, spaces, dots, underscores and hyphens.'
    }
    if ($Name.Equals($Other, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Specify different Windows and Mac computer names.'
    }
}

$recipient = $DotAddress.ToLowerInvariant()
if ($DotAddress -cmatch '[^\x00-\x7f]' -or $recipient.Length -gt 254 -or $recipient.IndexOf('@') -gt 64 -or
    $recipient -cnotmatch '^[a-z0-9_+-]+(?:\.[a-z0-9_+-]+)*@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)?dotmail\.com\z') {
    throw 'Specify one Dot mailbox on dotmail.com or a workspace subdomain.'
}
Assert-ComputerName $ComputerName
$hasMac = $PSBoundParameters.ContainsKey('MacComputerName')
if ($hasMac) { Assert-ComputerName $MacComputerName $ComputerName }

$orca = Join-Path $env:USERPROFILE '.orca'
$bots = Join-Path $orca 'bots'
$bot = Join-Path $bots 'feishu-dispatch'
$config = Join-Path $bot '.opencode'
$plugins = Join-Path $config 'plugins'
foreach ($path in $orca, $bots, $bot, $config, $plugins) {
    $dir = Get-Item -Force -LiteralPath $path
    if (-not $dir.PSIsContainer -or ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Refusing a linked or invalid bot directory.'
    }
}

$ownerPath = Join-Path $config 'owner-dispatch.json'
$plugin = Join-Path $plugins 'owner-dispatch.js'
$pluginSource = Join-Path $PSScriptRoot 'owner-dispatch.js'
$source = Join-Path $PSScriptRoot 'dot-mail.mjs'
$helper = Join-Path $config 'dot-mail.mjs'
$binding = Join-Path $config 'dot-mail.json'
$files = (Join-Path $bot 'SOUL.md'), $ownerPath, $plugin, $pluginSource, $source
$hasHelper = Test-Path -LiteralPath $helper
$hasBinding = Test-Path -LiteralPath $binding
if ($hasHelper) { $files += $helper }
if ($hasBinding) { $files += $binding }
foreach ($path in $files) {
    $file = Get-Item -Force -LiteralPath $path
    if ($file.PSIsContainer -or $file.LinkType -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Refusing a linked or invalid dispatch file.'
    }
}

try { $owner = [IO.File]::ReadAllText($ownerPath) | ConvertFrom-Json }
catch { throw 'Cannot read the Feishu Dispatch owner binding.' }
if ($owner.PSObject.Properties.Name -cnotcontains 'ownerSessionSha256' -or
    $owner.ownerSessionSha256 -isnot [string] -or $owner.ownerSessionSha256 -cnotmatch '^[0-9a-f]{64}\z') {
    throw 'Bind the Feishu Dispatch owner first.'
}
$pluginHash = (Get-FileHash -LiteralPath $plugin).Hash
$upgradePlugin = $pluginHash -ne (Get-FileHash -LiteralPath $pluginSource).Hash
if ($upgradePlugin -and $pluginHash -notin @(
    '04f070e445625ad1c951c5ed037fb6a688d290af1990c11ee4ed12178fd5086e'
    '793e7ce52139a75f54033e9b2d8790f8df78a360c76a187732a71c53e317b2c7'
    'c5bb68bbf90789d69ca646795632a91747fffcea0dc74c6df1021551b0514822'
    'a5fbdb4c09e4507ca04cfd1323b2ad1b9e2a3b9faf89f98bc55ecb62d0ecab22'
)) {
    throw 'Review the existing owner-dispatch.js before upgrading it.'
}
$helperHash = (Get-FileHash -LiteralPath $source).Hash.ToLowerInvariant()
$previousHelperHash = '11315f79c6c8941ddbf04dd5f6db5aa9a0a176e485f2b2d7d58262fe175dd097'
if ($hasHelper) { $installedHash = (Get-FileHash -LiteralPath $helper).Hash }
$upgradeHelper = $hasHelper -and $installedHash -ne $helperHash
if ($upgradeHelper -and $installedHash -ne $previousHelperHash) {
    throw 'Review the existing dot-mail.mjs before replacing it.'
}

$node = & "$PSScriptRoot\dot-node.ps1"
if (!$node) { throw 'Dot mail requires a working managed Node runtime. Run collaboration.ps1 -Action install.' }
try { $profileJson = (& $node $source --profile 2>$null) -join [Environment]::NewLine }
catch { throw 'Cannot verify the Gmail profile for Dot mail.' }
if ($LASTEXITCODE -ne 0 -or $profileJson -cnotmatch '^\s*\{\s*"gmailSha256"\s*:\s*"([0-9a-f]{64})"\s*\}\s*\z') {
    throw 'The Dot helper did not return a Gmail account fingerprint.'
}
$settings = [ordered]@{
    recipient = $recipient
    computer = $ComputerName
    gmailSha256 = $Matches[1]
    ownerSessionSha256 = $owner.ownerSessionSha256
    helperSha256 = $previousHelperHash
}

$previousJson = $settings | ConvertTo-Json -Compress
$settings.helperSha256 = $helperHash
if ($hasBinding) {
    $original = [Text.Encoding]::UTF8.GetString([IO.File]::ReadAllBytes($binding))
    try { $existing = $original | ConvertFrom-Json }
    catch { throw 'Cannot read the existing Dot mail binding.' }
    # Old receipts hash the exact Windows-only binding, even if the helper was already updated.
    $migrate = $helperHash -ne $previousHelperHash -and $original.Equals($previousJson)
    if ($migrate -or $existing.legacyWindowsSha256 -is [string]) {
        $stream = [IO.MemoryStream]::new([Text.Encoding]::UTF8.GetBytes($previousJson))
        try { $settings.legacyWindowsSha256 = (Get-FileHash -InputStream $stream).Hash.ToLowerInvariant() }
        finally { $stream.Dispose() }
    }
    if ($existing.macComputer -is [string]) {
        Assert-ComputerName $existing.macComputer $ComputerName
        $settings.macComputer = $existing.macComputer
    }
    if (-not $migrate -and -not $original.Equals(($settings | ConvertTo-Json -Compress))) {
        throw 'Review the existing Dot mail binding before changing it.'
    }
}
if ($hasMac) {
    if ($settings.Contains('macComputer') -and -not $settings.macComputer.Equals($MacComputerName)) {
        throw 'Review the existing Mac computer before changing it.'
    }
    $settings.macComputer = $MacComputerName
}
$json = $settings | ConvertTo-Json -Compress
if (-not $hasHelper -or $upgradeHelper) {
    Publish-File $helper ([IO.File]::ReadAllBytes($source)) -Replace:$hasHelper
}
if ($upgradePlugin) {
    Publish-File $plugin ([IO.File]::ReadAllBytes($pluginSource)) -Replace
}
if (-not $hasBinding -or -not $json.Equals($original)) {
    Publish-File $binding ([Text.Encoding]::UTF8.GetBytes($json)) -Replace:$hasBinding
}
Write-Output 'Dot mail is bound to the existing Feishu Dispatch owner.'

[CmdletBinding()]
param([Parameter(Mandatory)][string]$MonitorDirectory)

$ErrorActionPreference = 'Stop'
$orca = Join-Path $env:USERPROFILE '.orca'
$bots = Join-Path $orca 'bots'
$bot = Join-Path $bots 'feishu-dispatch'
if (-not (Test-Path -LiteralPath (Join-Path $bot 'SOUL.md') -PathType Leaf)) {
    throw 'Create Feishu Dispatch on this Windows account first.'
}
$monitor = (Get-Item -LiteralPath $MonitorDirectory).FullName
if ($monitor -notmatch '^[A-Za-z]:\\') {
    throw 'Use a local drive path for the Windows monitor.'
}
$hashes = [ordered]@{}
foreach ($name in 'status.cmd', 'snapshot.sh') {
    $file = Get-Item -LiteralPath (Join-Path $monitor $name)
    if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Review a regular local file for $name."
    }
    $hashes[$name] = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
}

$config = Join-Path $bot '.opencode'
$plugins = Join-Path $config 'plugins'
foreach ($folder in $orca, $bots, $bot, $monitor, $config, $plugins) {
    $dir = [IO.Directory]::CreateDirectory($folder)
    if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Refusing a linked monitor or OpenCode directory.'
    }
}
$binding = Join-Path $config 'herdr-status.json'
$plugin = Join-Path $plugins 'herdr-status.js'
$source = Join-Path $PSScriptRoot 'herdr-status.js'
$expected = [ordered]@{ directory = $monitor; hashes = $hashes } | ConvertTo-Json -Compress
foreach ($path in $binding, $plugin) {
    if ((Test-Path -LiteralPath $path) -and
        ((Get-Item -Force -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Refusing a linked tool or binding.'
    }
}
if ((Test-Path -LiteralPath $plugin) -and
    (Get-FileHash -LiteralPath $plugin).Hash -ne (Get-FileHash -LiteralPath $source).Hash) {
    throw 'An existing herdr-status.js differs. Review it before replacing it.'
}
if (Test-Path -LiteralPath $binding) {
    if ([IO.File]::ReadAllText($binding) -cne $expected) {
        throw 'The monitor or its binding changed. Review both files before replacing herdr-status.json.'
    }
} else {
    $out = [IO.File]::Open($binding, [IO.FileMode]::CreateNew)
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes($expected)
        $out.Write($bytes, 0, $bytes.Length)
    } finally { $out.Dispose() }
}
if (-not (Test-Path -LiteralPath $plugin)) {
    [IO.File]::Copy($source, $plugin, $false)
}
Write-Output 'Feishu Dispatch herdr_status installed. Shell and edit rules unchanged.'

param([string]$Clink)

. (Join-Path $PSScriptRoot '../windows-env.ps1')
if (-not $env:STARSHIP_CONFIG) { $env:STARSHIP_CONFIG = Join-Path $env:XDG_CONFIG_HOME 'starship.toml' }
if (-not $env:STARSHIP_CACHE) { $env:STARSHIP_CACHE = Join-Path $env:XDG_CACHE_HOME 'starship' }
$starship = Join-Path $env:PIXI_HOME 'bin/starship.exe'
if (-not [IO.File]::Exists($starship)) { throw 'Starship is missing. Run a full Windows deployment first.' }

if ($Clink) {
    $env:DOTFILES_CLINK = Join-Path $env:HOME $Clink
    if (-not [IO.File]::Exists($env:DOTFILES_CLINK)) {
        $installed = Get-Command clink_x64.exe -CommandType Application -ErrorAction SilentlyContinue
        if (-not $installed) { throw 'Clink is missing. Run a full Windows deployment first.' }
        $env:DOTFILES_CLINK = $installed.Source
    }
    $env:CLINK_PROFILE = Join-Path $env:XDG_STATE_HOME 'dotfiles/clink'
    $env:CLINK_SETTINGS = $null
    # Expand the quoted command inside CMD so /k cannot strip its quotes and
    # interpret a path such as A&B as two commands.
    $env:DOTFILES_CLINK_STARTUP = '"' + (Join-Path $PSScriptRoot 'clink.cmd') + '"'
    & (Join-Path $env:SystemRoot 'System32/cmd.exe') /d /v:off /k '%DOTFILES_CLINK_STARTUP%'
    exit $LASTEXITCODE
}

if ($Host.Name -eq 'ConsoleHost' -and (Get-Command Set-PSReadLineOption -ErrorAction SilentlyContinue)) {
    if ((Get-Command Set-PSReadLineOption).Parameters.ContainsKey('Colors')) {
        Set-PSReadLineOption -Colors @{
            Command = '#89b4fa'; String = '#a6e3a1'; Operator = '#94e2d5'; Comment = '#7f849c'
            Parameter = '#fab387'; Variable = '#cba6f7'; Number = '#f5c2e7'; Keyword = '#cba6f7'; Error = '#f38ba8'
        }
    }
}
# Starship prints UTF-8 including its absolute executable path. An OEM code
# page would silently corrupt that path on a non-ASCII Windows profile.
$previousEncoding = [Console]::OutputEncoding
try {
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    $init = & $starship init powershell --print-full-init | Out-String
} finally {
    [Console]::OutputEncoding = $previousEncoding
}
if ($LASTEXITCODE -ne 0 -or -not $init.Trim()) { throw 'Starship PowerShell initialization failed.' }
Invoke-Expression $init

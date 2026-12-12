#requires -Version 5.1
# Run Apply or Restore in an elevated shell. Preview only reads the named source.
param([ValidateSet('Preview', 'Apply', 'Restore')][string]$Action = 'Preview')

$ErrorActionPreference = 'Stop'
$catalog = Join-Path (Split-Path (Split-Path $PSScriptRoot)) '.chezmoidata.toml'
$sources = @{}
$profile = ''
foreach ($line in [IO.File]::ReadLines($catalog)) {
    if ($line -match '^\[mirrors\.(tuna|upstream)\]$') { $profile = $Matches[1]; continue }
    if ($line.StartsWith('[')) { $profile = ''; continue }
    if ($profile -and $line -cmatch '^winget = "(https://[a-z0-9.-]+/[a-zA-Z0-9./_-]+)"$') {
        $sources.Add($profile, $Matches[1])
    }
}
if (!$sources.tuna -or !$sources.upstream -or $sources.tuna -eq $sources.upstream) {
    throw 'Missing or invalid WinGet mirror settings.'
}

function Invoke-WinGetSource([string[]]$Arguments) {
    $output = & winget.exe source @Arguments --disable-interactivity 2>&1
    if ($LASTEXITCODE -ne 0) { throw "WinGet source $($Arguments[0]) failed ($LASTEXITCODE)." }
    return $output
}

function Get-WinGetProfile {
    $json = Invoke-WinGetSource @('export', '--name', 'winget')
    try { $source = ($json -join "`n") | ConvertFrom-Json }
    catch { throw 'WinGet source export returned invalid JSON.' }
    # Match the signed index identity as well as its URL. A device may have
    # changed trust or explicit selection while retaining the stock name.
    if ($source.Name -ceq 'winget' -and $source.Type -eq 'Microsoft.PreIndexed.Package' -and
        $source.Arg -is [string] -and $source.Explicit -is [bool] -and !$source.Explicit) {
        $url = $source.Arg.TrimEnd('/')
        $trust = ($source.TrustLevel | Sort-Object) -join ','
        $full = 'Microsoft.Winget.Source_8wekyb3d8bbwe'
        $delta = 'Microsoft.Winget.Source.Delta_8wekyb3d8bbwe'
        if ($url -ceq $sources.upstream -and $source.Identifier -eq $full -and
            $trust -eq 'StoreOrigin,Trusted') { return 'upstream' }
        if ($url -ceq $sources.tuna -and $source.Identifier -in $full, $delta -and !$trust) { return 'tuna' }
    }
    throw 'Preserving a custom or unrecognized WinGet source.'
}

function Restore-WinGetSource {
    # Named reset restores built-in trust metadata and also clears the
    # tombstone left when remove succeeded but add failed.
    Invoke-WinGetSource @('reset', '--name', 'winget', '--force') | Out-Null
    if ((Get-WinGetProfile) -ne 'upstream') { throw 'WinGet source reset did not restore the default.' }
}

$current = Get-WinGetProfile
if ($Action -eq 'Preview') {
    Write-Output "Current winget source is $current. Apply selects $($sources.tuna). Restore selects $($sources.upstream)."
    return
}
if ($Action -eq 'Restore') {
    if ($current -ne 'upstream') { Restore-WinGetSource }
    Write-Output 'WinGet uses its upstream index.'
    return
}
if ($current -ne 'tuna') {
    Invoke-WinGetSource @('remove', '--name', 'winget') | Out-Null
    try {
        Invoke-WinGetSource @('add', '--name', 'winget', '--arg', $sources.tuna) | Out-Null
        if ((Get-WinGetProfile) -ne 'tuna') { throw 'WinGet mirror verification failed.' }
    } catch {
        try { Restore-WinGetSource }
        catch { throw 'WinGet mirror failed and rollback could not be verified. Check winget source list and run winget source reset --name winget.' }
        throw 'WinGet mirror failed. Restored and verified the original source.'
    }
}
Write-Output 'WinGet uses the regional index. Installer URLs remain publisher-owned.'

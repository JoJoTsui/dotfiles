# Native interactive launchers. Loading this module during a plan does no work.
function Get-WindowsClinkAsset {
    $asset = Get-Asset 'clink'
    Assert-Relative $asset.target
    if ($asset.version -notmatch '^\d+\.\d+\.\d+$' -or $asset.entry -ne 'clink_x64.exe') {
        Stop-Deployment 'invalid portable Clink release'
    }
    $asset.target = Join-Path $asset.target $asset.version
    return $asset
}

function Install-WindowsStarshipClink {
    $script:Step = 'install-common.clink'
    $asset = Get-WindowsClinkAsset
    $target = Join-Path $TargetHome $asset.target
    Assert-SafePath $target
    $scratch = Get-Scratch 'clink'
    try {
        # Keep the publisher ZIP. The executable and its companion DLL must
        # match its contents before an existing install can run a probe.
        $existing = [IO.Directory]::Exists($target)
        $bundle = if ($existing) { $target } else { Join-Path $scratch 'bundle' }
        $archive = Join-Path $bundle 'clink.zip'
        Assert-SafePath $archive
        if ($existing) {
            if (-not [IO.File]::Exists($archive) -or (Get-FileHash -LiteralPath $archive).Hash -ne $asset.sha256) {
                Stop-Deployment "unverified Clink installation preserved at $target"
            }
        } else {
            [IO.Directory]::CreateDirectory($bundle) | Out-Null
            Download-Verified $asset $archive
        }
        $payload = Join-Path $scratch 'payload'
        Expand-VerifiedZip $archive $payload
        foreach ($file in @($asset.entry, 'clink_dll_x64.dll', 'LICENSE')) {
            $sourceFile = Join-Path $payload $file
            $member = Join-Path $bundle $file
            Assert-SafePath $member
            if (-not [IO.File]::Exists($sourceFile)) { Stop-Deployment "missing portable Clink file: $file" }
            if (-not $existing) { [IO.File]::Move($sourceFile, $member) }
            elseif (-not [IO.File]::Exists($member) -or
                    (Get-FileHash -LiteralPath $member).Hash -ne (Get-FileHash -LiteralPath $sourceFile).Hash) {
                Stop-Deployment "modified Clink file preserved at $member"
            }
        }
        $version = Invoke-Tool (Join-Path $bundle $asset.entry) @('--version') -Quiet
        if ($version.Trim() -notmatch ('^' + [regex]::Escape($asset.version) + '(?:\.[a-f0-9]+)?$')) {
            Stop-Deployment 'portable Clink did not report its pinned version'
        }
        if (-not $existing) {
            [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target)) | Out-Null
            [IO.Directory]::Move($bundle, $target)
        }
    } finally {
        Remove-Item -LiteralPath $scratch -Recurse -Force
    }
}

function Add-WindowsStarshipShortcut($Settings, $Shell) {
    $id = 'Dotfiles.Starship.' + $Shell.file
    $key = 'ctrl+shift+' + $Shell.digit
    $actions = @()
    $bindings = @()
    if ($Settings.PSObject.Properties['actions']) { $actions = @($Settings.actions) }
    if ($Settings.PSObject.Properties['keybindings']) { $bindings = @($Settings.keybindings) }
    # Older Terminal versions stored keys on actions. Explicit unbindings also count.
    foreach ($item in ($actions + $bindings)) {
        if ($item.PSObject.Properties['id'] -and $item.id -eq $id) { return }
        if ($item.PSObject.Properties['keys']) {
            foreach ($chord in $item.keys) {
                if (($chord -replace '\s', '') -in @($key, ('shift+ctrl+' + $Shell.digit))) { return }
            }
        }
    }
    $action = [pscustomobject]@{ id = $id; command = @{ action = 'newTab'; profile = $Shell.id } }
    $binding = [pscustomobject]@{ id = $id; keys = $key }
    Set-WindowsTerminalProperty $Settings 'actions' ($actions + $action)
    Set-WindowsTerminalProperty $Settings 'keybindings' ($bindings + $binding)
}

function Write-WindowsStarshipLaunchers {
    $script:Step = 'apply-source.windows-starship'
    $clink = Get-WindowsClinkAsset
    $config = Join-Path $roots.config 'dotfiles/starship'
    Copy-RegularTree (Join-Path $Source 'deployment/starship/shell') $config
    Copy-RegularTree (Join-Path $Source 'deployment/starship/default_settings') (Join-Path $roots.state 'dotfiles/clink/default_settings')
    $ps = '"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"'
    $shells = @(
        @{ id = '{8635f530-dd57-4451-a2fa-ee964d25b51a}'; name = 'Windows PowerShell (Starship)'
           file = 'powershell'; digit = 1; exe = $ps; flags = '-NoExit'; args = '' }
        @{ id = '{470ad0e3-db57-4c0a-99cf-4162e622fd24}'; name = 'PowerShell 7 (Starship)'
           file = 'pwsh'; exe = 'pwsh.exe'; flags = '-NoExit'; args = '' }
        @{ id = '{a96cbc08-c157-4bb5-81e2-fc615f1281e0}'; name = 'Command Prompt (Starship)'
           file = 'cmd'; digit = 2; exe = $ps; flags = ''; args = ' -Clink "' + $clink.target + '\' + $clink.entry + '"' }
    )
    $profiles = @()
    foreach ($shell in $shells) {
        $launcher = Join-Path $TargetHome ('.local/bin/dotfiles-' + $shell.file + '.cmd')
        $marker = "@echo off`r`nrem Managed by dotfiles: Starship`r`n"
        $text = $marker + "setlocal DisableDelayedExpansion`r`nset NoDefaultCurrentDirectoryInExePath=1`r`n" +
            $shell.exe + ' -NoLogo -NoProfile ' + $shell.flags +
            ' -ExecutionPolicy Bypass -File "%~dp0..\..\.config\dotfiles\starship\start.ps1"' +
            $shell.args + "`r`nexit /b %errorlevel%`r`n"
        Assert-SafePath $launcher
        if ([IO.File]::Exists($launcher) -and -not [IO.File]::ReadAllText($launcher).StartsWith($marker)) {
            Stop-Deployment "Starship launcher would replace a device file: $launcher"
        }
        Write-Utf8 $launcher $text
        if ($shell.file -eq 'pwsh' -and -not (Get-Command pwsh.exe -CommandType Application -ErrorAction SilentlyContinue)) {
            continue
        }
        $profiles += [pscustomobject]@{
            guid = $shell.id; name = $shell.name
            commandline = '"%SystemRoot%\System32\cmd.exe" /d /v:off /c ""' + $launcher + '""'
        }
    }
    if ($selectedBundles -notcontains 'desktop') { return }
    foreach ($target in (Get-WindowsTerminalSettingsPaths)) {
        Update-WindowsTerminalSettings $target {
            param($settings)
            $terminal = $settings.profiles
            $property = $terminal.PSObject.Properties['list']
            $list = @()
            if ($null -ne $property) { $list = @($property.Value) }
            foreach ($entry in $profiles) {
                $match = @($list | Where-Object { $_.PSObject.Properties['guid'] -and $_.guid -eq $entry.guid })
                if (-not $match.Count) { $list += $entry }
            }
            Set-WindowsTerminalProperty $terminal 'list' $list
            foreach ($shell in $shells) {
                if ($shell.ContainsKey('digit')) { Add-WindowsStarshipShortcut $settings $shell }
            }
        }
    }
}

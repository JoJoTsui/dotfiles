function Read-OrcaHostRequests([string]$Path) {
    if (-not $Path) { return }
    $file = Get-Item -LiteralPath $Path -Force
    if ($file.PSIsContainer -or (Test-ReparsePath $file.FullName)) {
        Stop-Deployment 'HostsFile must be a regular file'
    }
    $seen = @{}
    $number = 0
    foreach ($line in [IO.File]::ReadAllLines($file.FullName)) {
        $number++
        if ($line -match '^\s*(#|$)') { continue }
        $fields = $line.Split('|')
        if ($fields.Count -notin @(2, 5) -or $fields[0] -cnotin @('wsl', 'ssh') -or
            $fields[1] -cnotmatch '^[A-Za-z0-9][A-Za-z0-9._-]*$' -or
            ($fields[0] -eq 'wsl' -and ($fields.Count -ne 2 -or $fields[1] -like 'docker-desktop*'))) {
            Stop-Deployment "invalid target on HostsFile line $number"
        }
        $kind, $name = $fields[0], $fields[1]
        $entry = $null
        if ($fields.Count -eq 5) {
            $address, $user, $port = $fields[2..4]
            if ($address -cnotmatch '^[A-Za-z0-9:][A-Za-z0-9._:-]*$' -or
                $user -cnotmatch '^[A-Za-z0-9_][A-Za-z0-9_.@-]*$' -or
                $port -notmatch '^[1-9][0-9]{0,4}$' -or [int]$port -gt 65535) {
                Stop-Deployment "invalid SSH endpoint on HostsFile line $number"
            }
            $entry = "Host $name`n    HostName $address`n    User $user`n    Port $port`n"
        }
        if ($seen["$kind|$name"]) { Stop-Deployment "duplicate target on HostsFile line $number" }
        $seen["$kind|$name"] = $true
        [pscustomobject]@{ kind = $kind; name = $name; entry = $entry }
    }
    if (-not $seen.Count) { Stop-Deployment 'empty HostsFile' }
}

function Publish-OrcaFile([string]$Path, [string]$Content, [switch]$Replace) {
    $temp = "$Path.$([guid]::NewGuid()).tmp"
    try {
        [IO.File]::WriteAllText($temp, $Content, [Text.UTF8Encoding]::new($false))
        if ($Replace) {
            [IO.File]::Replace($temp, $Path, [NullString]::Value)
        } else {
            [IO.File]::Move($temp, $Path)
        }
    } finally {
        if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) }
    }
}

function Set-OrcaSshAliases([string]$Ssh, [string[]]$Entries) {
    $config = Join-Path $Ssh 'config'
    $fragment = Join-Path $Ssh 'dotfiles-orca.conf'
    foreach ($path in @($Ssh, $config, $fragment)) {
        if ((Test-Path -LiteralPath $path) -and (Test-ReparsePath $path)) {
            Stop-Deployment "refusing a reparse point at $path"
        }
    }
    if ([IO.Directory]::Exists($config) -or [IO.Directory]::Exists($fragment)) {
        Stop-Deployment 'expected regular OpenSSH configuration files'
    }
    $header = "# Managed by dotfiles Orca. Edit the device HostsFile.`n"
    $content = $header + ($Entries -join "`n")
    $before = $null
    if ([IO.File]::Exists($fragment)) {
        $before = [IO.File]::ReadAllText($fragment)
        if (-not $before.StartsWith($header)) { Stop-Deployment "preserving unmanaged $fragment" }
    }
    [void][IO.Directory]::CreateDirectory($Ssh)
    if ($before -cne $content) { Publish-OrcaFile $fragment $content -Replace:($null -ne $before) }
    if ([IO.File]::Exists($config)) {
        Write-Output "Existing OpenSSH config preserved. Ensure 'Include dotfiles-orca.conf' precedes Host and Match blocks."
    } else {
        Publish-OrcaFile $config "Include dotfiles-orca.conf`n"
    }
    Write-Output "Prepared $($Entries.Count) SSH alias(es) in $fragment"
}

function Invoke-OrcaHosts([string]$Cli, [string]$HostsFile, [switch]$Configure, [switch]$RequireRegistered) {
    $requests = @(Read-OrcaHostRequests $HostsFile)
    $ssh = Join-Path $env:USERPROFILE '.ssh'
    # --include-wsl queries paired desktops. Only inventory this machine.
    try {
        $output = & $Cli host list --json 2>$null
        if ($LASTEXITCODE -ne 0) { throw 'host list failed' }
        $reply = ($output -join "`n") | ConvertFrom-Json
        if ($reply.ok -isnot [bool] -or -not $reply.ok -or $reply.result.hosts -isnot [array]) {
            throw 'invalid inventory'
        }
        $sshNames = @($reply.result.hosts | Where-Object { $_.kind -eq 'ssh' } | ForEach-Object { $_.name })
        $wslIds = @($reply.result.hosts | Where-Object { $_.kind -eq 'environment' -and $_.id -like 'wsl:*' } |
            ForEach-Object { $_.id })
    } catch {
        Stop-Deployment 'cannot read the local Orca host list. Open the Windows app and check orca host list --json.'
    }
    $entries = @($requests | Where-Object { $_.entry } | ForEach-Object { $_.entry })
    if ($Configure -and $entries.Count) { Set-OrcaSshAliases $ssh $entries }

    $distros = @{}
    $lxss = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss\*'
    foreach ($item in (Get-ItemProperty -Path $lxss -Name DistributionName,Version -ErrorAction SilentlyContinue)) {
        if ($item.DistributionName -and $item.DistributionName -notlike 'docker-desktop*') {
            $distros[$item.DistributionName] = $item.Version
        }
    }
    $version2 = @($distros.Values | Where-Object { $_ -eq 2 })
    foreach ($command in 'ssh.exe', 'wsl.exe') {
        $found = Get-Command $command -CommandType Application -ErrorAction SilentlyContinue
        $available = if ($found) { 'available' } else { 'missing' }
        Write-Output "${command}: $available"
    }
    Write-Output "OpenSSH config present: $([IO.File]::Exists((Join-Path $ssh 'config')))"
    Write-Output "WSL 2 distros: $($version2.Count). Orca lists $($sshNames.Count) SSH and $($wslIds.Count) local WSL hosts."
    $pending = 0
    foreach ($request in $requests) {
        $name = $request.name
        if ($request.kind -eq 'ssh') {
            $status = switch (@($sshNames -eq $name).Count) {
                0 { 'pending' }
                1 { 'registered' }
                default { 'ambiguous name' }
            }
        } elseif (-not $distros.ContainsKey($name)) {
            $status = 'not installed'
        } elseif ($distros[$name] -ne 2) {
            $status = 'requires WSL 2'
        } elseif ($wslIds -contains "wsl:$name") {
            $status = 'registered'
        } else {
            $status = 'pending'
        }
        if ($status -ne 'registered') { $pending++ }
        Write-Output "$($request.kind.ToUpperInvariant()) ${name}: $status"
    }
    if (-not $requests.Count -or $pending) {
        Write-Output 'Start Orca. In Settings > SSH, sync OpenSSH aliases.'
        Write-Output 'In Settings > Remote Orca servers > WSL hosts, choose Add WSL distro.'
    }
    if ($RequireRegistered -and $pending) { Stop-Deployment "$pending requested host(s) are not registered or ready" }
}

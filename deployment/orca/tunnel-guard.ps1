#requires -Version 5.1
# Opt-in, per-user guard for the existing T9K pairing. It owns only its SSH child.
using namespace System.Threading
using namespace System.Net

param(
    [ValidateSet('Status', 'Run', 'Stop', 'Register', 'Unregister', 'Start')][string]$Action = 'Status',
    [ValidateRange(1024, 65535)][int]$Port = 16768,
    [string]$SshPath = "$env:SystemRoot\System32\OpenSSH\ssh.exe",
    [string]$TargetHome
)
$ErrorActionPreference = 'Stop'
if ($PSBoundParameters.ContainsKey('SshPath') -and $Action -ne 'Run') {
    throw 'SshPath is only for foreground runs.'
}
if ($PSBoundParameters.ContainsKey('TargetHome') -and
    (!$TargetHome -or $Action -notin 'Register', 'Unregister')) {
    throw 'TargetHome requires a nonempty path and is only for Register or Unregister.'
}

$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$name = "Global\Dotfiles.Orca.T9K.$sid.$Port"

if ($Action -in 'Register', 'Start', 'Unregister') {
    if ($TargetHome) {
        if ($TargetHome -notmatch '^[A-Za-z]:[\\/]') { throw 'Use an absolute Windows home path.' }
        $local = Join-Path $TargetHome 'AppData\Local'
        $startup = Join-Path $TargetHome 'AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup'
    } else {
        $local = [Environment]::GetFolderPath('LocalApplicationData')
        $startup = [Environment]::GetFolderPath('Startup')
    }
    $copy = Join-Path $local 'dotfiles\orca-t9k\tunnel-guard.ps1'
    $shortcut = Join-Path $startup "Orca T9K tunnel $Port.lnk"
    foreach ($item in $copy, $shortcut) {
        $path = [IO.Path]::GetFullPath($item)
        while ($path) {
            if ((Test-Path -LiteralPath $path) -and
                ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint)) {
                throw "Refusing a linked path at $path"
            }
            $path = [IO.Path]::GetDirectoryName($path)
        }
    }
    $exe = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
    $command = '-NoProfile -NonInteractive -WindowStyle Hidden -File "' + $copy + '" Run -Port ' + $Port
    $linked = Test-Path -LiteralPath $shortcut
    $shell = New-Object -ComObject WScript.Shell
    if ($linked) {
        $link = $shell.CreateShortcut($shortcut)
        if ($link.TargetPath -ne $exe -or $link.Arguments -ne $command) {
            throw "Review the existing shortcut at $shortcut"
        }
    }
    if ($Action -eq 'Unregister') {
        if ($linked) { Remove-Item -LiteralPath $shortcut }
        return 'unregistered'
    }
    if ($Action -eq 'Register' -and !(Test-Path -LiteralPath $copy)) {
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($copy))
        [IO.File]::Copy($PSCommandPath, $copy, $false)
    }
    if ((Get-FileHash -LiteralPath $copy).Hash -ne (Get-FileHash -LiteralPath $PSCommandPath).Hash) {
        throw "The installed guard differs. Review $copy before replacing it."
    }
    if ($Action -eq 'Register') {
        if (!$linked) {
            [void][IO.Directory]::CreateDirectory($startup)
            $link = $shell.CreateShortcut($shortcut)
            $link.TargetPath = $exe
            $link.Arguments = $command
            $link.WorkingDirectory = [IO.Path]::GetDirectoryName($copy)
            $link.Description = 'Keep the Orca T9K loopback SSH tunnel available for this account.'
            $link.Save()
        }
        return 'registered'
    }
    if (!$linked) { throw 'Run Register first.' }
    # Let the user shell host the guard. An app job can reap even detached children.
    Start-Process -FilePath "$env:SystemRoot\explorer.exe" -ArgumentList ('"' + $shortcut + '"') -WindowStyle Hidden
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $ready = $null
    while (![EventWaitHandle]::TryOpenExisting($name, [ref]$ready)) {
        if ($timer.Elapsed.TotalSeconds -ge 10) { throw 'Windows did not start the guard.' }
        Start-Sleep -Milliseconds 200
    }
    $ready.Dispose()
    return 'running'
}

function Test-ForwardPort {
    # Observe the socket without making a connection to another program.
    $listeners = [NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    $listeners -contains [IPEndPoint]::new([IPAddress]::Loopback, $Port) -or
        $listeners -contains [IPEndPoint]::new([IPAddress]::Any, $Port)
}

function Get-ForwardOwner {
    # Use the numeric peer endpoint because the state label is localized.
    $rows = & "$env:SystemRoot\System32\netstat.exe" -ano -p tcp
    if ($LASTEXITCODE) { return }
    foreach ($row in $rows) {
        if ($row -match "^\s*TCP\s+127\.0\.0\.1:$Port\s+0\.0\.0\.0:0\s+\S+\s+(\d+)\s*$") {
            return [int]$Matches[1]
        }
    }
}

$stop = $null
if ($Action -ne 'Run') {
    if (![EventWaitHandle]::TryOpenExisting($name, [ref]$stop)) { return 'stopped' }
    try {
        if ($Action -eq 'Status') {
            if (!(Test-ForwardPort)) { return 'waiting' }
            $listener = Get-ForwardOwner
            $marker = $null
            if (!$listener -or ![EventWaitHandle]::TryOpenExisting("$name.$listener", [ref]$marker)) {
                return 'occupied'
            }
            $marker.Dispose()
            return 'listening'
        }
        [void]$stop.Set()
    } finally { $stop.Dispose() }
    # Release the named event before checking whether the owner has finished.
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ([EventWaitHandle]::TryOpenExisting($name, [ref]$stop)) {
        $stop.Dispose()
        if ($timer.Elapsed.TotalSeconds -ge 8) { throw 'The guard did not finish stopping.' }
        Start-Sleep -Milliseconds 100
    }
    return 'stopped'
}

# Creating the event elects one owner across all starts for this user and port.
$created = $false
$stop = [EventWaitHandle]::new($false, 'ManualReset', $name, [ref]$created)
try {
    if (!$created) { return }
    $options = @(
        '-q -n -N -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no'
        '-o ExitOnForwardFailure=yes -o ConnectTimeout=10 -o ServerAliveInterval=30 -o ServerAliveCountMax=3'
        '-o ControlMaster=no -o ControlPath=none -o ForwardAgent=no'
        "-L 127.0.0.1:$($Port):127.0.0.1:$Port workhorse"
    )
    $launch = [Diagnostics.ProcessStartInfo]::new($SshPath, ($options -join ' '))
    $launch.UseShellExecute = $false
    $launch.CreateNoWindow = $true
    $delay = 1
    while (!$stop.WaitOne(0)) {
        if (Test-ForwardPort) {
            [void]$stop.WaitOne(5000)
            continue
        }
        $child = $marker = $null
        try {
            $child = [Diagnostics.Process]::Start($launch)
            $timer = [Diagnostics.Stopwatch]::StartNew()
            while (!$child.HasExited -and !$stop.WaitOne(500)) {
                if (Test-ForwardPort) {
                    if ((Get-ForwardOwner) -eq $child.Id) {
                        $marker = [EventWaitHandle]::new($false, 'ManualReset', "$name.$($child.Id)")
                        $delay = 1
                    }
                    break
                }
                if ($timer.Elapsed.TotalSeconds -ge 30) { break }
            }
            # No process creation or network probes in the steady state.
            while ($marker -and !$stop.WaitOne(3000) -and !$child.HasExited -and (Test-ForwardPort)) {}
        } catch [ComponentModel.Win32Exception] {
            Write-Verbose 'OpenSSH is unavailable. Retrying.'
        } finally {
            if ($marker) { $marker.Dispose() }
            if ($child) {
                if (!$child.HasExited) { $child.Kill(); $child.WaitForExit() }
                $child.Dispose()
            }
        }
        [void]$stop.WaitOne($delay * 1000)
        $delay = [Math]::Min(30, $delay * 2)
    }
} finally { $stop.Dispose() }

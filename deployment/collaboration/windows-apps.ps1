function Get-CollaborationGuiVersion([string]$Path, [string]$Product) {
    $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($Path)
    if ($info.ProductName -ne $Product -or -not $info.FileVersion) {
        throw "Unexpected product at $Path. Check the existing $Product GUI installation."
    }
    # The gateway CLI can also be named magpie.exe. Check PE machine and
    # subsystem without executing a possibly device-owned binary.
    $reader = [IO.BinaryReader]::new([IO.File]::OpenRead($Path))
    try {
        $reader.BaseStream.Position = 0x3c
        $pe = $reader.ReadUInt32()
        $reader.BaseStream.Position = $pe
        if ($reader.ReadUInt32() -ne 0x4550 -or $reader.ReadUInt16() -ne 0x8664) {
            throw "Expected an x64 $Product GUI at $Path."
        }
        $reader.BaseStream.Position = $pe + 24 + 68
        if ($reader.ReadUInt16() -ne 2) { throw "Expected the $Product GUI at $Path." }
    } finally {
        $reader.Dispose()
    }
    return $info.FileVersion
}

function Invoke-CollaborationMagpie([switch]$Install) {
    # SHA-256 of the standalone GUI verified against yetone's Ed25519
    # signature for this asset. The Windows binary has no Authenticode signature.
    $digest = '6d60e350575799c5b952225efea9f16dce986dc99667b3cfc11bc16ab4b2d028'
    $pin = '0.1.7905'
    $url = "https://github.com/yetone/magpie-releases/releases/download/v$pin/magpie-windows-amd64.exe"
    $magpie = Join-Path $env:LOCALAPPDATA 'Programs\magpie\magpie.exe'
    $shortcut = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Magpie.lnk'
    Assert-CollaborationPath -Path $magpie -Root $env:LOCALAPPDATA
    Assert-CollaborationPath -Path $shortcut -Root $env:APPDATA
    $existing = [IO.File]::Exists($magpie)
    $linked = [IO.File]::Exists($shortcut)
    if ([IO.Directory]::Exists($magpie) -or [IO.Directory]::Exists($shortcut)) {
        throw 'A folder occupies the Magpie GUI or shortcut path. Review it before installing.'
    }
    if ($linked) {
        $link = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
        if ($link.TargetPath -ne $magpie -or $link.Arguments) { throw "Review the existing Magpie shortcut at $shortcut." }
    }
    $folder = [IO.Path]::GetDirectoryName($magpie)
    if (-not $existing) {
        if (-not $Install) { throw 'Magpie GUI is missing. Run collaboration.ps1 -Action install.' }
        if (-not $linked -and (Get-StartApps -Name Magpie)) {
            throw 'Another Magpie app is registered. Review it before installing the GUI.'
        }
        . (Join-Path $PSScriptRoot '..\windows-releases.ps1')
        [IO.Directory]::CreateDirectory($folder) | Out-Null
        $download = Join-Path $folder ([IO.Path]::GetRandomFileName())
        try {
            try { Save-ReleaseDownload $url $download }
            catch { throw 'Magpie GUI download failed. Check GitHub connectivity and retry.' }
            if ((Get-FileHash -Algorithm SHA256 -LiteralPath $download).Hash -ne $digest) {
                throw 'Magpie GUI SHA-256 mismatch. Check the release and retry.'
            }
            [IO.File]::Move($download, $magpie)
        } finally {
            if ([IO.File]::Exists($download)) { Remove-Item -LiteralPath $download }
        }
    }
    $version = Get-CollaborationGuiVersion $magpie 'magpie'
    if ([version]$version -lt [version]$pin) {
        throw "Magpie GUI $version predates $pin. Review the existing app before updating."
    }
    if ($existing -and $version -eq $pin -and (Get-FileHash -Algorithm SHA256 -LiteralPath $magpie).Hash -ne $digest) {
        throw 'Magpie GUI SHA-256 mismatch. Review the existing executable.'
    }
    if (-not $linked) {
        if (-not $Install) { throw 'Magpie GUI shortcut is missing. Run collaboration.ps1 -Action install.' }
        [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($shortcut)) | Out-Null
        $link = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
        $link.TargetPath = $magpie
        $link.WorkingDirectory = $folder
        $link.Save()
    }
    $outcome = if ($existing) { 'reused' } else { 'installed' }
    Write-Output "Magpie GUI $version $outcome"
}

function Get-CollaborationChatGPT {
    $packages = @(Get-AppxPackage -Name OpenAI.Codex -ErrorAction Stop)
    if (-not $packages.Count) { return }
    $app = $packages[0]
    if ($packages.Count -ne 1 -or $app.PackageFamilyName -ne 'OpenAI.Codex_2p2nqsd0c76g0' -or
        $app.Architecture -ne 'X64' -or $app.Status -ne 'Ok' -or -not $app.Version -or -not $app.InstallLocation -or
        -not [IO.File]::Exists((Join-Path $app.InstallLocation 'app\ChatGPT.exe'))) {
        throw 'Review the OpenAI.Codex package. Expected the x64 ChatGPT desktop app from the Microsoft Store.'
    }
    return $app.Version
}

function Get-CollaborationFeishu {
    $path = Join-Path $env:LOCALAPPDATA 'Feishu\app\Feishu.exe'
    Assert-CollaborationPath -Path $path -Root $env:LOCALAPPDATA
    if (-not [IO.File]::Exists($path)) {
        $localized = [string][char]0x98DE + [char]0x4E66
        if ((Test-Path -LiteralPath ([IO.Path]::GetDirectoryName($path))) -or
            (Get-StartApps -Name Feishu) -or (Get-StartApps -Name $localized)) {
            throw "Review the existing Feishu installation. Expected $path."
        }
        return
    }
    $signature = Get-AuthenticodeSignature -LiteralPath $path
    if ($signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne 'Beijing Feishu Technology Co.,Ltd.') {
        throw 'Review the Feishu installation. Its publisher signature could not be verified.'
    }
    return Get-CollaborationGuiVersion $path 'Feishu'
}

function Invoke-CollaborationPackage($Name, $Id, $Source, [scriptblock]$Probe, [switch]$Install) {
    $version = & $Probe
    if ($version) {
        Write-Output "$Name $version reused"
        return
    }
    if (-not $Install) { throw "$Name is missing. Rerun this command with -Action install." }
    if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) {
        throw "Install Windows App Installer to get WinGet, then retry $Name."
    }
    winget.exe install --id $Id --exact --source $Source --silent --no-upgrade
    if ($LASTEXITCODE) { throw "WinGet failed or was cancelled for $Name (exit $LASTEXITCODE). Review and retry." }
    $version = & $Probe
    if (-not $version) { throw "WinGet finished but $Name could not be verified. Review the installation." }
    Write-Output "$Name $version installed"
}

function Invoke-CollaborationChatGPT([switch]$Install) {
    Invoke-CollaborationPackage 'ChatGPT' '9PLM9XGG6VKS' 'msstore' { Get-CollaborationChatGPT } -Install:$Install
}

function Get-CollaborationLarkVersion([string]$Path) {
    try { $reported = & $Path --version 2>$null }
    catch { throw 'Cannot run lark-cli.exe. Review the local installation.' }
    if ($LASTEXITCODE -or $reported -isnot [string] -or $reported -cnotmatch '^lark-cli version (\d+\.\d+\.\d+)$') {
        throw 'Unexpected lark-cli.exe version output. Review the local installation.'
    }
    return $Matches[1]
}

function Invoke-CollaborationLarkCli([switch]$Install) {
    $pin = '1.0.102'
    # The publisher ships the archive checksum in @larksuite/cli's checksums.txt.
    $archiveHash = 'd8a1fcc6ab2e6b082c98d63ffaf9fb109575d8bcbf445475af8965de6efe570e'
    $memberHash = '3bb5daa8a0a0da937ce03640ccb46150124f6eb01657df43c83c112d07a0766a'
    $target = Join-Path $env:USERPROFILE '.local\bin\lark-cli.exe'
    Assert-CollaborationPath -Path $target -Root $env:USERPROFILE
    if ([IO.Directory]::Exists($target)) { throw "A folder occupies $target." }
    $existing = if ([IO.File]::Exists($target)) { $target }
                else { Get-Command lark-cli.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1 }
    if ($existing) {
        $version = Get-CollaborationLarkVersion $existing
        if ([version]$version -lt [version]$pin) {
            throw "Lark CLI $version predates $pin. Review the existing installation before updating."
        }
        if ($version -eq $pin -and (Get-FileHash -Algorithm SHA256 -LiteralPath $existing).Hash -ne $memberHash) {
            throw 'Lark CLI SHA-256 mismatch. Review the existing executable.'
        }
        Write-Output "Lark CLI $version reused"
        return
    }
    if (!$Install) { throw 'Lark CLI is missing. Run collaboration.ps1 -Action install -Only lark-cli.' }
    . (Join-Path $PSScriptRoot '..\windows-releases.ps1')
    $url = "https://github.com/larksuite/cli/releases/download/v$pin/lark-cli-$pin-windows-amd64.zip"
    $folder = [IO.Path]::GetDirectoryName($target)
    [IO.Directory]::CreateDirectory($folder) | Out-Null
    $stage = Join-Path $folder ([IO.Path]::GetRandomFileName())
    try {
        try { Save-ReleaseDownload $url "$stage.zip" }
        catch { throw 'Lark CLI download failed. Check GitHub connectivity and retry.' }
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath "$stage.zip").Hash -ne $archiveHash) {
            throw 'Lark CLI archive SHA-256 mismatch.'
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $zip = [IO.Compression.ZipFile]::OpenRead("$stage.zip")
        try { [IO.Compression.ZipFileExtensions]::ExtractToFile($zip.GetEntry('lark-cli.exe'), "$stage.exe") }
        finally { $zip.Dispose() }
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath "$stage.exe").Hash -ne $memberHash) {
            throw 'Lark CLI executable SHA-256 mismatch.'
        }
        if ((Get-CollaborationLarkVersion "$stage.exe") -ne $pin) { throw 'Unexpected Lark CLI release.' }
        [IO.File]::Move("$stage.exe", $target)
    } finally {
        [IO.File]::Delete("$stage.zip")
        [IO.File]::Delete("$stage.exe")
    }
    Write-Output "Lark CLI $pin installed"
}

function Invoke-CollaborationTailscale([switch]$Install) {
    $root = if ($env:ProgramW6432) { $env:ProgramW6432 } else { $env:ProgramFiles }
    $cli = Join-Path $root 'Tailscale\tailscale.exe'
    Invoke-CollaborationPackage 'Tailscale' 'Tailscale.Tailscale' 'winget' {
        Assert-CollaborationPath -Path $cli -Root $root
        if (![IO.File]::Exists($cli)) {
            if ((Test-Path -LiteralPath (Split-Path -Parent $cli)) -or (Get-StartApps -Name Tailscale) -or
                (Get-Command tailscale.exe -CommandType Application -ErrorAction SilentlyContinue)) {
                throw "Review the existing Tailscale installation. Expected $cli."
            }
            return
        }
        $signature = Get-AuthenticodeSignature -LiteralPath $cli
        $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($cli)
        if ($signature.Status -ne 'Valid' -or
            $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne 'Tailscale Inc.' -or
            $info.ProductName -ne 'Tailscale' -or $info.OriginalFilename -ne 'tailscale.exe' -or !$info.FileVersion) {
            throw 'Review the Tailscale CLI. Its publisher or product identity could not be verified.'
        }
        return $info.FileVersion
    } -Install:$Install

    # Status JSON can contain a login URL even when peer output is disabled.
    $state = $null
    try {
        $status = & $cli status --json --peers=false 2>$null
        if (!$LASTEXITCODE) { $state = ($status | ConvertFrom-Json).BackendState }
    } catch {
        Wait-ForSetup 'Check the local Tailscale service and retry status.'
    }
    if ($state -is [string] -and $state -ceq 'Running') {
        Write-Output 'Tailscale is Running.'
    } else {
        Wait-ForSetup 'Open Tailscale in the system tray. Check the service, sign in or reconnect, then retry status.'
    }
}

function Invoke-CollaborationApps([switch]$Install) {
    Invoke-CollaborationMagpie -Install:$Install
    foreach ($file in 'Orca.exe', 'resources\bin\orca.exe') {
        Assert-CollaborationPath -Path (Join-Path $env:LOCALAPPDATA "Programs\Orca\$file") -Root $env:LOCALAPPDATA
    }
    $record = Join-Path $env:USERPROFILE '.local\state\dotfiles\orca-installation.json'
    Assert-CollaborationPath -Path $record -Root $env:USERPROFILE
    $action = if ($Install) { 'install' } else { 'status' }
    & (Join-Path $PSScriptRoot '..\orca.ps1') -Action $action
    if (-not $?) { throw "Orca $action failed. Review the Orca installation." }

    Invoke-CollaborationChatGPT -Install:$Install
    Invoke-CollaborationPackage 'Feishu' 'ByteDance.Feishu' 'winget' { Get-CollaborationFeishu } -Install:$Install
}

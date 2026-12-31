[CmdletBinding()]
param(
    [ValidateSet('plan', 'install', 'status', 'bind')][string]$Action = 'plan',
    [switch]$WithEgoLite,
    [ValidateSet('dot', 'ego-lite', 'lark-cli', 'tailscale')][string]$Only
)

$ErrorActionPreference = 'Stop'
$Action = $Action.ToLowerInvariant()
if ($WithEgoLite -and $Action -eq 'bind') { throw 'Use -WithEgoLite with plan, install or status.' }
if ($Only -and ($WithEgoLite -or $Action -eq 'bind')) {
    throw 'Use -Only with plan, install or status and without -WithEgoLite.'
}
if ($Only -eq 'ego-lite') { $WithEgoLite = $true }
$dotInstructions = @'
Open ChatGPT and sign in. In your Dot profile, choose Computers > Your computer > Allow access.
Review and confirm access on this PC. Keep ChatGPT open. Dot access remains unverified by this command.
'@
if ($Action -eq 'plan') {
    if ($Only -eq 'lark-cli') {
        Write-Output 'Reuse a native lark-cli.exe or verify the Windows x64 release with SHA-256 and install it in ~/.local/bin.'
        Write-Output 'Sign in separately. This command does not authorize an account or start a listener.'
        exit 0
    }
    if ($Only -eq 'tailscale') {
        Write-Output 'Verify or install Tailscale.Tailscale with WinGet on Windows x64. Installation may require administrator approval.'
        Write-Output 'Check local status. Sign in from the system tray. No automatic login or network configuration.'
        exit 0
    }
    if ($Only -eq 'dot') {
        Write-Output 'Verify or install ChatGPT desktop on Windows x64 with WinGet (Microsoft Store 9PLM9XGG6VKS).'
        Write-Output $dotInstructions
        exit 0
    }
    $browser = if ($WithEgoLite) { 'Install or reuse the Ego Lite GUI and check its bundled ego-browser.' }
               else { 'Add -WithEgoLite to install or reuse the GUI.' }
    if ($Only -eq 'ego-lite') {
        Write-Output "Prepare the Ego Lite launcher, settings and companion skill. $browser"
        exit 0
    }
    @"
Windows x64 collaboration (current account only)
1. Magpie GUI (per-user application and Start Menu shortcut)
2. Orca desktop and matching bundled CLI
3. ChatGPT desktop with Dot (Microsoft Store)
4. Feishu (ByteDance.Feishu)
5. Ego Lite launcher, settings and companion skill. $browser
6. OpenCode and the Dot mail transport (Node and the Bun-managed Codex app server)
7. MiniMax DeepSeek 1214 Max for new Orca OpenCode chats and Feishu Dispatch
8. One private Feishu receiver, Dot first, Windows by default, optional Mac

Run -Action install to add missing parts. Complete sign-ins on this device.
Run -Action bind after private pairing. Check local readiness with -Action status.
No startup changes, account imports, test messages or second receiver.
"@
    exit 0
}

function Assert-CollaborationPath([string]$Path, [string]$Root) {
    $current = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    $base = [IO.Path]::GetFullPath($Root).TrimEnd('\')
    if ($current -ne $base -and !$current.StartsWith($base + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'The collaboration path is outside the selected account.'
    }
    while ($current) {
        try {
            $attributes = [IO.File]::GetAttributes($current)
            if ($attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw 'Review the linked collaboration path before continuing.'
            }
        } catch [IO.FileNotFoundException] {
        } catch [IO.DirectoryNotFoundException] {
        }
        if ($current -eq $base) { break }
        $current = [IO.Path]::GetDirectoryName($current)
    }
}

function Wait-ForSetup([string]$Message) {
    Write-Host "Pending. $Message"
    exit 2
}

function Read-LocalSettings([string]$Path) {
    Assert-CollaborationPath $Path $env:USERPROFILE
    try {
        $settings = [IO.File]::ReadAllText($Path) | ConvertFrom-Json
        if ($settings -is [pscustomobject]) { return $settings }
    } catch {}
    throw "Review the local $([IO.Path]::GetFileName($Path)) file."
}

function Confirm-File([string]$Path, [string]$Source, [switch]$Publish) {
    Assert-CollaborationPath $Path $env:USERPROFILE
    $name = [IO.Path]::GetFileName($Path)
    if (![IO.File]::Exists($Path)) {
        if (!$Publish) { Wait-ForSetup "Missing $name. Run -Action install or finish -Action bind." }
        $parent = [IO.Path]::GetDirectoryName($Path)
        [void][IO.Directory]::CreateDirectory($parent)
        $pending = Join-Path $parent ([IO.Path]::GetRandomFileName())
        try {
            [IO.File]::Copy($Source, $pending, $false)
            [IO.File]::Move($pending, $Path)
        } finally {
            if ([IO.File]::Exists($pending)) { [IO.File]::Delete($pending) }
        }
    }
    $digest = (Get-FileHash -LiteralPath $Path).Hash
    if ($digest -eq (Get-FileHash -LiteralPath $Source).Hash) { return }
    # The prior plugin only supports the full Pixi Node path. Keep working bindings in place.
    if ($name -eq 'owner-dispatch.js' -and (& $nodeResolver) -eq $node -and $digest -in @(
        'c5bb68bbf90789d69ca646795632a91747fffcea0dc74c6df1021551b0514822'
        'a5fbdb4c09e4507ca04cfd1323b2ad1b9e2a3b9faf89f98bc55ecb62d0ecab22'
    )) { return }
    throw "Existing $name differs. Review it locally. Nothing was overwritten."
}

function Install-Dependency([string]$Starter) {
    if ($Action -ne 'install') { Wait-ForSetup "Missing $Starter. Run -Action install." }
    $bootstrap = Join-Path $PSScriptRoot '..\bootstrap.ps1'
    & "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -File $bootstrap -Starter $Starter
    if ($LASTEXITCODE) { throw "Cannot prepare $Starter. Check the bootstrap diagnostic." }
}

function Test-DotMailRuntime {
    return [IO.File]::Exists($codex) -and [IO.File]::Exists($backend) -and [bool](& $nodeResolver)
}

function Get-LocalBot {
    try {
        $list = & $cli bot list --environment local --json 2>$null
        if ($LASTEXITCODE) { throw 'unavailable' }
        $result = ($list -join [Environment]::NewLine) | ConvertFrom-Json
        if (![object]::Equals($result.ok, $true) -or $result.result.bots -isnot [array]) { throw 'invalid list' }
    } catch {
        Wait-ForSetup 'Open Orca and check the local Feishu Dispatch bot.'
    }
    $matchesByName = @($result.result.bots | Where-Object { $_.name -ceq 'Feishu Dispatch' })
    if ($matchesByName.Count -ne 1 -or ![object]::Equals($matchesByName[0].id, $identity.id) -or
        ![object]::Equals($matchesByName[0].paused, $false)) {
        Wait-ForSetup 'Check the unique local Feishu Dispatch bot, its folder and its paused state.'
    }
    $links = $matchesByName[0].linked
    if ($links -isnot [array] -or $links.Count -ne 1 -or $links[0] -isnot [string] -or
        $links[0] -notmatch '^(?:Feishu|Lark)\b') {
        Wait-ForSetup 'Pair only the owner DM to Feishu Dispatch in Orca. Keep a single Feishu connection. See docs/ORCA.md.'
    }
    return $matchesByName[0]
}

$machine = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
if ([Environment]::OSVersion.Platform -ne 'Win32NT' -or $machine -ne 'AMD64') {
    throw 'Collaboration requires native Windows x64.'
}
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$profiles = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList'
$account = Get-ItemPropertyValue -LiteralPath "$profiles\$sid" -Name ProfileImagePath -ErrorAction SilentlyContinue
if (!$account -or ![IO.Directory]::Exists($account) -or $env:USERPROFILE -ne $account -or
    ($env:HOME -and $env:HOME -ne $account) -or ($env:DEPLOY_HOME -and $env:DEPLOY_HOME -ne $account) -or
    $env:LOCALAPPDATA -ne (Join-Path $account 'AppData\Local') -or $env:APPDATA -ne (Join-Path $account 'AppData\Roaming')) {
    throw 'Use the signed-in Windows account and its own home and AppData directories.'
}
foreach ($path in $account, $env:LOCALAPPDATA, $env:APPDATA) { Assert-CollaborationPath $path $account }
$install = $Action -eq 'install'
. (Join-Path $PSScriptRoot 'collaboration\windows-apps.ps1')
if ($Only -eq 'lark-cli') {
    Invoke-CollaborationLarkCli -Install:$install
    exit 0
}
if ($Only -eq 'tailscale') {
    Invoke-CollaborationTailscale -Install:$install
    exit 0
}
if ($Only -eq 'dot') {
    Invoke-CollaborationChatGPT -Install:$install
    Write-Output $dotInstructions
    exit 0
}
if (!$Only) { Invoke-CollaborationApps -Install:$install }

if ($Action -ne 'bind') {
    if ($install) {
        & "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -File "$PSScriptRoot\..\bootstrap.ps1" -Area ego-lite
        if ($LASTEXITCODE) { throw 'Cannot prepare Ego Lite support. Check the bootstrap diagnostic.' }
    }
    $launcher = Join-Path $account '.local\bin\dotfiles-ego-lite.cmd'
    foreach ($file in $launcher, "$account\.config\dotfiles\ego-lite.json",
        "$account\.local\lib\dotfiles\ego_lite.py", "$account\.local\lib\dotfiles\ego_native.py",
        "$account\.agents\skills\ego-lite\SKILL.md", "$account\.claude\skills\ego-lite\SKILL.md",
        "$account\.minimax\skills\ego-lite\SKILL.md") {
        Assert-CollaborationPath $file $account
        if (![IO.File]::Exists($file)) {
            $retry = if ($WithEgoLite) { '.\deployment\collaboration.ps1 -Action install -Only ego-lite' }
                     else { '.\bootstrap.ps1 -Area ego-lite' }
            Wait-ForSetup "Missing Ego Lite support at $file. Run $retry"
        }
    }
    if ($WithEgoLite) {
        & $launcher $Action
        if ($LASTEXITCODE) {
            if ($install) { throw 'Ego Lite setup failed. Check Python, the app and its bundled ego-browser.' }
            Wait-ForSetup 'Check Python and the Ego Lite GUI. Use -Action install -Only ego-lite to add a missing app.'
        }
    } else {
        Write-Output 'Ego Lite support files present. Use -WithEgoLite to include the GUI.'
    }
}
if ($Only -eq 'ego-lite') { exit 0 }

$openCode = Join-Path $account '.local\bin\opencode.cmd'
$packages = Join-Path $account '.bun\managed\codex\node_modules\@openai'
$codex = Join-Path $packages 'codex\bin\codex.js'
$backend = Join-Path $packages 'codex-win32-x64\vendor\x86_64-pc-windows-msvc\bin\codex.exe'
$node = Join-Path $account '.pixi\bin\node.exe'
$starterNode = Join-Path $account '.local\share\dotfiles\starter\bin\node.exe'
$nodeResolver = Join-Path $PSScriptRoot 'orca\dot-node.ps1'
foreach ($path in $openCode, $node, $starterNode, $codex, $backend) { Assert-CollaborationPath $path $account }
if (![IO.File]::Exists($openCode) -and !(Get-Command opencode.exe,opencode.cmd -CommandType Application -ErrorAction SilentlyContinue)) {
    Install-Dependency opencode
    if (![IO.File]::Exists($openCode)) { throw 'OpenCode installation incomplete.' }
}
if (!(Test-DotMailRuntime)) {
    Install-Dependency dot-mail
    if (!(Test-DotMailRuntime)) {
        throw 'Dot mail needs the managed Node and Codex app server.'
    }
}
Write-Output 'OpenCode and Dot mail runtime files present.'
$addresses = @(Get-NetTCPConnection -State Listen -LocalPort 3425 -ErrorAction SilentlyContinue | ForEach-Object LocalAddress)
if (!$addresses.Count) { Wait-ForSetup 'Open Magpie. Sign in to MiniMax China, enable DeepSeek-Flash and serve on 127.0.0.1:3425. Run install again.' }
if ($addresses.Count -ne 1 -or $addresses[0] -ne '127.0.0.1') {
    throw 'Check Magpie. Collaboration requires only 127.0.0.1:3425 on this port.'
}
$source = Join-Path $PSScriptRoot 'orca'
$plugin = Join-Path $account '.config\opencode\plugins\orca-minimax.js'
$bot = Join-Path $account '.orca\bots\feishu-dispatch'
$tools = Join-Path $bot '.opencode'
$policy = Join-Path $bot 'opencode.jsonc'
$cli = Join-Path $env:LOCALAPPDATA 'Programs\Orca\resources\bin\orca.exe'
Confirm-File $plugin (Join-Path $source 'orca-minimax.js') -Publish:$install
Assert-CollaborationPath "$bot\SOUL.md" $account
if (![IO.File]::Exists("$bot\SOUL.md") -or ![IO.File]::Exists("$bot\bot.json")) {
    Wait-ForSetup 'Create Feishu Dispatch in local Orca with Only you and Ask for approval. Follow docs/ORCA.md, then run install again.'
}
$identity = Read-LocalSettings "$bot\bot.json"
if ($identity.id -isnot [string] -or !$identity.id -or $identity.name -cne 'Feishu Dispatch') {
    throw 'Review the existing bot folder. Expected Feishu Dispatch.'
}
if (Test-Path -LiteralPath "$bot\opencode.json") { throw 'Review the existing opencode.json before adding a bot policy.' }
Confirm-File $policy (Join-Path $source 'feishu-dispatch.opencode.jsonc') -Publish:$install
$config = Join-Path $tools 'opencode.jsonc'
$template = Join-Path $PSScriptRoot 'collaboration\opencode.jsonc'
Assert-CollaborationPath $config $account
$configured = [IO.File]::Exists($config)
$managed = $configured -and (Get-FileHash -LiteralPath $config).Hash -eq (Get-FileHash -LiteralPath $template).Hash
if ($managed -or (!$configured -and !(Test-Path -LiteralPath "$tools\opencode.json") -and $install)) {
    Confirm-File "$tools\dot.md" "$source\dot-handoff\dot.md" -Publish:$install
    Confirm-File "$tools\dispatch.md" "$PSScriptRoot\collaboration\dispatch.md" -Publish:$install
    Confirm-File $config $template -Publish:$install
} else {
    $instructions = [IO.File]::ReadAllText("$bot\SOUL.md")
    foreach ($tool in 'dispatch_prompt', 'herdr_sessions', 'dot_mail') {
        if (!$instructions.Contains($tool)) {
            Wait-ForSetup 'Preserved local configuration. Merge deployment\collaboration\dispatch.md into the bot Soul, then rerun install.'
        }
    }
}
try { & (Join-Path $PSScriptRoot 'orca.ps1') -Action dispatch-check }
catch { Wait-ForSetup "Check Magpie, MiniMax DeepSeek 1214 Max and local Orca. Run deployment\orca.ps1 -Action dispatch-check for details." }

$localBot = Get-LocalBot
if (!(Test-Path -LiteralPath "$env:SystemRoot\System32\OpenSSH\ssh.exe" -PathType Leaf)) {
    Wait-ForSetup 'Enable OpenSSH Client in Windows Optional Features for the Herdr connection.'
}
$ownerPath = Join-Path $tools 'owner-dispatch.json'
$dotPath = Join-Path $tools 'dot-mail.json'
foreach ($path in $ownerPath, $dotPath) { Assert-CollaborationPath $path $account }
if ($Action -eq 'bind') {
    Write-Output 'Confirm one receiver, Only you, Ask for approval and the private owner DM in Orca.'
    $selectModel = ![IO.File]::Exists($ownerPath) -or $localBot.agent -cne 'opencode'
    if ($selectModel) { Write-Output 'This selects OpenCode with MiniMax DeepSeek 1214 Max for Feishu Dispatch.' }
    Write-Output 'Never enter credentials here.'
    if ((Read-Host 'Type paired to continue') -cne 'paired') { Wait-ForSetup 'Binding cancelled.' }
    if ($selectModel) {
        try {
            $reply = & $cli bot set --bot 'Feishu Dispatch' --environment local --agent opencode --model orca-minimax/minimax-cn/DeepSeek-Flash --effort max --json 2>$null
            if ($LASTEXITCODE -or ![object]::Equals((($reply -join [Environment]::NewLine) | ConvertFrom-Json).ok, $true)) {
                throw 'not acknowledged'
            }
        } catch { throw 'Orca did not confirm the bot model. Check the bot settings before retrying.' }
        $localBot = Get-LocalBot
    }
}
if ($localBot.agent -cne 'opencode') { Wait-ForSetup 'Run -Action bind to select OpenCode for Feishu Dispatch.' }
if (![IO.File]::Exists($ownerPath)) {
    if ($Action -ne 'bind') { Wait-ForSetup 'Follow docs/ORCA.md to identify the private owner session, then run -Action bind.' }
    $session = Read-Host 'Private Feishu OpenCode session ID'
    $target = Read-Host 'SSH target for Herdr (user@127.0.0.1)'
    $port = Read-Host 'Local SSH port'
    & "$source\bind-owner-dispatch.ps1" -OwnerSessionId $session -SshTarget $target -SshPort $port
}
$owner = Read-LocalSettings $ownerPath
foreach ($file in 'plugins\owner-dispatch.js', 'herdr-sessions.py', 'herdr-prompt.sh') {
    Confirm-File "$tools\$file" (Join-Path $source ([IO.Path]::GetFileName($file)))
}
if ($owner.ownerSessionSha256 -cnotmatch '^[a-f0-9]{64}$' -or $owner.sshTarget -cnotmatch '^[a-zA-Z0-9_][a-zA-Z0-9_.-]*@127\.0\.0\.1$' -or
    ($owner.sshPort -isnot [int] -and $owner.sshPort -isnot [long]) -or $owner.sshPort -lt 1 -or $owner.sshPort -gt 65535 -or
    $owner.herdrPromptSha256 -ne (Get-FileHash -LiteralPath "$tools\herdr-prompt.sh").Hash -or
    $owner.herdrSessionsSha256 -ne (Get-FileHash -LiteralPath "$tools\herdr-sessions.py").Hash) {
    throw 'Review the owner session and Herdr binding. Keep the existing receipts.'
}
$existingDot = if ([IO.File]::Exists($dotPath)) { Read-LocalSettings $dotPath }
$mac = $null
if (!$existingDot) {
    if ($Action -ne 'bind') { Wait-ForSetup 'Enable Dot computer access and connect Gmail in Codex. Run -Action bind.' }
    $address = Read-Host 'Dot email address'
    $pc = Read-Host 'Windows computer name in Dot'
}
if ($Action -eq 'bind' -and !$existingDot.macComputer) {
    $mac = Read-Host 'Mac computer name in Dot (leave empty to defer)'
}
if (!$existingDot -or $mac) {
    if ($existingDot) {
        $address = $existingDot.recipient
        $pc = $existingDot.computer
    }
    $options = @{}
    if ($mac) { $options.MacComputerName = $mac }
    & "$source\bind-dot-mail.ps1" -DotAddress $address -ComputerName $pc @options
}
Confirm-File "$tools\dot-mail.mjs" "$source\dot-mail.mjs"
$dot = Read-LocalSettings $dotPath
if ($dot.ownerSessionSha256 -cne $owner.ownerSessionSha256 -or $dot.gmailSha256 -cnotmatch '^[a-f0-9]{64}$' -or
    $dot.helperSha256 -ne (Get-FileHash -LiteralPath "$tools\dot-mail.mjs").Hash -or
    !$dot.computer -or $dot.recipient -notmatch '^[^@\s]+@(?:[a-z0-9-]+\.)?dotmail\.com$' -or
    ($null -ne $dot.macComputer -and (!$dot.macComputer -or $dot.macComputer -eq $dot.computer))) {
    throw 'Review the Dot mail binding and owner session locally.'
}
$macState = if ($dot.macComputer) { 'configured' } else { 'not bound' }
Write-Output "Local Feishu Dispatch checks passed. Dot first. Windows default. Mac $macState."
Write-Output 'Account access, Only you, approval settings and live delivery remain unverified by this check.'
exit 0

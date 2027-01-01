# Native Windows user deployment. Compatible with Windows PowerShell 5.1.
[CmdletBinding()]
param(
    [Alias('Home')][string]$TargetHome,
    [string]$Source = $PSScriptRoot,
    [string]$Platform,
    [string]$Role,
    [Alias('Profile')][string]$ProfilePreset,
    [string]$Class,
    [string]$Arch,
    [string]$Agents,
    [string]$Bundles,
    [ValidateSet('pi','opencode','dot-mail')][string]$Starter,
    [switch]$WithoutAgents,
    [switch]$SkipPixiCodex,
    [switch]$Incremental,
    [string]$Area,
    [switch]$Plan,
    [switch]$ApplyOnly,
    [switch]$AgentsOnly,
    [switch]$AgentUpdate,
    [string]$ReleaseUpdate,
    [switch]$NoMagpie
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$script:Step = 'selection'
$script:FailureCode = 1

# The stage contract owns the stage identifiers, their common order, and the
# network class of every stage. This adapter keeps the handler of every stage
# it runs; the Bash adapter keeps its own.
$script:StageFactNames = @('source', 'agents', 'full', 'update', 'gateway', 'proxy', 'system', 'login',
    'starter', 'targeted', 'payload', 'area', 'skills')
$script:StageHandlers = [ordered]@{
    'install-managers' = 'Install-Managers'
    'install-starter-runtime' = 'Install-StarterRuntime'
    'prepare-agent-update' = 'Prepare-AgentUpdate'
    'update-agent-common-tools' = 'Update-AgentCommonTools'
    'apply-agent-skills' = 'Import-AgentSkills'
    'deploy-agent-skills' = 'Copy-AgentSkills'
    'refresh-area' = 'Update-DeploymentArea'
    'apply-source' = 'Apply-Source'
    'install-common' = 'Install-Common'
    'install-agents' = 'Install-Agents'
    'install-magpie-cli' = 'Install-MagpieCli'
    'prepare-shell' = 'Prepare-Shell'
}

function Stop-Deployment([string]$Message) { throw $Message }
function Get-Input([string]$Name, [string]$Fallback = '') {
    $value = [Environment]::GetEnvironmentVariable($Name, 'Process')
    if ([string]::IsNullOrEmpty($value)) { return $Fallback }
    return $value
}
function Read-Catalog([string]$RelativePath) {
    foreach ($line in [IO.File]::ReadAllLines((Join-Path $Source $RelativePath))) {
        if ($line.Length -and -not $line.StartsWith('#')) {
            [pscustomobject]@{ columns = [string[]]($line.Split('|')) }
        }
    }
}
function Get-StageContract {
    # The shared stage contract. Both public adapters read the same table, so
    # the Bash and the PowerShell adapter resolve the same ordered stages.
    $rows = @()
    $path = Join-Path $Source 'deployment/stages.tsv'
    if (-not [IO.File]::Exists($path)) { Stop-Deployment 'the stage contract is missing' }
    foreach ($line in [IO.File]::ReadAllLines($path)) {
        if (-not $line -or $line.StartsWith('#')) { continue }
        $fields = $line.Split('|')
        if ($fields.Count -ne 6) { Stop-Deployment "invalid stage contract record (expected 6 columns): $line" }
        $rows += [pscustomobject]@{
            stage = $fields[0]; order = $fields[1]; platforms = $fields[2]
            requires = $fields[3]; network = $fields[4]; reason = $fields[5]
        }
    }
    return $rows
}
function Test-StageContract($Rows) {
    # The contract must be complete and finite before the deployment writes
    # anything: every record names a known stage, platform, fact, and network
    # class with the shared canonical spelling, the order increases, every
    # stage this adapter can run has a handler here, and every handler here is
    # declared as a stage this adapter owns.
    $previousOrder = 0
    $seen = @{}
    # A reader that found no record returns an empty array, which PowerShell
    # unwraps to null. The shared shape keeps the checks below uniform.
    $records = @()
    if ($null -ne $Rows) { $records = @($Rows) }
    if ($records.Count -eq 0) { Stop-Deployment 'the stage contract declares no stage' }
    foreach ($row in $records) {
        if ($row.stage -cnotmatch '^[a-z0-9][a-z0-9.-]*$') {
            Stop-Deployment "invalid stage contract record (stage name): $($row.stage)"
        }
        if ($row.order -cnotmatch '^[1-9][0-9]*$') {
            Stop-Deployment "invalid stage contract record (order '$($row.order)'): $($row.stage)"
        }
        $order = 0
        if (-not [int]::TryParse($row.order, [ref]$order)) {
            Stop-Deployment "invalid stage contract record (order '$($row.order)'): $($row.stage)"
        }
        if ($order -le $previousOrder) {
            Stop-Deployment "invalid stage contract record (the order must increase): $($row.stage)"
        }
        $previousOrder = $order
        if ($seen.ContainsKey($row.stage)) {
            Stop-Deployment "duplicate stage contract record: $($row.stage)"
        }
        $seen[$row.stage] = $true
        if ($row.platforms -cnotin @('all', 'unix', 'windows')) {
            Stop-Deployment "invalid stage contract record (platform '$($row.platforms)'): $($row.stage)"
        }
        if ($row.network -cnotin @('proxy', 'direct', 'local')) {
            Stop-Deployment "invalid stage contract record (network '$($row.network)'): $($row.stage)"
        }
        if (-not $row.reason) { Stop-Deployment "invalid stage contract record (reason): $($row.stage)" }
        if ($row.requires) {
            # The split keeps empty elements, so a trailing, leading, or
            # doubled comma is an unknown fact instead of a silent omission.
            foreach ($fact in $row.requires.Split(',')) {
                if ($fact -cnotin $script:StageFactNames) {
                    Stop-Deployment "invalid stage contract record (an unknown fact '$fact'): $($row.stage)"
                }
            }
        }
        # A stage this adapter can run needs a handler here. A stage another
        # adapter owns stays with that adapter.
        if ($row.platforms -cin @('all', 'windows')) {
            if (-not $script:StageHandlers.Contains($row.stage)) {
                Stop-Deployment "the stage contract names a stage without a Windows handler: $($row.stage)"
            }
        }
    }
    # A handler without a record is a stage this adapter would silently stop
    # running, so the adapter's own set must be covered as well.
    foreach ($name in $script:StageHandlers.Keys) {
        $declared = @($records | Where-Object { $_.stage -ceq $name })
        if ($declared.Count -eq 0) {
            Stop-Deployment "the stage contract omits a stage the Windows adapter runs: $name"
        }
        if ($declared[0].platforms -cnotin @('all', 'windows')) {
            Stop-Deployment "the stage contract does not give the Windows adapter a stage it runs: $name"
        }
    }
}
function Get-StageFacts([bool]$GatewayEnabled) {
    # The facts this run offers. The names are the shared vocabulary; the
    # Bash adapter maps its own mode onto the same names.
    if ($Area -eq 'ego-lite') { return @('area', 'skills') }
    if ($Area) { return 'area' }
    if ($Starter) {
        if ($script:TargetedUpdate) { return @('starter', 'targeted', 'agents') }
        return @('starter', 'agents')
    }
    $facts = @()
    if ($script:TargetedUpdate) { $facts += @('targeted', 'update', 'skills') }
    else {
        $facts += 'source'
        if (-not $WithoutAgents) { $facts += 'payload' }
    }
    if (-not $ApplyOnly -and -not $WithoutAgents) { $facts += 'agents' }
    if (-not $ApplyOnly -and -not $AgentsOnly) { $facts += 'full' }
    if ($GatewayEnabled) { $facts += 'gateway' }
    return $facts
}
function Get-StageSelection($Rows, $Facts) {
    # The stages this run dispatches, in the order the contract declares.
    $selection = @()
    foreach ($row in $Rows) {
        if ($row.platforms -cnotin @('all', 'windows')) { continue }
        $selected = $true
        if ($row.requires) {
            foreach ($fact in $row.requires.Split(',')) {
                if ($fact -cnotin $Facts) { $selected = $false; break }
            }
        }
        if ($selected) { $selection += $row }
    }
    return $selection
}
function Test-StagePlan($Stages, $Facts) {
    # A contract row can stay valid and still be filtered out by facts this
    # run does not offer. The resolved plan keeps the stages the selected mode
    # depends on, while every other stage stays customizable through its own
    # required facts. The check runs before anything is written, so a filtered
    # mandatory stage stops the deployment instead of letting it claim
    # success without that stage.
    $planned = @()
    if ($null -ne $Stages) { $planned = @($Stages) }
    $offered = @()
    if ($null -ne $Facts) { $offered = @($Facts) }
    $required = @('install-managers')
    if (-not $script:ReleaseUpdateScope) {
        if ($Area) { $required += 'refresh-area' }
        elseif ($Starter) {
            $required += 'install-starter-runtime'
            if ($script:TargetedUpdate) { $required += 'prepare-agent-update' }
        }
        elseif ($script:TargetedUpdate) {
            $required += @('prepare-agent-update', 'update-agent-common-tools')
        } else { $required += 'apply-source' }
        if ($offered -ccontains 'skills') { $required += @('apply-agent-skills', 'deploy-agent-skills') }
        if ($offered -ccontains 'agents') { $required += 'install-agents' }
    }
    foreach ($stage in $required) {
        if ($stage -cnotin $planned) {
            Stop-Deployment "the stage contract filters out a stage this run requires: $stage"
        }
    }
}
function Get-AgentCatalog {
    # The per-agent provider catalog is the only source of agent installation
    # data. The POSIX adapter reads the same records.
    $rows = @()
    foreach ($line in [IO.File]::ReadAllLines((Join-Path $Source 'deployment/agents/providers.tsv'))) {
        if (-not $line -or $line.StartsWith('#')) { continue }
        $fields = $line.Split('|')
        $rows += [pscustomobject]@{
            record = $line
            agent = $fields[0]; provider = $fields[1]; package = $fields[2]; packageKind = $fields[3]
            version = $fields[4]; policy = $fields[5]; commands = $fields[6]; platforms = $fields[7]
            order = [int]$fields[8]; selection = $fields[9]; herdr = $fields[10]
            minimumNode = $fields[11]; trusted = $fields[12]
            lock = $fields[13]; diagnostic = $fields[14]; enabled = $fields[15]
        }
    }
    return $rows
}
function Get-HerdrKinds {
    $kinds = @()
    foreach ($line in [IO.File]::ReadAllLines((Join-Path $Source 'deployment/agents/herdr-kinds.tsv'))) {
        if ($line -and -not $line.StartsWith('#')) { $kinds += $line }
    }
    return $kinds
}
function Test-AgentPlatform([string]$Platforms) {
    foreach ($item in $Platforms.Split(',')) {
        if ($item -eq 'all' -or $item -eq 'windows') { return $true }
    }
    return $false
}
function Select-AgentRecords {
    # The records of one agent that can serve the platform, in chain order.
    param($Catalog, [string]$Agent)
    $viable = @($Catalog | Where-Object { $_.agent -eq $Agent -and (Test-AgentPlatform $_.platforms) })
    return @($viable | Sort-Object order)
}
function Set-AgentProviderFields($Entry, $Record) {
    # The provider-specific fields of one catalog record. The record's
    # provider decides which fields exist, so an installer-owned record never
    # carries a deployment-owned lock and a deployment-owned record never
    # carries a package kind.
    switch ($Record.provider) {
        'homebrew' {
            $Entry['package'] = $Record.package
            $Entry['packageKind'] = $Record.packageKind
            $Entry['manager'] = 'homebrew'
        }
        'bun' {
            $Entry['package'] = $Record.package
            $Entry['manager'] = 'bun'
            $Entry['minimumNode'] = $Record.minimumNode
            $Entry['lock'] = $Record.lock
        }
        'native' {
            $Entry['package'] = $null
            $Entry['manager'] = 'native'
            $Entry['manifest'] = $Record.lock
        }
    }
}
function Test-AgentCatalog {
    # An invalid record stops the deployment before it creates any state or
    # file, and the message names the offending record.
    $catalog = @(Get-AgentCatalog)
    if ($Starter) {
        $catalog = @($catalog | Where-Object { $_.agent -eq $script:Deployment.starter })
        if ($script:Deployment.transportEntry) {
            $windows = @(Select-AgentRecords $catalog $script:Deployment.starter)
            if ($windows.Count -ne 1 -or $windows[0].provider -ne 'bun' -or $windows[0].package -cne '@openai/codex') {
                Stop-Deployment 'Dot mail requires the Windows Bun provider for @openai/codex'
            }
        }
    }
    $kinds = @(Get-HerdrKinds)
    $seen = @{}
    foreach ($row in $catalog) {
        $label = "$($row.agent)/$($row.provider)"
        if ($row.provider -notin @('bun', 'native', 'homebrew')) {
            Stop-Deployment "invalid agent provider catalog record (unknown provider '$($row.provider)'): $label"
        }
        if ($row.policy -notin @('exact', 'floor')) {
            Stop-Deployment "invalid agent provider catalog record (unknown version policy '$($row.policy)'): $label"
        }
        foreach ($platform in $row.platforms.Split(',')) {
            if ($platform -notin @('all', 'unix', 'windows', 'linux', 'macos', 'wsl')) {
                Stop-Deployment "invalid agent provider catalog record (unsupported platform '$platform'): $label"
            }
        }
        if ($row.order -lt 1) { Stop-Deployment "invalid agent provider catalog record (order starts at 1): $label" }
        if ($row.selection -notin @('selectable', 'always')) {
            Stop-Deployment "invalid agent provider catalog record (unknown selection '$($row.selection)'): $label"
        }
        if ($row.enabled -notin @('yes', 'no')) {
            Stop-Deployment "invalid agent provider catalog record (unknown enabled switch '$($row.enabled)'): $label"
        }
        if (-not $row.commands -or $row.commands.StartsWith(',') -or $row.commands.EndsWith(',')) {
            Stop-Deployment "invalid agent provider catalog record (commands): $label"
        }
        if (-not $row.version) { Stop-Deployment "invalid agent provider catalog record (version): $label" }
        if ($row.herdr -ne '-' -and $row.herdr -notin $kinds) {
            Stop-Deployment "invalid agent provider catalog record (unknown Herdr kind '$($row.herdr)'): $label"
        }
        if ($seen.ContainsKey($label)) { Stop-Deployment "duplicate agent provider catalog record: $label" }
        $seen[$label] = $true
        if ($row.provider -eq 'bun') {
            if (-not $row.package) { Stop-Deployment "invalid agent provider catalog record (missing package): $label" }
            if ($row.packageKind -ne '-') {
                Stop-Deployment "invalid agent provider catalog record (a Bun record has no package kind): $label"
            }
            if ($row.policy -ne 'exact') {
                Stop-Deployment "invalid agent provider catalog record (a deployment-owned provider keeps an exact pin): $label"
            }
            if (-not [IO.File]::Exists((Join-Path $Source $row.lock))) {
                Stop-Deployment "missing supported Bun lock for $($row.agent): $($row.lock)"
            }
        }
        if ($row.provider -eq 'native') {
            if (-not $row.package) { Stop-Deployment "invalid agent provider catalog record (missing native release): $label" }
            if ($row.packageKind -ne '-') {
                Stop-Deployment "invalid agent provider catalog record (a native record has no package kind): $label"
            }
            if ($row.policy -ne 'exact') {
                Stop-Deployment "invalid agent provider catalog record (a deployment-owned provider keeps an exact pin): $label"
            }
            if (-not $row.lock.StartsWith('https://')) {
                Stop-Deployment "invalid agent provider catalog record (native release manifest must use HTTPS): $label"
            }
        }
        if ($row.provider -eq 'homebrew') {
            if (-not $row.package) { Stop-Deployment "invalid agent provider catalog record (missing Homebrew package): $label" }
            if ($row.packageKind -notin @('formula', 'cask')) {
                Stop-Deployment "invalid agent provider catalog record (unknown Homebrew package kind '$($row.packageKind)'): $label"
            }
            if ($row.policy -ne 'floor') {
                Stop-Deployment "invalid agent provider catalog record (an installer-owned provider carries a floor): $label"
            }
        }
    }
    foreach ($agent in @($catalog | ForEach-Object { $_.agent } | Select-Object -Unique)) {
        $records = @($catalog | Where-Object { $_.agent -eq $agent })
        if (@($records | ForEach-Object { $_.herdr } | Select-Object -Unique).Count -ne 1) {
            Stop-Deployment "agent provider catalog records disagree on the Herdr kind of $agent"
        }
        if (@($records | ForEach-Object { $_.selection } | Select-Object -Unique).Count -ne 1) {
            Stop-Deployment "agent provider catalog records disagree on the selection of $agent"
        }
        if (@($records | ForEach-Object { $_.enabled } | Select-Object -Unique).Count -ne 1) {
            Stop-Deployment "agent provider catalog records disagree on the enabled switch of $agent"
        }
        $viable = @(Select-AgentRecords $catalog $agent)
        if ($viable.Count -eq 0) { Stop-Deployment "agent $agent has no provider that can serve windows" }
        if (@($viable | ForEach-Object { $_.order } | Select-Object -Unique).Count -ne $viable.Count) {
            Stop-Deployment "agent provider catalog records share an order for $agent"
        }
        if (@($records | Where-Object { $_.provider -in @('bun', 'native') }).Count -ne 1) {
            Stop-Deployment "agent $agent must declare exactly one deployment-owned provider"
        }
    }
}
function Read-IncrementalSelection {
    # Generated Chezmoi data also contains device secrets. Read only the
    # bootstrap selectors, before managers or a TOML runtime are available.
    $config = Join-Path $TargetHome '.config/chezmoi/chezmoi.toml'
    Assert-SafePath $config
    if (-not [IO.File]::Exists($config)) { Stop-Deployment 'Incremental requires a previous bootstrap in TargetHome' }
    $data = @{}
    $inData = $false
    foreach ($line in [IO.File]::ReadLines($config)) {
        if ($line -match '^\s*\[') { $inData = $line -cmatch '^\s*\[data\]\s*$'; continue }
        if (-not $inData -or $line -cnotmatch '^\s*(platform|role|arch|mirror|bundles|t9kJobs|agentSelection|withoutAgents|magpieEnabled|skipPixiCodex)\s*=\s*(.*?)\s*$') { continue }
        $key = $Matches[1]; $value = $Matches[2]
        if ($data.ContainsKey($key)) { Stop-Deployment "duplicate saved selector: $key" }
        if ($key -eq 'bundles' -and $value -cmatch '^\[\s*(?:"[a-z-]+"(?:\s*,\s*"[a-z-]+")*)?\s*\]$') {
            $data[$key] = $value -replace '[\[\]"\s]', ''
        } elseif ($key -in @('t9kJobs','withoutAgents','magpieEnabled','skipPixiCodex') -and $value -cin @('true','false')) {
            $data[$key] = ($value -eq 'true')
        } elseif ($key -in @('platform','role','arch','mirror','agentSelection') -and $value -cmatch '^"([a-z0-9_-]+(?:,[a-z0-9_-]+)*)"$') {
            $data[$key] = $Matches[1]
        } else { Stop-Deployment "invalid saved selector: $key" }
    }
    if ($data['platform'] -cne 'windows' -or $data['arch'] -cne 'x86_64' -or $data['role'] -cnotin @('workstation', 'remote-compute') -or
        $data['mirror'] -cnotin @('tuna', 'upstream') -or -not $data.ContainsKey('bundles') -or $data['t9kJobs'] -ne $false) {
        Stop-Deployment 'Incremental requires valid Windows x86_64 deployment data'
    }
    if (-not $data.ContainsKey('agentSelection')) { $data.agentSelection = 'all' }
    if (-not $data.ContainsKey('withoutAgents')) { $data.withoutAgents = $false }
    if (-not $data.ContainsKey('skipPixiCodex')) { $data.skipPixiCodex = $false }
    if (-not $data.ContainsKey('magpieEnabled')) { $data.magpieEnabled = $false }
    $data.profile = "windows-$($data.role)"
    return $data
}
function Get-Selection {
    if ($Incremental) { return Read-IncrementalSelection }
    $selectedPlatform = Get-Input 'DOTFILES_PLATFORM' 'windows'
    $selectedRole = Get-Input 'DOTFILES_ROLE' 'workstation'
    $preset = Get-Input 'DOTFILES_PROFILE'
    $legacy = Get-Input 'DOTFILES_CLASS'
    if ($legacy) {
        if ($legacy -ne 'win') { Stop-Deployment 'native PowerShell accepts the legacy win class only' }
        $selectedPlatform = 'windows'; $selectedRole = 'workstation'
    }
    if ($preset) {
        if ($preset -notmatch '^windows-(workstation|remote-compute)$') { Stop-Deployment 'native PowerShell requires a windows profile' }
        $selectedRole = $preset.Substring(8)
    }
    # Component environment selections override environment presets.
    $selectedPlatform = Get-Input 'DOTFILES_PLATFORM' $selectedPlatform
    $selectedRole = Get-Input 'DOTFILES_ROLE' $selectedRole
    if ($Class) {
        if ($Class -ne 'win') { Stop-Deployment 'native PowerShell accepts the legacy win class only' }
        $selectedPlatform = 'windows'; $selectedRole = 'workstation'
    }
    if ($ProfilePreset) {
        if ($ProfilePreset -notmatch '^windows-(workstation|remote-compute)$') { Stop-Deployment 'native PowerShell requires a windows profile' }
        if ($Class -and $ProfilePreset -ne 'windows-workstation') { Stop-Deployment 'conflicting profile and class selections' }
        $selectedPlatform = 'windows'; $selectedRole = $ProfilePreset.Substring(8)
    }
    if (($Class -or $ProfilePreset) -and (($Role -and $Role -ne $selectedRole) -or ($Platform -and $Platform -ne $selectedPlatform))) {
        Stop-Deployment 'conflicting platform/role and profile/class selections'
    }
    if ($Platform) { $selectedPlatform = $Platform }
    if ($Role) { $selectedRole = $Role }
    if ($selectedPlatform -ne 'windows') { Stop-Deployment 'use bootstrap.sh for Linux, macOS or WSL' }
    if ($selectedRole -notin @('workstation', 'remote-compute')) { Stop-Deployment 'invalid role; choose workstation or remote-compute' }
    $architecture = Get-Input 'DOTFILES_ARCH' (Get-Input 'PROCESSOR_ARCHITEW6432' (Get-Input 'PROCESSOR_ARCHITECTURE' 'x86_64'))
    if ($Arch) { $architecture = $Arch }
    if ($architecture -in @('ARM64', 'arm64', 'aarch64')) { Stop-Deployment 'Windows ARM is outside the supported architecture matrix' }
    if ($architecture -notin @('AMD64', 'amd64', 'x86_64')) { Stop-Deployment 'unsupported architecture; native Windows requires x86_64' }
    $mirror = Get-Input 'DOTFILES_MIRROR' 'tuna'
    if ($mirror -notin @('tuna', 'upstream')) { Stop-Deployment 'invalid DOTFILES_MIRROR; use tuna or upstream' }
    return [ordered]@{ platform = 'windows'; role = $selectedRole; arch = 'x86_64'; profile = "windows-$selectedRole"; mirror = $mirror }
}
function Get-Agents([string]$selection) {
    $catalog = @(Get-AgentCatalog | Where-Object {
            ($_.selection -eq 'selectable' -or ($AgentUpdate -and $selection -ne 'all')) -and
            ($selection -ne 'all' -or $_.enabled -eq 'yes')
        } | ForEach-Object { [string]$_.agent } | Select-Object -Unique)
    if ($selection -eq 'all') { return $catalog }
    if ($selection -eq 'none') { return @() }
    if (-not $selection -or $selection -match '(^,|,$|,,)') { Stop-Deployment 'invalid agent selection' }
    $aliases = @{ 'kimi-code' = 'kimi'; 'claude-code' = 'claude'; 'minimax-code' = 'minimax' }
    $requested = @()
    foreach ($name in $selection.Split(',')) {
        $canonical = if ($aliases.ContainsKey($name)) { $aliases[$name] } else { $name }
        if ($canonical -notin $catalog) { Stop-Deployment "unknown agent; choose $($catalog -join ', ')" }
        if ($canonical -notin $requested) { $requested += $canonical }
    }
    return @($catalog | Where-Object { $_ -in $requested })
}
function Get-Bundles([string]$selection) {
    if ($selection -eq 'none') { return @() }
    if (-not $selection -or $selection -match '(^,|,$|,,)') { Stop-Deployment 'invalid bundle selection' }
    $requested = @($selection.Split(','))
    $selected = @()
    foreach ($row in (Read-Catalog 'deployment/bundles.tsv')) {
        if ($row.columns[0] -in $requested) {
            if ('windows-x86_64' -notin $row.columns[1].Split(',')) { Stop-Deployment "unsupported bundle '$($row.columns[0])' for windows-x86_64" }
            $selected += $row.columns[0]
        }
    }
    foreach ($name in $requested) { if ($name -notin $selected) { Stop-Deployment 'unknown bundle' } }
    return $selected
}
function Get-MagpieSelection {
    # The pinned Magpie CLI is installed by default in a full Windows
    # deployment. The switch is the explicit opt-out for one run and the
    # environment selector is the device-wide one. The restricted modes apply
    # files and install agents without the CLI, and they say why.
    $selector = Get-Input 'DOTFILES_MAGPIE' 'true'
    $enabled = $true
    $reason = ''
    if ($Starter -or $WithoutAgents -or $Area -or ($Incremental -and -not $selection.magpieEnabled)) {
        $enabled = $false; $reason = 'this deployment does not select Magpie'
    }
    elseif ($selector -eq 'false' -or $NoMagpie) { $enabled = $false; $reason = 'the Magpie step is disabled' }
    elseif ($ApplyOnly) { $enabled = $false; $reason = 'apply-only applies files without the Magpie CLI' }
    elseif ($AgentsOnly) { $enabled = $false; $reason = 'agents-only installs agents without the Magpie CLI' }
    elseif ($script:ReleaseUpdateScope) { $enabled = $false; $reason = 'a release update selects only the named manager components' }
    return [ordered]@{ enabled = $enabled; reason = $reason }
}
function Get-Packages {
    foreach ($row in (Read-Catalog 'deployment/common-tools.tsv')) {
        if ($Starter -and $row.columns[0] -ne 'nodejs') { continue }
        if (($WithoutAgents -or $SkipPixiCodex) -and $row.columns[0] -eq 'codex') { continue }
        if ($WithoutAgents -and $row.columns.Count -gt 7 -and $row.columns[7] -eq 'yes') { continue }
        if ($row.columns.Count -gt 6 -and $row.columns[6]) {
            $commonEnabled = [string]$row.columns[6]
            if ($commonEnabled -notin @('yes', 'no')) { Stop-Deployment "invalid common catalog enabled switch '$commonEnabled'" }
            if ($commonEnabled -eq 'no') { continue }
        }
        $targets = [string]$row.columns[3]
        if ($targets -ne 'all' -and $targets.Split(',') -notcontains 'windows') { continue }
        if ($row.columns.Count -gt 5 -and $row.columns[5] -and $row.columns[5] -notin $selectedBundles) { continue }
        $dependencies = [ordered]@{}; $exposed = [ordered]@{}
        foreach ($specification in $row.columns[1].Split(',')) { $parts = $specification.Split(@('=='), [StringSplitOptions]::None); $dependencies[$parts[0]] = '==' + $parts[1] }
        foreach ($mapping in $row.columns[2].Split(',')) { $parts = $mapping.Split('='); $exposed[$parts[0]] = $parts[1] }
        [ordered]@{ environment = $row.columns[0]; dependencies = $dependencies; exposed = $exposed }
    }
}
function Get-BundlePackages {
    foreach ($row in (Read-Catalog 'deployment/bundle-tools.tsv')) {
        if ($row.columns[0] -notin $selectedBundles -or ($row.columns[5] -ne 'all' -and 'windows' -notin $row.columns[5].Split(','))) { continue }
        $dependencies = [ordered]@{}; $exposed = [ordered]@{}
        foreach ($specification in $row.columns[2].Split(',')) { $parts = $specification.Split(@('=='), [StringSplitOptions]::None); $dependencies[$parts[0]] = '==' + $parts[1] }
        foreach ($mapping in $row.columns[3].Split(',')) { $parts = $mapping.Split('='); $exposed[$parts[0]] = $parts[1] }
        [ordered]@{ bundle = $row.columns[0]; environment = $row.columns[1]; dependencies = $dependencies; exposed = $exposed; channels = @($row.columns[4].Split(',')) }
    }
}

$script:EntryParameters = $PSBoundParameters
$previousSelectors = @{}
try {
    if ($AgentUpdate) { $AgentsOnly = $true }
    if ($ApplyOnly -and $AgentsOnly) { Stop-Deployment 'ApplyOnly and AgentsOnly are mutually exclusive' }
    if ($Starter) {
        $Starter = $Starter.ToLowerInvariant()
        if ($Incremental -or $WithoutAgents -or $SkipPixiCodex -or $ApplyOnly -or $AgentsOnly -or $ReleaseUpdate -or
            $PSBoundParameters.ContainsKey('Agents') -or $PSBoundParameters.ContainsKey('Bundles')) {
            Stop-Deployment 'Starter cannot be combined with other deployment modes, Agents or Bundles'
        }
    }
    if ($WithoutAgents -and ($AgentsOnly -or $ReleaseUpdate -or $PSBoundParameters.ContainsKey('Agents'))) {
        Stop-Deployment 'WithoutAgents cannot be combined with Agents, AgentsOnly, AgentUpdate or ReleaseUpdate'
    }
    if ($SkipPixiCodex -and ($AgentsOnly -or $ReleaseUpdate)) {
        Stop-Deployment 'SkipPixiCodex cannot be combined with agent or release updates'
    }
    if ($Incremental) {
        foreach ($option in @('ProfilePreset', 'Class', 'Platform', 'Role', 'Arch', 'Bundles', 'ReleaseUpdate')) {
            if ($PSBoundParameters.ContainsKey($option)) { Stop-Deployment "Incremental cannot be combined with $option" }
        }
        if ($AgentsOnly) { Stop-Deployment 'Incremental cannot be combined with AgentsOnly or AgentUpdate' }
    }
    if ($PSBoundParameters.ContainsKey('Area')) {
        if ($Area -ceq 'ego-lite') {
            if ($Starter -or $WithoutAgents -or $AgentsOnly -or $SkipPixiCodex -or $PSBoundParameters.ContainsKey('ReleaseUpdate') -or
                $PSBoundParameters.ContainsKey('Bundles') -or $PSBoundParameters.ContainsKey('Agents')) {
                Stop-Deployment 'Area ego-lite cannot be combined with Starter, WithoutAgents, SkipPixiCodex, agent or release updates, Bundles or Agents'
            }
        } elseif (-not $Area -or -not $Incremental -or $PSBoundParameters.ContainsKey('Agents')) {
            Stop-Deployment 'Area requires Incremental and one configuration name without an agent selection'
        }
        $ApplyOnly = $true
    }
    if (-not $TargetHome) { $TargetHome = Get-Input 'USERPROFILE' (Get-Input 'HOME') }
    if (-not $TargetHome -or -not [IO.Path]::IsPathRooted($TargetHome)) { Stop-Deployment 'TargetHome must be an absolute path' }
    $TargetHome = [IO.Path]::GetFullPath($TargetHome).TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar)
    if ([string]::IsNullOrWhiteSpace($Source)) {
        $Source = $PSScriptRoot
        if ([string]::IsNullOrWhiteSpace($Source) -and $PSCommandPath) {
            $Source = Split-Path -Parent $PSCommandPath
        }
    }
    if ([string]::IsNullOrWhiteSpace($Source)) { Stop-Deployment 'Source must identify the dotfiles working tree' }
    $Source = [IO.Path]::GetFullPath($Source)
    if (-not [IO.File]::Exists((Join-Path $Source '.chezmoi.toml.tmpl'))) { Stop-Deployment 'Source must be the dotfiles working tree' }
    # The native adapter owns the Magpie release pin, so its reader is
    # available before the plan reports it.
    . (Join-Path $Source 'deployment/windows-releases.ps1')
    . (Join-Path $Source 'deployment/windows.ps1')
    if (-not $TargetHome -or $TargetHome -eq [IO.Path]::GetPathRoot($TargetHome).TrimEnd([IO.Path]::DirectorySeparatorChar) -or $TargetHome -eq $Source) { Stop-Deployment 'TargetHome cannot be the filesystem root or Source' }
    if ($Incremental) {
        Assert-ReleaseHome $TargetHome
        Assert-SafePath (Join-Path $TargetHome '.config/chezmoi/chezmoistate.boltdb')
    }
    $selection = Get-Selection
    if ($Incremental -and $selection.withoutAgents -and -not $PSBoundParameters.ContainsKey('Agents')) { $WithoutAgents = $true }
    if ($Incremental -and $selection.skipPixiCodex) { $SkipPixiCodex = $true }
    if ($Area -eq 'ego-lite' -and ($selection.role -ne 'workstation' -or $WithoutAgents)) {
        Stop-Deployment 'Area ego-lite requires a Windows workstation with agents enabled'
    }
    $script:Deployment.starter = $Starter
    if ($Starter -eq 'dot-mail') {
        $script:Deployment.starter = 'codex'
        $script:Deployment.transportEntry = 'node_modules/@openai/codex/bin/codex.js'
    }
    $script:Deployment.withoutAgents = [bool]$WithoutAgents
    $script:Deployment.skipPixiCodex = [bool]$SkipPixiCodex
    $script:Deployment.incremental = [bool]$Incremental
    if ($Area) {
        $rows = @(Read-Catalog 'deployment/areas.tsv' | Where-Object { $_.columns[0] -ceq $Area })
        if ($rows.Count -ne 1 -or $rows[0].columns.Count -ne 3) { Stop-Deployment 'unknown or invalid deployment area' }
        $script:Deployment.area = $Area
        foreach ($relative in $rows[0].columns[1].Split(' ')) {
            Assert-Relative $relative
            if ($relative -ceq '.local/bin/dotfiles-ego-lite') { $relative += '.cmd' }
            $path = Join-Path $TargetHome $relative
            Assert-SafePath $path
            $script:Deployment.paths += $path
        }
        if ($rows[0].columns[2]) { $script:Deployment.policies = $rows[0].columns[2].Split(' ') }
    }
    if ($Starter) { $script:Deployment.runtime = Get-StarterRuntime }
    $mirrorDefaults = Get-MirrorEnvironment $selection.mirror
    # The release policy is finite data. It is validated before the plan is
    # printed or anything is written, and the explicit update scope is
    # resolved here so an invalid request leaves no state.
    $releaseRows = Read-ReleasePolicy (Join-Path $Source 'deployment/releases.tsv')
    Assert-ManagedReleaseTarget $releaseRows
    # Historical adoption evidence is finite data too, and it is validated
    # before the plan prints so a malformed table never reaches an apply.
    $null = Read-ReleaseAdoption (Join-Path $Source $script:ReleaseAdoptionCatalog)
    $script:ReleaseUpdateScope = ''
    if ($script:EntryParameters.ContainsKey('ReleaseUpdate')) {
        $requested = [string]$ReleaseUpdate
        if (-not $requested) { Stop-Deployment 'ReleaseUpdate requires a component list' }
        if ($requested -ceq 'all') {
            $script:ReleaseUpdateScope = 'all'
        } else {
            if ($requested -cnotmatch '^[a-z0-9-]+(,[a-z0-9-]+)*$') {
                Stop-Deployment "invalid ReleaseUpdate list: $requested"
            }
            foreach ($name in $requested.Split(',')) {
                if (-not (Test-ManagedReleaseComponent $name)) {
                    Stop-Deployment "unknown release component in ReleaseUpdate: $name"
                }
            }
            $script:ReleaseUpdateScope = $requested
        }
        if ($ApplyOnly) { Stop-Deployment 'ReleaseUpdate requires a run that installs managers (drop ApplyOnly)' }
        if ($AgentsOnly) { Stop-Deployment 'ReleaseUpdate cannot be combined with AgentsOnly or AgentUpdate' }
    }
    $releaseOnly = [bool]$script:ReleaseUpdateScope
    # A manager-scoped update selects only its components. The optional
    # catalogs belong to stages this run does not dispatch, so they are read
    # only when those stages are selected: an unrelated missing or malformed
    # catalog cannot fail a manager update, and the plan cannot advertise
    # work the run does not do.
    $includeAgents = -not ($releaseOnly -or $WithoutAgents -or $Area)
    if ($includeAgents) { Test-AgentCatalog }
    $magpie = Get-MagpieSelection
    # An opted-out or restricted run never installs the CLI, so it must not
    # need the release catalog either. A full run still reads the one pin the
    # native adapter owns.
    $magpiePin = $null
    if ($magpie.enabled) { $magpiePin = Get-MagpiePin }
    $selectedAgents = @()
    $agentSelection = 'none'
    if ($includeAgents -and -not $script:Deployment.transportEntry) {
        $agentSelection = if ($Starter) { $Starter } elseif ($PSBoundParameters.ContainsKey('Agents')) { $Agents }
                          elseif ($Incremental) { $selection.agentSelection } else { Get-Input 'DOTFILES_AGENTS' 'all' }
        $selectedAgents = @(Get-Agents $agentSelection)
        $agentSelection = if ($agentSelection -in @('all','none')) { $agentSelection.ToLowerInvariant() } else { $selectedAgents -join ',' }
        if (($AgentUpdate -or $Starter) -and $selectedAgents.Count -gt 0) {
            $script:TargetedUpdate = $true
            $script:TargetedPolicies = @(Read-Catalog 'deployment/client-settings/agent-policies.tsv' |
                Where-Object { $_.columns[0] -in $selectedAgents } |
                ForEach-Object { $_.columns[1].Split(' ') })
            if ($Starter -and -not $script:TargetedPolicies.Count) { Stop-Deployment "missing starter settings for $Starter" }
        }
    }
    $selectedBundles = @(); $packages = @(); $bundlePackages = @()
    if (-not $releaseOnly) {
        if (-not $Starter) {
            $bundleSelection = if ($PSBoundParameters.ContainsKey('Bundles')) { $Bundles }
                               elseif ($Incremental) { if ($selection.bundles) { $selection.bundles } else { 'none' } }
                               elseif ($Area -eq 'ego-lite') { 'none' }
                               else { Get-Input 'DOTFILES_BUNDLES' 'none' }
            $selectedBundles = @(Get-Bundles $bundleSelection)
            if (-not $Area) { $bundlePackages = @(Get-BundlePackages) }
        }
        if (-not $Area -and (-not $Starter -or $script:Deployment.runtime.needNode)) { $packages = @(Get-Packages) }
    }
    $exceptions = @()
    if (-not $releaseOnly -and -not $Area) {
        $rawExceptions = @([IO.File]::ReadAllText((Join-Path $Source 'deployment/windows-assets.json')) | ConvertFrom-Json)
        $exceptionRecords = New-Object System.Collections.ArrayList
        $pendingAssetRecords = New-Object System.Collections.Stack
        $pendingAssetRecords.Push($rawExceptions)
        while ($pendingAssetRecords.Count -gt 0) {
            $candidate = $pendingAssetRecords.Pop()
            if ($candidate -is [Array]) {
                foreach ($item in $candidate) { $pendingAssetRecords.Push($item) }
            } else { [void]$exceptionRecords.Add($candidate) }
        }
        $exceptions = @($exceptionRecords.ToArray())
        if ($Starter) {
            $exceptions = @($exceptions | Where-Object {
                ($_.name -eq 'bun' -and (-not $Plan -or $script:Deployment.runtime.needBun)) -or
                ($_.name -eq 'git-bash' -and $script:Deployment.runtime.needBash)
            })
            foreach ($asset in $exceptions) {
                if ($asset.name -eq 'bun') { $asset.target = '.local/share/dotfiles/starter/bin/bun.exe' }
            }
        }
    }
    $roots = [ordered]@{
        config = Join-Path $TargetHome '.config'; data = Join-Path $TargetHome '.local/share'
        state = Join-Path $TargetHome '.local/state'; cache = Join-Path $TargetHome '.cache'
        pixi = Join-Path $TargetHome '.pixi'; bun = Join-Path $TargetHome '.bun'
        cargo = Join-Path $TargetHome '.cargo'; rustup = Join-Path $TargetHome '.rustup'
        appData = Join-Path $TargetHome 'AppData/Roaming'; localAppData = Join-Path $TargetHome 'AppData/Local'
    }
    $agentPackages = @(); $tools = @('pixi', 'chezmoi', 'rustup', 'bun', 'bunx', 'atuin', 'hx', 'jq', 'bash', 'sh')
    if ($Area) { $tools = @('chezmoi') }
    if ($Starter) {
        $tools = @('bun', 'node')
        if ($script:TargetedUpdate) { $tools = @('chezmoi') + $tools }
        if ($script:Deployment.runtime.needNode) { $tools += 'pixi' }
        if ($Starter -eq 'pi') { $tools += 'bash' }
    }
    foreach ($package in $packages) { $tools += @($package.exposed.Keys) }
    foreach ($package in $bundlePackages) { $tools += @($package.exposed.Keys) }
    $agentCatalog = @()
    if ($includeAgents) { $agentCatalog = @(Get-AgentCatalog) }
    foreach ($agent in @($agentCatalog | ForEach-Object { $_.agent } | Select-Object -Unique)) {
        $records = @($agentCatalog | Where-Object { $_.agent -eq $agent })
        if (-not (Test-AgentSelected $records[0])) { continue }
        $viable = @(Select-AgentRecords $agentCatalog $agent)
        if ($viable.Count -eq 0) { continue }
        $row = $viable[0]
        $ownedRecords = @($records | Where-Object { $_.provider -in @('bun', 'native') })
        $owned = $ownedRecords[0]
        $entry = [ordered]@{
            name = $agent; provider = $row.provider; policy = $row.policy; version = $row.version
            commands = @($row.commands.Split(',')); herdr = $(if ($row.herdr -eq '-') { $null } else { $row.herdr })
        }
        if ($script:Deployment.transportEntry) {
            $entry.commands = @()
            $entry.herdr = $null
            $entry['entry'] = ".bun/managed/$agent/$($script:Deployment.transportEntry)"
        } else { $tools += $entry.commands }
        # The entry describes the provider the plan selects. Its own record
        # decides the fields.
        Set-AgentProviderFields $entry $row
        # The deployment-owned fallback of an installer-owned provider stays
        # in its own field; it never mixes into the selected provider.
        if ($row.provider -notin @('bun', 'native')) {
            $fallback = [ordered]@{ provider = $owned.provider }
            Set-AgentProviderFields $fallback $owned
            $entry['fallback'] = $fallback
        }
        $agentPackages += $entry
    }
    # The stage contract owns the order and the selection of the stages; this
    # adapter owns the handler of every stage it runs. The resolved plan and
    # its required stages are checked before the plan is printed and before
    # the first write.
    $stageContract = Get-StageContract
    Test-StageContract $stageContract
    $stageFacts = @(Get-StageFacts $magpie.enabled)
    $steps = [ordered]@{}
    if ($script:ReleaseUpdateScope) {
        # An explicit release update runs only the manager stage. It never
        # revisits source, skills, agent installs, or shell preparation.
        $steps['install-managers'] = $script:StageHandlers['install-managers']
    } else {
        foreach ($row in (Get-StageSelection $stageContract $stageFacts)) {
            $steps[$row.stage] = $script:StageHandlers[$row.stage]
        }
    }
    Test-StagePlan @($steps.Keys) $stageFacts
    # Keep the legacy summary for restricted modes, which omitted managers
    # even though the bootstrap still resolves Chezmoi there.
    $actions = @($steps.Keys)
    if ($script:ReleaseUpdateScope) {
        $actions = @('install-managers')
    } elseif ($ApplyOnly -and -not $Area) { $actions = @('apply-source') }
    elseif ($AgentsOnly -and -not $script:TargetedUpdate) { $actions = @('apply-source', 'install-agents') }
    if ($Plan) {
        # The plan reports the accepted identity of each migrated component and
        # never resolves a provider. It builds its answer here because a plan
        # is read-only: it must not create the manager lease or any state, and
        # an apply resolves these receipt reads under the lease below.
        #
        # A manager-scoped update reports and reads only the managers it
        # updates, because the handlers it dispatches read only those records.
        # A receipt this run never uses cannot make it fail: a malformed
        # unselected record would otherwise fail the plan while the apply
        # that reads the same file succeeds.
        $plannedComponents = @()
        foreach ($component in $script:ManagedReleaseComponents) {
            if ($script:Deployment.transportEntry -and $component -eq 'chezmoi') { continue }
            if (($Area -or $Starter) -and $component -ne 'chezmoi') {
                if ($Area -or ($component -eq 'pixi' -and -not $script:Deployment.runtime.needNode) -or
                    ($component -eq 'git-bash' -and -not $script:Deployment.runtime.needBash)) { continue }
            }
            if ($script:ReleaseUpdateScope) {
                if (-not (Test-ReleaseUpdateScoped $component $script:ReleaseUpdateScope)) { continue }
            }
            $plannedComponents += $component
        }
        $releaseEntries = @()
        foreach ($component in $plannedComponents) {
            $row = Get-ReleaseRow $releaseRows $component (Get-ReleaseTarget)
            $record = Read-ReleaseRecord $TargetHome $component (Get-ReleaseTarget)
            $accepted = 'latest'
            if ($null -ne $record) { $accepted = $record.version }
            $releaseEntries += [ordered]@{
                component = $component; provider = $row.provider; policy = $row.version
                accepted = $accepted; entry = (Get-ManagedReleaseEntry $component)
            }
        }
        $acceptedReleases = @{}
        foreach ($entry in $releaseEntries) { $acceptedReleases[$entry['component']] = $entry['accepted'] }
        # A scoped release update publishes exactly the commands of its
        # selected components, so that is what its plan lists. An ordinary
        # plan keeps the full managed command set.
        $reportedTools = $tools
        if ($script:ReleaseUpdateScope) {
            $reportedTools = @()
            foreach ($entry in $releaseEntries) {
                $reportedTools += @(Get-ManagedReleaseCommands ([string]$entry['component']))
            }
        }
        $rustupVersion = $null
        foreach ($entry in $exceptions) { if ($entry.name -eq 'rustup') { $rustupVersion = $entry.version } }
        $result = [ordered]@{
            platform = $selection.platform; role = $selection.role; arch = $selection.arch; profile = $selection.profile
            mirror = $selection.mirror
            source = $Source; home = $TargetHome; roots = $roots; agents = $selectedAgents; bundles = $selectedBundles
            tools = @($reportedTools | Select-Object -Unique); packages = $packages; bundlePackages = $bundlePackages; agentPackages = $agentPackages
            actions = $actions; steps = @($steps.Keys); exceptions = $exceptions
            managers = [ordered]@{ pixi = $acceptedReleases['pixi']; chezmoi = $acceptedReleases['chezmoi']; 'git-bash' = $acceptedReleases['git-bash']; rustup = $rustupVersion }
            releases = [ordered]@{
                target = (Get-ReleaseTarget)
                update = $(if ($script:ReleaseUpdateScope) { $script:ReleaseUpdateScope } else { $null })
                components = $releaseEntries
            }
            magpie = [ordered]@{
                cli = $magpie.enabled
                version = $(if ($magpiePin) { $magpiePin.version } else { $null })
                target = $(if ($magpiePin) { $magpiePin.target } else { $null })
                url = $(if ($magpiePin) { $magpiePin.url } else { $null })
                sha256 = $(if ($magpiePin) { $magpiePin.sha256 } else { $null })
                path = '.local/share/dotfiles/magpie/bin/magpie.exe'
                gateway = $false
                gatewayReason = 'the Windows adapter installs the CLI; it does not wire the model gateway, the providers, or the clients'
                reason = $magpie.reason
            }
            settings = [ordered]@{
                mode = 'copy'; primaryShell = 'nu'; secondaryShells = @('git-bash', 'powershell', 'pwsh', 'cmd')
                systemChanges = $false; loginShellChanges = $false
            }
        }
        if ($Area -or $Starter -or $Incremental -or $WithoutAgents -or $SkipPixiCodex) {
            $result['starter'] = $Starter; $result['incremental'] = [bool]$Incremental
            $result['area'] = $Area; $result['withoutAgents'] = [bool]$WithoutAgents
            $result['skipPixiCodex'] = [bool]$SkipPixiCodex
        }
        $result | ConvertTo-Json -Depth 12
        exit 0
    }
    if (-not $ApplyOnly -and [Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) { Stop-Deployment 'native installation requires Windows; Linux planning/rendering is separate evidence' }
    if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -and -not $EntryParameters.ContainsKey('TargetHome')) { Stop-Deployment 'foreign rendering requires an explicitly isolated TargetHome' }
    $script:InitialPath = $env:PATH
    $script:Step = 'validate-state'
    if ($steps.Contains('apply-source')) {
        . (Join-Path $Source 'deployment/windows-starship.ps1')
    }
    if ($script:ReleaseUpdateScope) {
        # A manager-scoped update validates only the manager and receipt paths
        # it can write. Unrelated device state is not this run's guard, so an
        # alias another stage owns cannot block a manager that never touches it.
        Assert-ReleaseUpdateState $script:ReleaseUpdateScope $releaseRows
    } else {
        Assert-OwnedState -MagpieEnabled $magpie.enabled
    }
    # The preflight above only validated paths. The lease now covers every
    # receipt read, recovery, and state write of this apply; the OS handle is
    # released by the finally block and by process exit if the run is killed.
    $script:ReleaseLease = Enter-ReleaseLease $TargetHome
    Set-EnvironmentRoots
    $renderSelectors = @{
        DOTFILES_AGENT_SELECTION = $agentSelection
        DOTFILES_STARTER = [int]($Starter -or $Area -eq 'ego-lite')
        DOTFILES_WITHOUT_AGENTS = [int][bool]$WithoutAgents
        DOTFILES_SKIP_PIXI_CODEX = [int][bool]$SkipPixiCodex
        DOTFILES_MAGPIE_ENABLED = [int][bool]$magpie.enabled
    }
    if ($Area -eq 'ego-lite') { $renderSelectors['DOTFILES_BUNDLES'] = 'desktop' }
    foreach ($name in $renderSelectors.Keys) {
        $previousSelectors[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        [Environment]::SetEnvironmentVariable($name, $renderSelectors[$name], 'Process')
    }
    $script:Step = 'prepare-state'
    Initialize-DeploymentState -ReleaseOnly:([bool]$script:ReleaseUpdateScope)
    foreach ($stepName in $steps.Keys) {
        $script:Step = $stepName
        if ($env:DOTFILES_STEP_TRACE -eq '1') { [Console]::Error.WriteLine("dotfiles: step $stepName started") }
        & ($steps[$stepName])
    }
    if ($script:Deployment.transportEntry) {
        [Console]::Out.WriteLine("dotfiles: installed Dot mail transport at $($agentPackages[0].entry)")
    } elseif ($Starter) {
        $launcher = (Join-Path $TargetHome ".local/bin/$Starter.cmd").Replace("'", "''")
        [Console]::Out.WriteLine("dotfiles: installed and configured $Starter. Launch with & '$launcher'")
    } elseif ($Area) {
        [Console]::Out.WriteLine("dotfiles: refreshed $Area for $($selection.profile) in $TargetHome")
    } elseif ($script:TargetedUpdate) {
        [Console]::Out.WriteLine("dotfiles: reconciled $($selectedAgents -join ' ') and dependencies; skipped shared source and unselected client settings")
    } elseif ($script:ReleaseUpdateScope) {
        [Console]::Out.WriteLine("dotfiles: updated managed releases ($script:ReleaseUpdateScope); skipped unrelated stages")
    } else {
        if (-not $magpie.enabled) { [Console]::Out.WriteLine("dotfiles: magpie: skipped; $($magpie.reason)") }
        [Console]::Out.WriteLine("dotfiles: applied $($selection.profile) to $TargetHome (copy mode)")
    }
} catch {
    [Console]::Error.WriteLine('dotfiles: ' + $_.Exception.Message)
    if ($_.InvocationInfo.ScriptLineNumber) {
        [Console]::Error.WriteLine("dotfiles: source line $($_.InvocationInfo.ScriptLineNumber)")
    }
    [Console]::Error.WriteLine("dotfiles: step $script:Step failed (exit $script:FailureCode)")
    exit $script:FailureCode
} finally {
    foreach ($name in $previousSelectors.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previousSelectors[$name], 'Process')
    }
    if (Get-Variable -Name ReleaseLease -Scope Script -ErrorAction SilentlyContinue) {
        if ($script:ReleaseLease) {
            $script:ReleaseLease.Dispose()
            $script:ReleaseLease = $null
        }
    }
    if (Get-Variable -Name TargetedRenderDirectory -Scope Script -ErrorAction SilentlyContinue) {
        if ($script:TargetedRenderDirectory) {
            Remove-Item -LiteralPath $script:TargetedRenderDirectory -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

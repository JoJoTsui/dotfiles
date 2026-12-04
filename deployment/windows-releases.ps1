# Verified release resolution and the device installation record for the
# native Windows adapter.
#
# This is the cold native seam, not a second engine. It reads the shared
# policy (`deployment/releases.tsv`) for the components the first native
# stage migrates, resolves the provider's stable channel once, verifies the
# publisher's digest, and records the accepted result in the device's
# `.local/state/dotfiles/installations.tsv`. The shared engine owns the full
# decision table after bootstrap; this file carries only the manager stage's
# decision, receipt, and verification so a machine without any managed
# runtime can install its first manager and its PortableGit runtime.
#
# PowerShell 5.1 compatible: no ternary, null-coalescing, or PS7 parameter
# binding. The three network functions and the probe are the only seams that
# touch the outside world, so a fixture can replace them.
#
# An accepted artifact is data until its installed member's digest matches the
# record; only then does the probe run. A device entry at the managed path
# without that proof is preserved and reported, never executed or replaced.

$script:ReleaseTargets = @(
    'linux-x86_64', 'linux-aarch64', 'macos-x86_64', 'macos-aarch64', 'windows-x86_64'
)
$script:ReleaseProviders = @(
    'github-tag', 'github-listing', 'rustup-stable', 'gitforwindows-tag',
    'magpie-signed', 'pixi', 'none'
)
$script:ReleaseEvidenceKinds = @(
    'sha256-sidecar', 'sha256-catalog', 'sha256-file', 'github-listing',
    'ed25519-magpie', 'authenticode', 'pixi', 'none'
)
# The providers a receipt may name: every release provider, plus the
# historical adoption this adapter records. The read and the rewrite apply the
# same grammar, so a plan and an apply cannot disagree about the record.
$script:ReleaseRecordProviders = $script:ReleaseProviders + @('adopted')
# The components the native manager stage resolves from the release policy.
# Everything else stays on its repository pin until the shared engine's
# migration reaches it. PortableGit is a vendor tree rather than a single
# executable: its provider is the official Git for Windows stable tag and its
# evidence is the digest the publisher's release listing binds to the exact
# `.7z.exe` self-extractor.
$script:ManagedReleaseComponents = @('pixi', 'chezmoi', 'git-bash')
# The historical adoption evidence this adapter reads. Consolidating with the
# shared table after 957bdb7 means moving these rows unchanged into the
# six-column `release-adoption.tsv` and changing this one value; the reader
# and the row schema do not change.
$script:ReleaseAdoptionCatalog = 'deployment/windows-adoption.tsv'

# The canonical target of this run. Native Windows supports x86-64 only; the
# matrix is unchanged by this seam.
function Get-ReleaseTarget {
    return 'windows-x86_64'
}

function Test-ManagedReleaseComponent([string]$Component) {
    return ($script:ManagedReleaseComponents -ccontains $Component)
}

# Read the policy as finite data. Every row must carry the exact ten-column
# grammar the shared catalog documents, so a malformed table stops the run
# before the plan is printed or anything is written. Content that only one
# provider uses is validated when this adapter selects that component.
function Read-ReleasePolicy([string]$Path) {
    if (-not [IO.File]::Exists($Path)) { Stop-Deployment 'the release policy is missing' }
    if (Test-ReparsePath $Path) { Stop-Deployment 'the release policy is a symlink or reparse point' }
    $rows = @()
    $seen = @{}
    foreach ($line in [IO.File]::ReadAllLines($Path)) {
        if (-not $line) { continue }
        $line = $line.TrimEnd([char]13)
        if (-not $line -or $line.StartsWith('#')) { continue }
        $fields = $line.Split('|')
        if ($fields.Count -ne 10) {
            Stop-Deployment "invalid release policy record (expected 10 columns): $line"
        }
        $component = $fields[0]
        if ($component -cnotmatch '^[a-z][a-z0-9-]*$') {
            Stop-Deployment "invalid release component: $component"
        }
        if ($script:ReleaseProviders -cnotcontains $fields[1]) {
            Stop-Deployment "invalid release provider for ${component}: $($fields[1])"
        }
        if ($script:ReleaseTargets -cnotcontains $fields[2]) {
            Stop-Deployment "invalid release target for ${component}: $($fields[2])"
        }
        if (-not $fields[3]) { Stop-Deployment "missing release target token for $component/$($fields[2])" }
        if ($fields[4] -cne 'stable') { Stop-Deployment "invalid release channel for ${component}: $($fields[4])" }
        $version = $fields[5]
        if ($version -cne 'latest') {
            if (-not $version.StartsWith('floor:')) {
                Stop-Deployment "invalid release version policy for ${component}: $version"
            }
            if (-not (Test-ReleaseVersionText $version.Substring(6))) {
                Stop-Deployment "invalid release floor for ${component}: $version"
            }
        }
        if ($fields[6] -cne '-') {
            if ($fields[6] -cnotmatch '^https://') {
                Stop-Deployment "release channel URL must use HTTPS for ${component}: $($fields[6])"
            }
        }
        if ($fields[7] -cne '-') {
            if ($fields[7] -cnotmatch '^https://') {
                Stop-Deployment "release asset must use HTTPS for ${component}: $($fields[7])"
            }
            if (-not $fields[7].Contains('{version}')) {
                Stop-Deployment "release asset must name the resolved version for ${component}: $($fields[7])"
            }
        }
        $evidenceKind = ($fields[8] -split ';')[0]
        if ($script:ReleaseEvidenceKinds -cnotcontains $evidenceKind) {
            Stop-Deployment "invalid release evidence for ${component}: $($fields[8])"
        }
        if ($fields[1] -ceq 'none' -and $evidenceKind -cne 'none') {
            Stop-Deployment "a component without a provider cannot claim verified evidence: $component"
        }
        if ($fields[1] -cne 'none' -and $fields[1] -cne 'pixi' -and $evidenceKind -ceq 'none') {
            Stop-Deployment "a native release provider needs verification evidence: $component"
        }
        if (-not $fields[9]) { Stop-Deployment "missing release probe for $component" }
        $key = $fields[0] + '/' + $fields[2]
        if ($seen.ContainsKey($key)) { Stop-Deployment "duplicate release policy target: $key" }
        $seen[$key] = $true
        $rows += [pscustomobject]@{
            component = $fields[0]; provider = $fields[1]; target = $fields[2]
            token = $fields[3]; channel = $fields[4]; version = $fields[5]
            channel_url = $fields[6]; asset = $fields[7]; evidence = $fields[8]
            probe = $fields[9]
        }
    }
    if ($rows.Count -eq 0) { Stop-Deployment 'the release policy declares no component' }
    return ,$rows
}

function Get-ReleaseRow($Rows, [string]$Component, [string]$Target) {
    foreach ($row in @($Rows)) {
        if ($row.component -ceq $Component -and $row.target -ceq $Target) { return $row }
    }
    return $null
}

# One-time historical evidence of a pre-receipt installation. The record is
# the same six-column schema as the shared adoption table after 957bdb7, so a
# row can move between the two tables unchanged. The member digest is the
# installed executable; it is compared before the file is ever run.
function Read-ReleaseAdoption([string]$Path) {
    if (-not [IO.File]::Exists($Path)) { Stop-Deployment 'the Windows release adoption table is missing' }
    if (Test-ReparsePath $Path) { Stop-Deployment 'the Windows release adoption table is a symlink or reparse point' }
    $rows = @{}
    foreach ($line in [IO.File]::ReadAllLines($Path)) {
        if (-not $line) { continue }
        $line = $line.TrimEnd([char]13)
        if (-not $line -or $line.StartsWith('#')) { continue }
        $fields = $line.Split('|')
        if ($fields.Count -ne 6) {
            Stop-Deployment "invalid release adoption record (expected 6 columns): $line"
        }
        $component = $fields[0]
        if ($component -cnotmatch '^[a-z][a-z0-9-]*$') {
            Stop-Deployment "invalid release adoption component: $component"
        }
        if ($script:ReleaseTargets -cnotcontains $fields[1]) {
            Stop-Deployment "invalid release adoption target for ${component}: $($fields[1])"
        }
        # The shared table also holds evidence for components and platforms
        # this adapter does not manage. Their rows are validated only as far
        # as reading the table requires, so the shared owner keeps its own
        # full validation; a Windows-managed row is validated here in full.
        if ($fields[1] -cne 'windows-x86_64' -or -not (Test-ManagedReleaseComponent $component)) { continue }
        if (-not (Test-ReleaseVersionText $fields[2])) {
            Stop-Deployment "invalid release adoption version for ${component}: $($fields[2])"
        }
        if ($fields[3] -cnotmatch '^[0-9a-f]{64}$') {
            Stop-Deployment "invalid release adoption archive digest for ${component}: $($fields[3])"
        }
        if ($fields[4] -cnotmatch '^[0-9a-f]{64}$') {
            Stop-Deployment "invalid release adoption member digest for ${component}: $($fields[4])"
        }
        if (-not $fields[5]) { Stop-Deployment "missing release adoption reason for ${component}: $($fields[1])" }
        $key = $fields[0] + '|' + $fields[1]
        if ($rows.ContainsKey($key)) { Stop-Deployment "duplicate release adoption row: $key" }
        $rows[$key] = [pscustomobject]@{
            component = $fields[0]; target = $fields[1]; version = $fields[2]
            archive = $fields[3]; member = $fields[4]; reason = $fields[5]
        }
    }
    return $rows
}

function Get-ReleaseAdoption($Rows, [string]$Component, [string]$Target) {
    $key = $Component + '|' + $Target
    if ($Rows.ContainsKey($key)) { return $Rows[$key] }
    return $null
}

# The rows this adapter resolves must use an implemented provider and
# evidence on the native target. The policy stays the owner of the target
# token and the asset name; this check refuses a row this seam could not
# verify instead of trusting it. A manager is verified from a digest the
# publisher publishes beside the release; PortableGit is verified from the
# digest its expanded-asset listing binds to the exact self-extractor, which
# is the only digest Git for Windows publishes for that asset.
function Assert-ManagedReleaseTarget($Rows) {
    $target = Get-ReleaseTarget
    foreach ($component in $script:ManagedReleaseComponents) {
        $row = Get-ReleaseRow $Rows $component $target
        if ($null -eq $row) {
            Stop-Deployment "the release policy has no $target row for $component"
        }
        $kind = ($row.evidence -split ';')[0]
        if ((Get-ManagedReleaseKind $component) -ceq 'vendor-tree') {
            if ($row.provider -cne 'gitforwindows-tag') {
                Stop-Deployment "the native Windows PortableGit provider must be the official Git for Windows tag: $component"
            }
            if ($kind -cne 'github-listing') {
                Stop-Deployment "the native Windows PortableGit evidence must be the publisher's asset listing: $($row.evidence)"
            }
            if ($row.channel_url -cnotmatch '/latest-tag\.txt$') {
                Stop-Deployment "the native Windows PortableGit channel must be the official stable tag: $($row.channel_url)"
            }
            if (-not $row.asset.EndsWith('.7z.exe', [StringComparison]::Ordinal)) {
                Stop-Deployment "the native Windows PortableGit asset must be the publisher's self-extractor: $($row.asset)"
            }
            if (-not $row.asset.Contains('{version}') -or -not $row.asset.Contains('{version_asset}')) {
                Stop-Deployment "the PortableGit asset must name the resolved release and its asset version: $component"
            }
        } else {
            if ($row.provider -cne 'github-tag') {
                Stop-Deployment "the native Windows release path supports the github-tag provider only: $component"
            }
            if (@('sha256-sidecar', 'sha256-catalog') -cnotcontains $kind) {
                Stop-Deployment "the native Windows release path cannot verify the $component evidence: $kind"
            }
            if ($row.channel_url -cnotmatch '/releases/latest$') {
                Stop-Deployment "the native Windows release path needs the stable release page for ${component}: $($row.channel_url)"
            }
        }
        if (-not $row.probe.Contains('{version}')) {
            Stop-Deployment "the release probe of $component must name the version"
        }
    }
}

function Expand-ReleaseTemplate([string]$Template, [string]$VersionAsset, [string]$Version, [string]$Token, [string]$Asset) {
    $value = $Template
    $value = $value.Replace('{version_asset}', $VersionAsset)
    $value = $value.Replace('{version}', $Version)
    $value = $value.Replace('{token}', $Token)
    $value = $value.Replace('{asset}', $Asset)
    return $value
}

# Git for Windows appends its Windows revision to the numeric version:
# v2.56.1.windows.2 publishes PortableGit-2.56.1.2-64-bit.
function Get-ReleaseAssetVersion([string]$Version) {
    $marker = '.windows.'
    $index = $Version.IndexOf($marker, [StringComparison]::Ordinal)
    if ($index -ge 0) {
        return $Version.Substring(0, $index) + '.' + $Version.Substring($index + $marker.Length)
    }
    return $Version
}

function Test-ReleaseVersionText([string]$Value) {
    if (-not $Value) { return $false }
    return ($Value -cmatch '^[0-9A-Za-z][0-9A-Za-z.+_~-]*$')
}

# The numeric parts of a dotted release, or $null when the value cannot be
# ordered. Git for Windows appends its Windows build to the numeric version,
# so `2.56.1.windows.2` orders as `2.56.1.2`: the provider's own asset spelling
# is the comparable one, and both spellings of one build compare equal.
function ConvertTo-ReleaseVersionParts([string]$Value) {
    if (-not $Value) { return $null }
    $Value = $Value.Replace('.windows.', '.')
    if ($Value -cnotmatch '^[0-9]+(\.[0-9]+)*$') { return $null }
    $parts = New-Object System.Collections.ArrayList
    foreach ($part in $Value.Split('.')) {
        if ($part -cnotmatch '^[0-9]+$') { return $null }
        $number = [long]0
        if (-not [long]::TryParse($part, [ref]$number)) { return $null }
        [void]$parts.Add($number)
    }
    return ,$parts.ToArray()
}

# Strict release ordering. Both sides are dotted numeric versions compared
# component by component with an implicit trailing zero, so two spellings of
# the same numeric release (9.9.9 and 9.9.9.0) are equal and neither one
# advances the other. Returns 'newer', 'older', 'equal', or '' when a side
# cannot be ordered: an unorderable pair is never an advance and never older.
function Compare-ReleaseVersion([string]$Left, [string]$Right) {
    $a = ConvertTo-ReleaseVersionParts $Left
    $b = ConvertTo-ReleaseVersionParts $Right
    if ($null -eq $a -or $null -eq $b) { return '' }
    $length = [Math]::Max($a.Count, $b.Count)
    for ($index = 0; $index -lt $length; $index++) {
        $have = if ($index -lt $a.Count) { $a[$index] } else { 0 }
        $want = if ($index -lt $b.Count) { $b[$index] } else { 0 }
        if ($have -gt $want) { return 'newer' }
        if ($have -lt $want) { return 'older' }
    }
    return 'equal'
}

function Test-ReleaseVersionAtLeast([string]$Have, [string]$Want) {
    $order = Compare-ReleaseVersion $Have $Want
    return ($order -ceq 'newer' -or $order -ceq 'equal')
}

# Strict advancement. A candidate replaces an accepted or proven installation
# only when it is newer: an equal release spelled differently, a backward
# channel, and a version this deployment cannot order all preserve it.
function Test-ReleaseVersionAdvances([string]$Candidate, [string]$Accepted) {
    return ((Compare-ReleaseVersion $Candidate $Accepted) -ceq 'newer')
}

function Test-ReleaseVersionMatches([string]$Expected, [string]$Observed, [string]$Policy) {
    if (-not $Observed) { return $false }
    if ($Policy.StartsWith('floor:')) {
        return (Test-ReleaseVersionAtLeast $Observed $Policy.Substring(6))
    }
    return ($Observed -ceq $Expected)
}

# ---------------------------------------------------------------------------
# The network boundary. A fixture replaces these three functions.
# ---------------------------------------------------------------------------

# One HTTPS request, following redirects manually so every hop stays HTTPS.
# The caller owns the response and must close it.
function Invoke-ReleaseResponse([string]$Url, [string]$Method) {
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }
    $current = $Url
    for ($hop = 0; $hop -le 5; $hop++) {
        if ($current -cnotmatch '^https://') { throw "a release request left HTTPS: $current" }
        $request = [Net.HttpWebRequest]::Create($current)
        $request.Method = $Method
        $request.AllowAutoRedirect = $false
        $request.UserAgent = 'dotfiles-deployment'
        $request.Timeout = 60000
        $response = $null
        try { $response = $request.GetResponse() }
        catch [Net.WebException] {
            if ($null -ne $_.Exception.Response) { $response = $_.Exception.Response } else { throw }
        }
        if ($null -eq $response) { throw "the release request failed: $current" }
        $status = [int]$response.StatusCode
        if ($status -eq 301 -or $status -eq 302 -or $status -eq 303 -or $status -eq 307 -or $status -eq 308) {
            $location = $response.Headers['Location']
            $response.Close()
            if (-not $location) { throw "a release redirect named no location: $current" }
            if ($location -cnotmatch '^[A-Za-z][A-Za-z0-9+.-]*://') {
                $location = ([Uri]::new([Uri]$current, $location)).AbsoluteUri
            }
            $current = $location
            continue
        }
        if ($status -lt 200 -or $status -ge 300) {
            $response.Close()
            throw "the release request failed with HTTP ${status}: $current"
        }
        return [pscustomobject]@{ Response = $response; Uri = $current }
    }
    throw "too many release redirects: $Url"
}

function Get-ReleaseRedirectUrl([string]$Url) {
    $answer = Invoke-ReleaseResponse $Url 'HEAD'
    try { return $answer.Uri } finally { $answer.Response.Close() }
}

function Get-ReleaseText([string]$Url) {
    $answer = Invoke-ReleaseResponse $Url 'GET'
    try {
        $reader = New-Object IO.StreamReader($answer.Response.GetResponseStream())
        try { return $reader.ReadToEnd() } finally { $reader.Dispose() }
    } finally { $answer.Response.Close() }
}

function Save-ReleaseDownload([string]$Url, [string]$Destination) {
    $answer = Invoke-ReleaseResponse $Url 'GET'
    try {
        $stream = $answer.Response.GetResponseStream()
        $file = [IO.File]::Create($Destination)
        try { $stream.CopyTo($file) } finally { $file.Dispose() }
    } finally { $answer.Response.Close() }
}

# The publisher's digest of the selected version. The asset name is bound to
# the digest: a metadata line for another file is never accepted, and
# missing, repeated, or contradictory lines fail closed.
function Get-ReleaseEvidenceDigest($Row, [string]$Version, [string]$Asset) {
    $versionAsset = Get-ReleaseAssetVersion $Version
    $parts = $Row.evidence -split ';'
    $kind = $parts[0]
    switch ($kind) {
        'sha256-sidecar' {
            if ($parts.Count -lt 2) { return $null }
            $url = Expand-ReleaseTemplate $parts[1] $versionAsset $Version $Row.token $Asset
            try { $text = Get-ReleaseText $url } catch { return $null }
            return (Get-ReleaseSidecarDigest $text $Asset)
        }
        'sha256-catalog' {
            if ($parts.Count -ne 3) { return $null }
            $url = Expand-ReleaseTemplate $parts[1] $versionAsset $Version $Row.token $Asset
            $name = Expand-ReleaseTemplate $parts[2] $versionAsset $Version $Row.token $Asset
            try { $text = Get-ReleaseText $url } catch { return $null }
            return (Get-ReleaseCatalogDigest $text $name)
        }
        'github-listing' {
            if ($parts.Count -ne 1) { return $null }
            $url = Get-ReleaseListingUrl $Row $Version
            if (-not $url) { return $null }
            try { $html = Get-ReleaseText $url } catch { return $null }
            return (Get-ReleaseListingDigest $html $Asset)
        }
        default { return $null }
    }
}

function Get-ReleaseSidecarDigest([string]$Text, [string]$Asset) {
    $name = $Asset.Substring($Asset.LastIndexOf('/') + 1)
    $digests = @()
    foreach ($line in ($Text -split "`n")) {
        $line = $line.Trim()
        if (-not $line -or $line.StartsWith('#')) { continue }
        $fields = @($line -split '\s+')
        $digest = $fields[0].ToLowerInvariant()
        if ($digest -cnotmatch '^[0-9a-f]{64}$') { return $null }
        if ($fields.Count -ge 2) {
            $entry = $fields[1]
            if ($entry.StartsWith('*')) { $entry = $entry.Substring(1) }
            if ($entry -cne $name -and $entry -cne $Asset) { continue }
        }
        $digests += $digest
    }
    if ($digests.Count -ne 1) { return $null }
    return $digests[0]
}

function Get-ReleaseCatalogDigest([string]$Text, [string]$Name) {
    $digests = @()
    foreach ($line in ($Text -split "`n")) {
        $line = $line.Trim()
        if (-not $line -or $line.StartsWith('#')) { continue }
        $fields = @($line -split '\s+')
        if ($fields.Count -lt 2) { continue }
        $digest = $fields[0].ToLowerInvariant()
        if ($digest -cnotmatch '^[0-9a-f]{64}$') { return $null }
        $entry = $fields[1]
        if ($entry.StartsWith('*')) { $entry = $entry.Substring(1) }
        if ($entry -cne $Name) { continue }
        $digests += $digest
    }
    if ($digests.Count -ne 1) { return $null }
    return $digests[0]
}

# The publisher's expanded-asset listing for the resolved release. The
# listing belongs to the repository that publishes the asset, so its address
# is derived from the asset the policy selected rather than from the channel
# metadata: Git for Windows announces its tag as text, not as a release page.
function Get-ReleaseListingUrl($Row, [string]$Version) {
    if ($Version -cnotmatch '^[0-9A-Za-z][0-9A-Za-z.+_~-]*$') { return $null }
    $versionAsset = Get-ReleaseAssetVersion $Version
    $asset = Expand-ReleaseTemplate $Row.asset $versionAsset $Version $Row.token ''
    $marker = '/releases/download/'
    $index = $asset.IndexOf($marker, [StringComparison]::Ordinal)
    if ($index -lt 0) { return $null }
    return $asset.Substring(0, $index) + '/releases/expanded_assets/v' + $Version
}

# The one digest the publisher's listing binds to exactly this asset. The row
# must carry the canonical download href of this repository, release, and
# file, and exactly one clipboard-digest label naming that same file. Missing,
# repeated, or contradictory metadata fails closed, so a digest published for
# another asset never verifies this one.
function Get-ReleaseListingDigest([string]$Html, [string]$Asset) {
    $origin = 'https://github.com/'
    if (-not $Asset.StartsWith($origin, [StringComparison]::Ordinal)) { return $null }
    $path = $Asset.Substring($origin.Length)
    if ($path -cnotmatch '^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+/releases/download/[A-Za-z0-9._-]+/[A-Za-z0-9._+-]+$') { return $null }
    $name = $path.Substring($path.LastIndexOf('/') + 1)
    $label = 'aria-label="Copy to clipboard digest for ' + $name + '"'
    $rows = @()
    foreach ($row in ($Html -replace "`r", '' -split '</li>')) {
        if (-not $row.Contains('href="/' + $path + '"')) { continue }
        if (-not $row.Contains($label)) { continue }
        $rows += $row
    }
    # One row carries the canonical href and the bound label; two identical
    # rows are two claims, not one.
    if ($rows.Count -ne 1) { return $null }
    $tags = @()
    foreach ($tag in ($rows[0] -split '<')) {
        if ($tag.Contains($label)) { $tags += $tag }
    }
    if ($tags.Count -ne 1) { return $null }
    $digests = @()
    foreach ($match in [regex]::Matches($tags[0], 'value="sha256:([0-9a-f]{64})"')) {
        $digests += $match.Groups[1].Value
    }
    if ($digests.Count -ne 1) { return $null }
    return $digests[0]
}

# The stable tag of the provider, resolved once per decision. Failure is an
# unavailable provider, not a policy error. The final redirect must stay on
# the row's own release page, so a mirrored redirect cannot select another
# repository's tag.
function Get-ReleaseProviderVersion($Row) {
    if ($Row.provider -ceq 'gitforwindows-tag') {
        # Git for Windows publishes its stable tag as text. The answer is one
        # version token; anything else is an unusable channel.
        if (-not $Row.channel_url.EndsWith('/latest-tag.txt', [StringComparison]::Ordinal)) { return $null }
        try { $text = Get-ReleaseText $Row.channel_url } catch { return $null }
        $tag = ($text -replace '\s', '')
        if (-not $tag) { return $null }
        if ($tag.StartsWith('v', [StringComparison]::Ordinal)) { $tag = $tag.Substring(1) }
        if (-not (Test-ReleaseVersionText $tag)) { return $null }
        return $tag
    }
    if ($Row.provider -cne 'github-tag') { return $null }
    $channelUrl = $Row.channel_url
    if (-not $channelUrl.EndsWith('/releases/latest', [StringComparison]::Ordinal)) { return $null }
    try { $final = Get-ReleaseRedirectUrl $channelUrl } catch { return $null }
    if (-not $final -or $final -cnotmatch '^https://') { return $null }
    $prefix = $channelUrl.Substring(0, $channelUrl.Length - '/releases/latest'.Length) + '/releases/tag/'
    if (-not $final.StartsWith($prefix, [StringComparison]::Ordinal)) { return $null }
    $tag = $final.Substring($prefix.Length)
    if (-not $tag -or $tag.Contains('/')) { return $null }
    if ($tag.StartsWith('v', [StringComparison]::Ordinal)) { $tag = $tag.Substring(1) }
    if (-not (Test-ReleaseVersionText $tag)) { return $null }
    return $tag
}

function Get-ReleasePolicyVersion($Row) {
    if ($Row.version -ceq 'latest') { return (Get-ReleaseProviderVersion $Row) }
    if ($Row.version.StartsWith('floor:')) { return $Row.version.Substring(6) }
    return $Row.version
}

# The candidate of one resolved version. The evidence digest is fetched
# before the artifact, so a candidate without publisher metadata never
# downloads bytes it cannot verify.
function Get-ReleaseCandidate($Row, [string]$Version) {
    $candidate = [pscustomobject]@{
        status = 'unavailable'; version = $Version; artifact = ''; evidence = ''
        digest = ''; probe = ''; provider = $Row.provider
        reason = ''
    }
    if ($Row.provider -ceq 'none') {
        $candidate.reason = "no trusted verification source is published for $($Row.component)"
        return $candidate
    }
    $versionAsset = Get-ReleaseAssetVersion $Version
    $asset = Expand-ReleaseTemplate $Row.asset $versionAsset $Version $Row.token ''
    if ($asset -cnotmatch '^https://') {
        $candidate.reason = "the $($Row.provider) provider published no asset for $($Row.component) on this target"
        return $candidate
    }
    if ($Row.asset.Contains('{token}') -and -not $asset.Contains($Row.token)) {
        $candidate.reason = "the release policy asset of $($Row.component) does not name its target token"
        return $candidate
    }
    $digest = Get-ReleaseEvidenceDigest $Row $Version $asset
    if (-not $digest) {
        $candidate.reason = "the publisher published no digest for the $($Row.component) $Version artifact"
        return $candidate
    }
    $candidate.status = 'cold'
    $candidate.artifact = $asset
    $candidate.evidence = 'sha256:' + $digest + '@' + $asset
    $candidate.digest = $digest
    $candidate.probe = Expand-ReleaseTemplate $Row.probe $versionAsset $Version $Row.token $asset
    return $candidate
}

# ---------------------------------------------------------------------------
# The device installation record
# ---------------------------------------------------------------------------

function Get-ReleaseStatePath([string]$TargetRoot) {
    return (Join-Path (Join-Path (Join-Path $TargetRoot '.local') 'state') 'dotfiles')
}

function Get-ReleaseRecordPath([string]$TargetRoot) {
    return (Join-Path (Get-ReleaseStatePath $TargetRoot) 'installations.tsv')
}

# The selected home and every ancestor must be real directories. A state
# preflight and the receipt read share this guard, so an alias above the home
# cannot make one view of the record differ from the other.
function Assert-ReleaseHome([string]$TargetRoot) {
    Assert-SafePath $TargetRoot
    $ancestor = [IO.Path]::GetDirectoryName($TargetRoot)
    while ($ancestor) {
        if (Test-ReparsePath $ancestor) { Stop-Deployment 'TargetHome parent is a symlink or reparse point' }
        $ancestor = [IO.Path]::GetDirectoryName($ancestor)
    }
}

# The exclusive lease of one home's manager transaction. Every component shares
# the one receipt, and every apply rewrites it, so a run's read, proof,
# recovery, publication, and record write must not interleave with another
# apply on the same home. The stream holds an OS lease until the process exits,
# so a killed run releases it without a cleanup step and a concurrent run
# waits instead of reading a receipt the other run is about to replace.
function Enter-ReleaseLease([string]$TargetRoot) {
    Assert-ReleaseHome $TargetRoot
    $state = Get-ReleaseStatePath $TargetRoot
    Assert-SafePath $state
    if ([IO.File]::Exists($state)) { Stop-Deployment "the installation state path is a file: $state" }
    [IO.Directory]::CreateDirectory($state) | Out-Null
    $path = Join-Path $state 'manager.lock'
    Assert-SafePath $path
    if ([IO.Directory]::Exists($path)) { Stop-Deployment "the manager lease is not a regular file: $path" }
    if (Test-ReparsePath $path) { Stop-Deployment "the manager lease is a symlink or reparse point: $path" }
    $deadline = [DateTime]::UtcNow.AddSeconds(600)
    $announced = $false
    while ($true) {
        try {
            $stream = [IO.File]::Open($path, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
            if (Test-ReparsePath $path) {
                $stream.Dispose()
                Stop-Deployment "the manager lease is a symlink or reparse point: $path"
            }
            return $stream
        } catch [IO.IOException] {
            if ([DateTime]::UtcNow -ge $deadline) {
                Stop-Deployment "another deployment holds the manager lease: $path"
            }
        } catch [UnauthorizedAccessException] {
            Stop-Deployment "the manager lease is not a regular file: $path"
        }
        if (-not $announced) {
            [Console]::Out.WriteLine('dotfiles: waiting for another deployment to finish')
            $announced = $true
        }
        Start-Sleep -Milliseconds 250
    }
}

# The digest half of a recorded evidence label. A receipt is device state, so
# only a lowercase SHA-256 is used to verify anything.
function Get-ReleaseRecordDigest([string]$Evidence) {
    if (-not $Evidence -or -not $Evidence.StartsWith('sha256:', [StringComparison]::Ordinal)) { return $null }
    $digest = $Evidence.Substring('sha256:'.Length)
    $at = $digest.IndexOf('@')
    if ($at -ge 0) { $digest = $digest.Substring(0, $at) }
    if ($digest -cnotmatch '^[0-9a-f]{64}$') { return $null }
    return $digest
}

# component|provider|target|version|artifact|evidence|probe|accepted|leaf
# A record written before the leaf column is readable with an empty leaf, so
# a device is never unable to read the record it already has. A malformed
# record or a record path that is not a regular file in the selected home
# stops the run before any installation happens.
function Read-ReleaseRecord([string]$TargetRoot, [string]$Component, [string]$Target) {
    # The plan reads the receipt before the apply's state preflight runs, so
    # the read applies the same home ancestry guard: a receipt behind an alias
    # above the selected home would describe a different device.
    Assert-ReleaseHome $TargetRoot
    $state = Get-ReleaseStatePath $TargetRoot
    $path = Get-ReleaseRecordPath $TargetRoot
    Assert-SafePath $state
    Assert-SafePath $path
    if ([IO.Directory]::Exists($path)) {
        Stop-Deployment "the installation record is not a regular file: $path"
    }
    if (-not [IO.File]::Exists($path)) { return $null }
    if (Test-ReparsePath $path) {
        Stop-Deployment "the installation record is a symlink or reparse point: $path"
    }
    $record = $null
    $seen = @{}
    foreach ($line in [IO.File]::ReadAllLines($path)) {
        if (-not $line) { continue }
        $line = $line.TrimEnd([char]13)
        if (-not $line -or $line.StartsWith('#')) { continue }
        $fields = $line.Split('|')
        if ($fields.Count -ne 8 -and $fields.Count -ne 9) {
            Stop-Deployment "invalid installation record (expected 8 or 9 columns): $line"
        }
        if ($fields[0] -cnotmatch '^[a-z][a-z0-9-]*$') {
            Stop-Deployment "invalid installation record component: $($fields[0])"
        }
        if ($script:ReleaseRecordProviders -cnotcontains $fields[1]) {
            Stop-Deployment "invalid installation record provider: $($fields[1])"
        }
        if ($script:ReleaseTargets -cnotcontains $fields[2]) {
            Stop-Deployment "invalid installation record target: $($fields[2])"
        }
        $key = $fields[0] + '|' + $fields[2]
        if ($seen.ContainsKey($key)) { Stop-Deployment "duplicate installation record: $key" }
        $seen[$key] = $true
        if ($fields[0] -cne $Component -or $fields[2] -cne $Target) { continue }
        $leaf = ''
        if ($fields.Count -eq 9) { $leaf = $fields[8] }
        $record = [pscustomobject]@{
            component = $fields[0]; provider = $fields[1]; target = $fields[2]
            version = $fields[3]; artifact = $fields[4]; evidence = $fields[5]
            probe = $fields[6]; accepted = $fields[7]; leaf = $leaf
        }
    }
    if ($null -eq $record) { return $null }
    if (-not (Test-ReleaseVersionText $record.version)) {
        Stop-Deployment "invalid installation record version for ${Component}: $($record.version)"
    }
    if ($record.artifact -cnotmatch '^https://') {
        Stop-Deployment "invalid installation record artifact for ${Component}: $($record.artifact)"
    }
    if (-not (Get-ReleaseRecordDigest $record.evidence)) {
        Stop-Deployment "invalid installation record evidence for ${Component}: $($record.evidence)"
    }
    if ($record.leaf -and $record.leaf -cnotmatch '^[0-9a-f]{64}$') {
        Stop-Deployment "invalid installation record leaf for ${Component}: $($record.leaf)"
    }
    return $record
}

# Publish one accepted row atomically. The record is written only after the
# artifact passed its probe, and every existing row is validated before the
# rewrite, so a malformed record can never be silently rewritten away.
function Write-ReleaseRecord([string]$TargetRoot, $Record) {
    Assert-ReleaseHome $TargetRoot
    if ($Record.component -cnotmatch '^[a-z][a-z0-9-]*$') {
        Stop-Deployment "invalid installation record component: $($Record.component)"
    }
    if ($script:ReleaseRecordProviders -cnotcontains $Record.provider) {
        Stop-Deployment "invalid installation record provider: $($Record.provider)"
    }
    if ($script:ReleaseTargets -cnotcontains $Record.target) {
        Stop-Deployment "invalid installation record target: $($Record.target)"
    }
    $state = Get-ReleaseStatePath $TargetRoot
    Assert-SafePath $state
    if ([IO.File]::Exists($state)) { Stop-Deployment "the installation state path is a file: $state" }
    [IO.Directory]::CreateDirectory($state) | Out-Null
    $path = Get-ReleaseRecordPath $TargetRoot
    Assert-SafePath $path
    if ([IO.Directory]::Exists($path)) {
        Stop-Deployment "the installation record is not a regular file: $path"
    }
    $lines = @('# component|provider|target|version|artifact|evidence|probe|accepted|leaf')
    if ([IO.File]::Exists($path)) {
        if (Test-ReparsePath $path) {
            Stop-Deployment "the installation record is a symlink or reparse point: $path"
        }
        $seen = @{}
        foreach ($line in [IO.File]::ReadAllLines($path)) {
            if (-not $line) { continue }
            $line = $line.TrimEnd([char]13)
            if (-not $line -or $line.StartsWith('#')) { continue }
            $fields = $line.Split('|')
            if ($fields.Count -ne 8 -and $fields.Count -ne 9) {
                Stop-Deployment "invalid installation record (expected 8 or 9 columns): $line"
            }
            if ($fields[0] -cnotmatch '^[a-z][a-z0-9-]*$') {
                Stop-Deployment "invalid installation record component: $($fields[0])"
            }
            if ($script:ReleaseRecordProviders -cnotcontains $fields[1]) {
                Stop-Deployment "invalid installation record provider: $($fields[1])"
            }
            if ($script:ReleaseTargets -cnotcontains $fields[2]) {
                Stop-Deployment "invalid installation record target: $($fields[2])"
            }
            $key = $fields[0] + '|' + $fields[2]
            if ($seen.ContainsKey($key)) { Stop-Deployment "duplicate installation record: $key" }
            $seen[$key] = $true
            if ($fields[0] -ceq $Record.component -and $fields[2] -ceq $Record.target) { continue }
            $lines += $line
        }
    }
    $fields = @(
        $Record.component, $Record.provider, $Record.target, $Record.version,
        $Record.artifact, $Record.evidence, $Record.probe, $Record.accepted, $Record.leaf
    )
    $lines += ($fields -join '|')
    $temporary = Join-Path $state ('.installations.' + [Guid]::NewGuid().ToString('N') + '.tmp')
    $encoding = New-Object Text.UTF8Encoding($false)
    [IO.File]::WriteAllText($temporary, (($lines -join "`n") + "`n"), $encoding)
    if ([IO.File]::Exists($path)) {
        [IO.File]::Replace($temporary, $path, [NullString]::Value)
    } else {
        [IO.File]::Move($temporary, $path)
    }
}

function Get-ReleaseFileDigest([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

# The preflight of a manager-scoped update. It validates only what the run can
# write: the home ancestry, the installation record, and the managed leaf of
# every selected component. Paths another stage owns are not asserted, so an
# unrelated device alias cannot block an update that never touches it; the
# selected manager's own paths stay strict.
function Assert-ReleaseUpdateState([string]$Scope, $Rows) {
    Assert-ReleaseHome $TargetHome
    $state = Get-ReleaseStatePath $TargetHome
    Assert-SafePath $state
    $record = Get-ReleaseRecordPath $TargetHome
    Assert-SafePath $record
    if ([IO.Directory]::Exists($record)) {
        Stop-Deployment "the installation record is not a regular file: $record"
    }
    if ([IO.File]::Exists($record) -and (Test-ReparsePath $record)) {
        Stop-Deployment "the installation record is a symlink or reparse point: $record"
    }
    $target = Get-ReleaseTarget
    foreach ($component in $script:ManagedReleaseComponents) {
        if (-not (Test-ReleaseUpdateScoped $component $Scope)) { continue }
        if ($null -eq (Get-ReleaseRow $Rows $component $target)) {
            Stop-Deployment "the release policy has no $target row for $component"
        }
        $entry = Join-Path $TargetHome (Get-ManagedReleaseEntry $component)
        Assert-SafePath $entry
        Assert-SafePath (Get-ManagedReleaseMember $component $entry)
    }
}

# The probe is the only place an installed executable runs. The handler calls
# it after the leaf digest proved the bytes against the accepted record, and
# the acceptance path calls it on verified staged bytes.
function Invoke-ReleaseProbe([string]$Executable, [string[]]$Arguments) {
    return (Invoke-Tool $Executable $Arguments -Quiet)
}

function Test-ReleaseProbeReport([string]$Diagnostic, [string]$Version, [string]$Template) {
    if (-not $Template.Contains('{version}')) { return $false }
    $expected = $Template.Replace('{version}', $Version)
    $normalized = [regex]::Replace($Diagnostic, '[\t\r\n,]', ' ')
    $normalized = ([regex]::Replace($normalized, '\s+', ' ')).Trim()
    $pattern = '(^|\s)' + [regex]::Escape($expected) + '(\s|$)'
    return ($normalized -cmatch $pattern)
}

# ---------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------

function Test-ReleaseUpdateScoped([string]$Component, [string]$Scope) {
    if (-not $Scope) { return $false }
    if ($Scope -ceq 'all') { return $true }
    foreach ($item in $Scope.Split(',')) {
        if ($item -ceq $Component) { return $true }
    }
    return $false
}

# Reuse a healthy accepted installation, or repair the bytes its receipt
# proves. The policy, not the receipt, names the repair artifact: the receipt
# is device state, so its artifact and digest are checked again here.
function Get-ReleaseReuseOrRepair($Row, $Record, [bool]$Proven, [string]$ObservedVersion) {
    $accepted = $Record.version
    if ($Proven -and (Test-ReleaseVersionMatches $accepted $ObservedVersion $Row.version)) {
        return [pscustomobject]@{
            status = 'reuse'; version = $accepted; artifact = $Record.artifact
            evidence = $Record.evidence; digest = ''; probe = $Row.probe
            provider = $Row.provider; reason = ''
        }
    }
    $answer = [pscustomobject]@{
        status = 'unavailable'; version = $accepted; artifact = ''; evidence = ''
        digest = ''; probe = $Row.probe; provider = $Row.provider; reason = ''
    }
    $versionAsset = Get-ReleaseAssetVersion $accepted
    $expected = Expand-ReleaseTemplate $Row.asset $versionAsset $accepted $Row.token ''
    if ($expected -cnotmatch '^https://') {
        $answer.reason = 'the release policy names no HTTPS artifact for the accepted version'
        return $answer
    }
    $digest = Get-ReleaseRecordDigest $Record.evidence
    if (-not $digest) {
        $answer.reason = "the accepted installation of $($Row.component) has no verifiable digest; run an explicit release update"
        return $answer
    }
    if ($expected -cne $Record.artifact) {
        $answer.reason = "the accepted artifact of $($Row.component) no longer matches the release policy; run an explicit release update"
        return $answer
    }
    return [pscustomobject]@{
        status = 'repair'; version = $accepted; artifact = $expected
        evidence = 'sha256:' + $digest + '@' + $expected; digest = $digest
        probe = Expand-ReleaseTemplate $Row.probe $versionAsset $accepted $Row.token $expected
        provider = $Row.provider; reason = ''
    }
}

# Record a proven historical installation. The policy, not the historical
# table, names the artifact a later repair fetches; the adoption row proves
# the bytes are the publisher's, and its archive digest is the archive the
# previous installer verified.
function New-ReleaseAdoptDecision($Row, $Adoption) {
    $answer = [pscustomobject]@{
        status = 'unavailable'; version = $Adoption.version; artifact = ''
        evidence = ''; digest = ''; probe = ''; provider = 'adopted'
        reason = ''; leaf = $Adoption.member
    }
    $versionAsset = Get-ReleaseAssetVersion $Adoption.version
    $artifact = Expand-ReleaseTemplate $Row.asset $versionAsset $Adoption.version $Row.token ''
    if ($artifact -cnotmatch '^https://' -or ($Row.asset.Contains('{token}') -and -not $artifact.Contains($Row.token))) {
        $answer.reason = "the release policy names no artifact for the accepted $($Row.component) $($Adoption.version); run an explicit release update"
        return $answer
    }
    $answer.status = 'adopt'
    $answer.artifact = $artifact
    $answer.evidence = 'sha256:' + $Adoption.archive + '@' + $artifact
    $answer.probe = Expand-ReleaseTemplate $Row.probe $versionAsset $Adoption.version $Row.token $artifact
    return $answer
}

# Decide what this run does with one component.
#
#   Get-ReleaseDecision <Row> <Record|null> <Target> <Occupied> <Proven> <ObservedVersion> <UpdateScope> <Adoption|null>
#
# `Proven` says the installed leaf's digest matched the accepted record or
# the historical adoption member digest; only then did the handler run the
# probe and compute `ObservedVersion`. An entry at the managed path is never
# a reason to run it, and it is never replaced before it is proven. A
# candidate is resolved once per decision and must be strictly newer than the
# accepted or proven release, so a channel that answers late or unexpectedly
# never downgrades a device.
function Get-ReleaseDecision($Row, $Record, [string]$Target, [bool]$Occupied, [bool]$Proven, [string]$ObservedVersion, [string]$UpdateScope, $Adoption) {
    if ($null -eq $Row) {
        return [pscustomobject]@{
            status = 'unavailable'; version = ''; artifact = ''; evidence = ''
            digest = ''; probe = ''; provider = ''
            reason = ('the release policy has no ' + $Target + ' row')
        }
    }
    $component = $Row.component
    if ($Row.provider -ceq 'pixi') {
        return [pscustomobject]@{
            status = 'unavailable'; version = ''; artifact = ''; evidence = ''
            digest = ''; probe = $Row.probe; provider = $Row.provider
            reason = 'the Pixi environment owns this command; re-run install-common'
        }
    }
    if (Test-ReleaseUpdateScoped $component $UpdateScope) {
        $resolved = Get-ReleasePolicyVersion $Row
        if (-not $resolved) {
            return [pscustomobject]@{
                status = 'unavailable'; version = ''; artifact = ''; evidence = ''
                digest = ''; probe = $Row.probe; provider = $Row.provider
                reason = "cannot resolve $component from its $($Row.provider) provider"
            }
        }
        if ($null -ne $Record) {
            if ($resolved -ceq $Record.version) {
                return (Get-ReleaseReuseOrRepair $Row $Record $Proven $ObservedVersion)
            }
            if (-not (Test-ReleaseVersionAdvances $resolved $Record.version)) {
                # An explicit update advances only to a strictly newer release.
                # A channel that points backward, a release this deployment
                # cannot order, and an equal release spelled differently all
                # preserve the exact accepted installation, which is then
                # reused or repaired from its own receipt. A deliberate
                # rollback is a separate operation.
                $answer = Get-ReleaseReuseOrRepair $Row $Record $Proven $ObservedVersion
                $answer.reason = "the provider points at $resolved; the accepted installation $($Record.version) is preserved"
                return $answer
            }
            $candidate = Get-ReleaseCandidate $Row $resolved
            if ($candidate.status -eq 'unavailable') { return $candidate }
            $candidate.status = 'update'
            return $candidate
        }
        if ($Occupied -and -not $Proven) {
            return [pscustomobject]@{
                status = 'unavailable'; version = ''; artifact = ''; evidence = ''
                digest = ''; probe = $Row.probe; provider = $Row.provider
                reason = 'an installation the deployment cannot prove occupies the managed path; remove it or select another component'
            }
        }
        if ($Occupied -and $Proven -and -not (Test-ReleaseVersionAdvances $resolved $ObservedVersion)) {
            if ($null -ne $Adoption) {
                # The proven legacy bytes stay active, and recording them
                # keeps the accepted identity visible to the plan instead of
                # leaving the device unreceipted because the channel does not
                # advance it.
                $adopted = New-ReleaseAdoptDecision $Row $Adoption
                $adopted.reason = "the provider points at $resolved; the accepted installation $ObservedVersion is preserved"
                return $adopted
            }
            return [pscustomobject]@{
                status = 'reuse'; version = $ObservedVersion; artifact = ''
                evidence = ''; digest = ''; probe = $Row.probe; provider = $Row.provider
                reason = "the provider points at $resolved; the accepted installation $ObservedVersion is preserved"
            }
        }
        $candidate = Get-ReleaseCandidate $Row $resolved
        if ($candidate.status -eq 'unavailable') { return $candidate }
        if ($Occupied) { $candidate.status = 'update' } else { $candidate.status = 'cold' }
        return $candidate
    }
    if ($null -ne $Record) {
        return (Get-ReleaseReuseOrRepair $Row $Record $Proven $ObservedVersion)
    }
    if ($Occupied) {
        if ($Proven -and $null -ne $Adoption) {
            return (New-ReleaseAdoptDecision $Row $Adoption)
        }
        # Native Windows has no other historical adoption evidence, so an
        # unproven device file stays exactly where it is.
        return [pscustomobject]@{
            status = 'unavailable'; version = ''; artifact = ''; evidence = ''
            digest = ''; probe = $Row.probe; provider = $Row.provider
            reason = 'an installation the deployment cannot prove occupies the managed path; remove it or run an explicit release update'
        }
    }
    $resolved = Get-ReleasePolicyVersion $Row
    if (-not $resolved) {
        return [pscustomobject]@{
            status = 'unavailable'; version = ''; artifact = ''; evidence = ''
            digest = ''; probe = $Row.probe; provider = $Row.provider
            reason = "cannot resolve $component from its $($Row.provider) provider"
        }
    }
    $candidate = Get-ReleaseCandidate $Row $resolved
    if ($candidate.status -eq 'unavailable') { return $candidate }
    $candidate.status = 'cold'
    return $candidate
}

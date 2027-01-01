foreach ($bin in '.pixi\bin', '.local\share\dotfiles\starter\bin') {
    $path = Join-Path $env:USERPROFILE "$bin\node.exe"
    if (![IO.File]::Exists($path)) { continue }
    try { $version = & $path --version 2>$null }
    catch { continue }
    if ($LASTEXITCODE -eq 0 -and "$version".Trim() -cmatch '^v([0-9]+)\.[0-9]+\.[0-9]+$' -and [int]$Matches[1] -ge 16) {
        return $path
    }
}

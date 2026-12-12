# Package mirrors

`DOTFILES_MIRROR=tuna` is the default mainland China profile. It uses several
providers. `DOTFILES_MIRROR=upstream` selects the original sources. Set the
profile when running the usual bootstrap. Inspect it without applying files
with either command below.

```sh
DOTFILES_MIRROR=tuna bash bootstrap.sh --plan
```

```powershell
$env:DOTFILES_MIRROR = 'tuna'
.\bootstrap.ps1 -Plan
```

A source apply persists the selection. A targeted agent update uses the
profile for that run and leaves shell files alone. Start a fresh login
session after switching profiles. Restart any existing OpenCode service
that should inherit the new route. Existing environment overrides win.

## What changes

| Consumer | Regional profile | Scope |
| --- | --- | --- |
| [Homebrew](https://mirrors.tuna.tsinghua.edu.cn/help/homebrew-bottles/) | TUNA API and bottles | macOS bootstrap and Unix shells, including Linuxbrew |
| [Ubuntu](https://mirrors.tuna.tsinghua.edu.cn/help/ubuntu/) and [Ports](https://mirrors.tuna.tsinghua.edu.cn/help/ubuntu-ports/) | TUNA archive for the existing architecture | Explicit APT command, security suites stay upstream |
| [Docker CE](https://mirrors.tuna.tsinghua.edu.cn/help/docker-ce/) | TUNA for existing official Ubuntu APT entries | Same APT command, no new repo or key |
| [WinGet](https://mirrors.ustc.edu.cn/help/winget-source.html) | USTC community index | Explicit system command, vendor installer URLs stay unchanged |
| pip and uv | TUNA PyPI | Environment, native pip and uv files, including macOS discovery and Windows Roaming copies |
| [Cargo](https://rsproxy.cn/) | RSProxy sparse index and crate downloads | Cargo source replacement in the managed home |
| [Rustup](https://mirrors.tuna.tsinghua.edu.cn/help/rustup/) | TUNA distributions, updates and pinned installer | Unix and Windows. A transfer error retries upstream. A digest mismatch stops installation |
| npm and pnpm | npmmirror | Fallback configuration in managed shells |
| Bun agent installer | npmmirror for frozen packages | Transfer or install failure retries with the same lock and normal registry |
| [Node.js](https://mirrors.tuna.tsinghua.edu.cn/help/nodejs-release/) | TUNA distribution archives | fnm, mise, nvm and n |
| [Go modules](https://goproxy.cn/) | Goproxy.cn, then proxy.golang.org and direct on missing modules | Preserves checksum verification. Set GOPRIVATE for private paths |
| Conda and Micromamba | TUNA channels and ZJU nvidia | See [channel fallback](SHARED_SHELL_SETTINGS.md) |
| Pixi | TUNA for conda-forge, bioconda and pytorch | NVIDIA stays upstream |
| Maven | Aliyun for Central only | Explicit settings file below |

Windows loads the managed environment from
`$HOME\.config\dotfiles\windows-env.ps1` in its managed launchers. Dot-source
it in a separate PowerShell session to use the same settings there.
Bootstrap keeps system PATH and registry settings outside this profile.

The npm fallback uses a private file at `~/.config/dotfiles/npm-mirror.npmrc`.
It supplies npm's global defaults and pnpm's fallback user configuration
when no user npmrc exists. A project registry takes precedence. Keep private
settings in your own npmrc. Do not store credentials in the generated file.
Select the intended registry explicitly for login or publishing, for example
`npm login --registry=https://registry.npmjs.org`. To check the current
selection use `npm config get registry` and `pnpm config get registry`.

Bun respects registry environment overrides and existing npmrc or Bun
configuration during agent installation. Version queries and new lock
generation use the original authorities. GitHub releases, pinned skills,
model APIs and private services have no blanket URL rewrite. The
[proxy launcher](PROXY.md) gives regional destinations a direct route
through both spellings of NO_PROXY. A custom PROXY_NO changes the base list
and keeps the regional exclusions. The frozen Bun install runs its mirror
attempt with proxy variables cleared. Rustup's mirror transfer explicitly
bypasses the proxy. Both return to the selected upstream route for retries.

## Optional tools

Use the generated Maven file as global settings so user settings still apply.

```sh
mvn -gs "$HOME/.config/dotfiles/maven-settings.xml" verify
```

[USTC's runtime archive](https://mirrors.ustc.edu.cn/help/github-release.html)
covers only selected builds. The [Homebrew Git setting](https://mirrors.tuna.tsinghua.edu.cn/help/homebrew/)
can change the checkout's Git remote. Both require an explicit choice.
These POSIX examples use the regional profile.

```sh
UV_PYTHON_INSTALL_MIRROR="$DOTFILES_UV_PYTHON_MIRROR" uv python install
HOMEBREW_BREW_GIT_REMOTE="$DOTFILES_BREW_GIT_REMOTE" brew update
```

## Ubuntu and WSL Ubuntu

Run from the repository root. Ordinary bootstrap never edits APT. Preview
lists the files that would change. Apply requires write access to /etc/apt.

```sh
python3 deployment/mirrors/ubuntu.py preview
sudo python3 deployment/mirrors/ubuntu.py apply
sudo apt-get update
```

The adapter preserves suites, components and signature settings in
`.list` and deb822 `.sources` files. It splits mixed security suites,
keeps custom sources and skips ambiguous multi-URI stanzas. It writes a
private journal at `/etc/apt/.dotfiles-ubuntu-mirrors.json` before replacing
files. A later local edit stops recovery. Review that edit before proceeding.
To revert, run `sudo python3 deployment/mirrors/ubuntu.py restore` and then
`sudo apt-get update`. Use `--root PATH` for a disposable filesystem.

## Windows WinGet

Preview works without elevation. Run Apply or Restore in an elevated
PowerShell from the checkout. Only the [named winget source](https://learn.microsoft.com/en-us/windows/package-manager/winget/source)
changes. Custom sources and unrecognized export formats stop the operation.

```powershell
.\deployment\mirrors\winget.ps1
.\deployment\mirrors\winget.ps1 -Action Apply
winget source list --name winget
```

Restore with `.\deployment\mirrors\winget.ps1 -Action Restore`.
If adding the mirror fails, the adapter attempts a named reset and checks
the result. It never resets all sources or disables SmartScreen.

## Maintenance

Edit [the catalog](../.chezmoidata.toml). Keep public endpoints as single
quoted-value TOML assignments of the form `key = "https://host/path"` in
`[mirrors.tuna]` or `[mirrors.upstream]`. Map environment names in
`[mirrorEnv]`. An absent optional endpoint leaves the tool default alone.
Cold bootstrap reads those rows before managed runtimes exist. Never put
credentials in them. Keep regional hosts aligned with the finite bypass
list in `with-proxy` and record its previous stock hash for targeted refresh.

Run the portable checks with Chezmoi, Nu, npm, pnpm and PowerShell available.
They use disposable homes and a stateful WinGet mock.

```sh
python3 -m unittest discover -s tests -p 'test_*mirrors.py' -v
python3 -m unittest discover -s tests -p test_manager_downloads.py -v
```

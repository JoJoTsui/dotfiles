# dotfiles

Chezmoi-managed dotfiles for Linux, macOS, WSL, and native Windows: shells,
prompt, Git/Python toolchains, Pixi-managed CLI tools, and coding-agent
configuration (Claude Code, Codex, kimi-code, pi, opencode, MiniMax Code,
Qoder, herdr).

The repo is the **source state**; `chezmoi` applies it to a host in **copy
mode** (plain files, no symlinks — config watchers in VS Code and Claude Code
reliably read them). It is meant for **new or test hosts**; the legacy T9K
container's live tree predates chezmoi and is never `chezmoi apply`-ed — see
`AGENTS.md`.

## Quick start (new host)

```bash
git clone https://github.com/JoJoTsui/dotfiles.git ~/dotfiles && cd ~/dotfiles
export KIMI_API_KEY=...    # optional: kimi-code key  (default REPLACE_ME)
# The Magpie Kimi Code China plan key stays in a device file, never in git:
#   printf 'KIMI_CODE_CN_API_KEY=...' > ~/.config/dotfiles/magpie.env && chmod 600 ~/.config/dotfiles/magpie.env
bash bootstrap.sh
```

Inspect the selected deployment before running it:

```bash
bash bootstrap.sh --profile linux-remote-compute --plan
bash bootstrap.sh --profile linux-workstation --home /tmp/example-home --apply-only
```

Managed releases resolve from their publisher's stable channel when they are
installed, and the accepted result is recorded on the device. An ordinary
apply keeps the accepted version; `--release-update pixi` (or another named
component) advances only that component. See [the deployment
boundary](docs/DEPLOYMENT_BOUNDARY.md#verified-releases-and-the-installation-record).

The public boundary applies this **working tree**, including uncommitted
changes, with an explicit source and destination. Every XDG and package-manager
state root follows the selected home. Planning prints JSON without creating
files, installing, authenticating, importing history, or indexing projects.
Ordinary deployment changes user files only. Unix deployments can opt in to
system Bash defaults or changing the account login shell; those actions reject
simulated homes. See [the deployment boundary](docs/DEPLOYMENT_BOUNDARY.md)
for the adapter contract and isolated verification.

Native Windows uses `./bootstrap.ps1 -Profile windows-workstation` from
PowerShell 5.1 or newer. Its managed shells are Nushell and PortableGit's Git
Bash; WSL supplies the full trio. See [Windows deployment](docs/WINDOWS_DEPLOYMENT.md)
for native paths, pinned exceptions and pending runner evidence.

Common tools, shared Nushell-first shell behavior, encrypted history setup, all
ten supported agents (nine Bun-managed plus native Qoder), portable
instructions/skills, and selectable specialist bundles are implemented. Use `--apply-only` for configuration validation, or
`--agents-only` when a host already has the pinned Bun/Node toolchain. Follow
the [new-host setup guide](docs/NEW_HOST_SETUP.md) for selection, activation,
verification, and explicit updates.

## Deployment profiles

Platform (`linux`, `macos`, `wsl`, `windows`) and host role (`workstation`,
`remote-compute`) are independent. Platform detection distinguishes WSL;
role defaults to workstation even over SSH. Select both through a preset such
as `--profile linux-remote-compute`, or use `--platform` and `--role`.
Command-line selections override environment inputs; conflicting explicit
presets and component selections fail before writing files.

Select `--profile t9k` for a T9K pod in the `aim-xzy` project. The preset
installs `~/.local/bin/t9k-run-job`, adds the kubeconfig and
[T9K runbook](dot_local/share/dotfiles/t9k-automation/README.md) under
`~/.local/share/dotfiles/t9k-automation`, and adds a pointer to the managed
agent instructions. The launcher uses the platform's `kubectl` and
the pod's mounted service account. Legacy `--class t9k` / `DOTFILES_CLASS=t9k`
selects the same payload. Generic `linux-remote-compute` deploys the portable
compute configuration. Both presets receive `~/.vscode-server` settings.

The existing T9K host's pre-chezmoi symlink layout is maintained explicitly by the ignored
`deployment/legacy/link-home.sh` utility; see
[legacy home links](docs/LEGACY_HOME_LINKS.md). Ordinary bootstrap never runs
that utility and never converts a copy-mode home to symlinks.
Use the [incremental deployment on the legacy host](docs/LEGACY_APPLY.md#incremental-deployment-on-the-legacy-t9k-host)
to update that home in place, and the [incremental T9K job deployment](docs/LEGACY_APPLY.md#incremental-t9k-jobs)
to install or update the job automation in it.

WSL uses the Unix bootstrap and all three shells with Linux home/tool paths.
Read [WSL deployment](docs/WSL_DEPLOYMENT.md) for native Windows interoperability
checks and disposable WSL2 CI. Native WSL2 x86-64 is verified; WSL2 ARM64 is not
scheduled because no Windows ARM64 WSL2 runner is available.

Template data (all from environment variables at init time, so credentials
never enter git):

| data | env var | default |
| --- | --- | --- |
| `platform` | `DOTFILES_PLATFORM` | detected |
| `role` | `DOTFILES_ROLE` | workstation |
| `arch` | `DOTFILES_ARCH` | detected; x86_64/aarch64 |
| `class` | `DOTFILES_CLASS` (legacy input) | compatibility metadata |
| `proxyUrl` | `HTTP_PROXY_URL` | `http://127.0.0.1:7890`; static value for the vscode-server setting — the shell helpers probe the port instead |
| `mirror` | `DOTFILES_MIRROR` | [`tuna` regional mirrors](docs/MIRRORS.md) or `upstream`. Ubuntu APT and WinGet use separate system commands |
| `kimiApiKey` | `KIMI_API_KEY` | `REPLACE_ME` |
| `mihomoSubscriptionUrl` | `MIHOMO_SUBSCRIPTION_URL` | `REPLACE_ME` |

## Layout (chezmoi source state)

```
.chezmoi.toml.tmpl          # profile data, copy mode, secrets from env
.chezmoiignore              # bookkeeping + non-$HOME payloads never applied
bootstrap.sh                # one-shot new-host setup (see above)
deployment/                 # profile resolution/installers; legacy relinker
tests/test_deployment.py    # public boundary checks in disposable homes
tests/verify_portable.py    # fourteen-cell local and opt-in network matrix
.chezmoidata.toml           # canonical shared shell defaults and PATH priority
dot_env_core.tmpl           # generated POSIX env for bash+zsh: PATH, EDITOR,
                            # rustup TUNA mirrors, noproxy/unproxy (rendered URL)
dot_profile                 # login shells: exec-nu guard (TTY + no Claude session)
dot_bashrc                  # bash init: pixi, mamba, starship, zoxide,
                            # direnv, fzf, wt
dot_zshenv                  # every zsh: env_core + umask (bash parity)
dot_zshrc                   # interactive zsh: same inits as .bashrc (+ compinit)
dot_local/bin/executable_nu-login   # guarded interactive Nu; Bash for scripts
dot_local/bin/executable_dotfiles-shell-prepare # validated Nu startup artifacts
dot_local/bin/executable_bat-modules    # bat syntax/module installer (bash)
dot_local/bin/executable_fetchChromSizes  # UCSC chrom.sizes fetcher (POSIX sh)
dot_gitconfig               # identity, delta pager (side-by-side), zdiff3,
                            # rerere, lfs filters, gh credential helper
dot_condarc.tmpl            # mirror channels with upstream fallback; community only
deployment/releases.tsv      # release policy: provider, target, evidence
deployment/release-adoption.tsv # one-time proof of pre-record installations
deployment/common-tools.tsv  # exact common requirements and command exposures
deployment/installer-tools.tsv # installer-owned commands: Homebrew casks
deployment/agents/           # provider catalog + Herdr kinds, per-client
                             # manifests + bun.lock, native release pins
deployment/magpie/           # provider, model, routing group, agent wiring,
                             # visibility, picked models, plugin pins,
                             # visibility, and plugin catalogs for the gateway
deployment/client-settings/  # default configs and preservation/CodeGraph catalog
deployment/inventory/        # preserved optional/specialist inventory
dot_config/
  starship.toml             # Catppuccin powerline prompt
  direnv/direnvrc           # layout_micromamba
  git/ignore                # global gitignore incl. secret-pattern guardrails
  ghostty/config.ghostty.tmpl # terminal: catppuccin theme, managed shell
  herdr/config.toml         # agent muxer: catppuccin theme, default shell nu
  pip/pip.conf              # PyPI via TUNA mirror
  uv/uv.toml                # python-preference=managed + TUNA default index
  dotfiles/pixi-global.toml.tmpl # desired tools merged into the local registry
  zellij/config.kdl.tmpl    # multiplexer: custom keybinds, default_shell nu-login
  nushell/                  # env.nu.tmpl, config.nu, adjacent managed resources
dot_pixi/
  config.toml.tmpl            # netfs cache policy + conda channel mirrors
dot_vscode-server/…         # remote compute Machine settings
system/bash.bashrc          # manual system banner payload; never auto-applied
deployment/system/bashrc    # portable Bash defaults; installed only by --system-config
docs/                       # CLAUDE_SETUP_T9K.md, CLASH.md, CATPPUCCIN.md, vscode-win-settings.jsonc
clash/                      # Clash Verge merge, rules, groups, script (app config, not $HOME)
                            # reference copies of profiles/ under Application Support
```

Files ending `.tmpl` are rendered; everything else is applied verbatim.
Auth/credential files (`auth.json`, `credentials`, `*keys.json`) are
git-ignored and always stay host-local.

## Shells

**nushell is the preferred shell** — login shells exec into it via the TTY
guard in `~/.profile` (exception for Claude Code sessions:
`docs/CLAUDE_SETUP_T9K.md`). **bash and zsh are installed by default** from
the pixi manifest, because coding agents spawn them (`SHELL=/bin/bash`,
`#!/bin/sh` scripts, `zsh -c`). macOS is the exception: it runs **zsh**, applies
no Bash startup file, and installs no managed Bash runtime.

Shared settings are generated from one model:

- `.chezmoidata.toml` owns shared values and managed PATH priority. Its POSIX
  adapter `~/.env_core` is sourced by `.bashrc` and `~/.zshenv`; its guarded
  Nu adapter gives standalone Nu the same defaults. Device overrides survive.
- Interactive inits (pixi completion, micromamba, starship, zoxide,
  direnv, fzf) are kept structurally identical across `.bashrc` and
  `.zshrc`; zsh adds `compinit`, which its completion system requires.
- Multiplexers start nu the same way: zellij panes launch the managed
  `~/.local/bin/nu-login` (TTY/client guard → Nu), herdr starts the same
  `nu-login` with `shell_mode = "non_login"`.

zoxide and `logs` are available in all supported shells. `logs` runs Tailspin
with the managed less pager; `logs --print file.log` prints without paging.
Startup needs no external completion checkout. Bootstrap generates and validates
Nu prompt/completion artifacts after installation. See
[shared shell settings](docs/SHARED_SHELL_SETTINGS.md) for guards and test evidence.

fzf is the common fuzzy finder across Nu, Bash, and Zsh; Atuin retains Ctrl-R.
Community Nu completions are pinned and allowlisted, then filtered to declared
and installed managed commands during preparation. eza is the maintained
directory lister. The optional unified utilities use explicit
`coreutils <command>` calls; system utility names keep their existing meaning.
Sheldon remains unnecessary for the directly managed shell hooks. System
package-source switching through LinuxMirrors remains an explicit host
administration task, separate from user-level mirror selection and bootstrap.

## Shared command history

Atuin hooks are enabled for interactive Nushell, Bash, and Zsh after ordinary
bootstrap. All shells search the same local history; new devices report
**sync pending activation** and can record/search offline. Hosted sync and
recognized-secret filtering are configured by default. Account activation and
history migration are deliberate device actions:

```text
dotfiles-history status
dotfiles-history first-device       # first account/device; browser setup for hosted Atuin
dotfiles-history join               # same account and encryption key on another device
dotfiles-history import             # show available formats; import nothing
dotfiles-history import bash --file /path/to/selected-history
dotfiles-history import zsh --file /path/to/selected-history
dotfiles-history import nu --file /path/to/selected-history.txt
dotfiles-history import nu-db --file /path/to/selected-history.sqlite3
dotfiles-history sync
```

Activation input is hidden; passwords and keys are never command arguments.
Keep the same key privately backed up for all devices. The importer uses each
native parser, filters in isolated staging, then preserves accepted command
metadata. Ordinary bootstrap never activates accounts or imports history.
Agent conversations, credentials and trust state stay outside this collection.
See [history setup and its native-shell limits](docs/SHARED_HISTORY.md) and
[isolated Linux evidence](docs/verification/shared-history.md). Native
macOS/WSL/Windows execution is recorded in their platform tickets, all of which
have now run; WSL2 ARM64 is unscheduled.

## Toolchain: pixi global

The pinned Pixi bootstrap installs under `~/.pixi/bin`. Common tools are
declared once in `deployment/common-tools.tsv` and rendered as per-tool
conda-forge environments in `~/.config/dotfiles/pixi-global.toml`. Bootstrap
merges owned entries into the device's Pixi registry, preserving unrelated
environments, extra dependencies/exposures, and channels, then runs sync.
RTK uses package `rtk-cli` and exposes `rtk`; Tailspin exposes `tspin` and
includes `less`. Bun and Node are common defaults. Rclone is also a common
default, with a managed `pvc:` SFTP overlay and `pvc-pull`, `pvc-push`, and
`pvc-ls` shortcuts, except on the t9k profile whose host is the `pvc:` endpoint
itself; see [managed rclone](docs/RCLONE.md). Python/pip and uv
discover the rendered TUNA configuration. Pixi resolves conda-forge, bioconda, and
pytorch through the rendered TUNA mirrors; nvidia stays upstream to keep
`pixi search` usable.

Pixi global has no lockfile. Exact direct pins are enforced, while solver-selected
builds and transitive dependencies can drift. Update source pins deliberately
and rerun validation; an unqualified global update is not the maintained update
path. Chezmoi and the lightweight Rustup manager use checksum-verified pinned
upstream assets. Rustup installs no compiler toolchain by default.

Bioinformatics, GPU, desktop, and additional developer tools remain discoverable
under `deployment/inventory`; they are opt-in rather than common defaults.
Worktrunk is a common Unix tool: the `wt` command is the shared worktree
manager for the agents, and native Windows excludes it because `wt` names
Windows Terminal there. See [worktrunk](docs/WORKTRUNK.md).
Native Windows bootstrap exceptions and execution are supplied by ticket 11;
Unix-only conda entries are excluded from its desired manifest.

Select whole optional bundles explicitly:

```bash
bash bootstrap.sh --profile linux-remote-compute --bundles bio,gpu --plan
bash bootstrap.sh --profile linux-workstation --bundles developer,developer-portable
bash bootstrap.sh --profile macos-workstation --bundles developer-portable
```

`--bundles none` is the default. Invalid names and unsupported whole-bundle
targets fail before creating state. Every selected tool has its own pinned Pixi
environment and exposed command. Herdr/Zellij settings accompany `developer`,
and `fetchChromSizes` accompanies `bio`. Reapplying with fewer bundles preserves
previous installations. Read [bundle inventory](deployment/inventory/README.md)
for target support, host prerequisites, and retained setup-on-use capabilities.

Env vars and configs only ever reference binaries that this manifest (or a
bootstrap step) installs — see the matching invariant in `AGENTS.md`.

macOS adopts compatible common command groups already on the device, then
tries Homebrew formulas before falling back to the exact Pixi catalog pins.
Linux, WSL, and native Windows use Pixi, then declared native releases.
`deployment/installer-tools.tsv` owns the macOS formula candidates, version
floors, and the Ghostty cask selected by the `desktop` bundle. Homebrew comes
from the device. Its installs require the real account home. Selected macOS
commands have regular launchers under `~/.local/bin`, so existing Pixi entries
can be retained safely during migration. See the
[installer order](docs/adr/0008-installer-order.md).

## Desktop proxy (Clash Verge)

The macOS Clash Verge Rev app keeps its routing policy in reference copies
under `clash/`: the global merge config, the per-profile rule and group
editors, and the per-profile script enhancement. The script owns the final
catch-all, because the rule editor appends behind the subscription's own
catch-all and deletes rules by exact string. The owned fallback is the single
final `MATCH` rule and routes to the `兜底` group. See
[the desktop proxy](docs/CLASH.md) for the pipeline, the invariant, and the
offline regression (`node --test clash/tests/`).

## Coding agents

| Agent | Managed file(s) | Local-only / secrets | Notes |
| --- | --- | --- | --- |
| **Claude Code** | merged `~/.claude/settings.json`, owned MCP in `~/.claude.json` | OAuth fields, plugins, hooks, statusline, `settings.local.json` | Magpie gateway at `127.0.0.1:3425`, model `group/conductor`; CodeGraph stdio enabled; T9K workarounds → `docs/CLAUDE_SETUP_T9K.md` |
| **Codex** | `~/.codex/config.toml` | `auth.json`, per-project trust, hook hashes | providers use `env_key` (`DEEPSEEK_API_KEY`, `OMNIROUTE_API_KEY`) — no tokens in the file; codegraph MCP included; resume a thread with `dotfiles-codex-resume`, which keeps its saved provider, model, and effort |
| **kimi-code** | merged `~/.kimi-code/config.toml`, `tui.toml`, owned `mcp.json` entry | `credentials/`, `oauth/`, sessions | key default from `KIMI_API_KEY`; `kimi login` per host; CodeGraph stdio enabled |
| **pi** | `~/.pi/agent/settings.json`; `models.json` is Magpie-owned | `auth.json` (MiniMax key), `sessions/`, `trust.json` | Magpie provider, model `group/workhorse`; Magpie generates `models.json`; `pi auth login` per host |
| **opencode** | `~/.config/opencode/opencode.jsonc` | plugins, local auth/state | pinned OpenCode2 schema; CodeGraph MCP, no dotfiles-managed proxy providers; remote profile ignores update events; `dotfiles-opencode` gives the client and the background service it starts the managed proxy route |
| **MiniMax Code** | merged `~/.minimax/AGENTS.md` | runtime state under `~/.minimax`; permission history under `~/.local/state/dotfiles/mcode-permissions`; vendor installer releases under `~/.minimax-code` and install logs | frozen Bun project exposing `mcode`; instructions deployed, skill discovery not declared; managed hooks record permission prompts and their outcomes |
| **Qoder** | merged `~/.qoder/AGENTS.md` | login/session under `~/.qoder` | native release pin with manifest SHA-256 verification; `qoder` and `qodercli` launchers |
| **dsh** | frozen Bun project; DSH profile under `~/.dsh` | profile state, credentials, sessions | version and Node floor come from `deployment/agents/providers.tsv`; Magpie route in `group/workhorse`; the official `llm-deepseek` row stays intact |
| **dsh-tui** | frozen Bun project; `dsh-tui` and `dst` launchers | `~/.dsh-tui/settings.json` stays device-owned | version and Node floor come from the provider catalog; reads the DSH profile; `pnpm` is a managed common tool |
| **Command Code** | frozen Bun project; `commandcode`, `command-code`, `cmdc` launchers | login/session and any BYOK keys stay device-owned; the GOAT hosted plan authenticates per host | open-model coding agent; version and Node floor come from the provider catalog; hosted billing is separate from Magpie; upstream `cmd` is left unmanaged so it cannot shadow `cmd.exe` on Windows |
| **herdr** | `~/.config/herdr/config.toml` (catppuccin theme, `default_shell = "nu-login"`, `shell_mode = "non_login"`) | logs, sockets, `session.json`, `.plugins.lock`, release notes | agent terminal multiplexer/server (Rust, v0.9); binary from the pixi manifest (+ its self-updater in `~/.local/bin`); `herdr plugin install` state stays local |

All ten clients install by default through a per-agent provider chain. macOS
tries Homebrew first and adopts a formula or cask at or above the catalog floor;
a missing or below-floor package falls back to the frozen Bun project. Linux,
WSL, and native Windows use Bun, and Qoder keeps its pinned native release
manifest. The Codex exact-match exception is now a floor, so a newer Homebrew
Codex is adopted. `--agents none` or `--agents codex,qoder` controls installation
without removing omitted clients; CodeGraph remains a default independent of
selection. Both managed launchers point at the selected provider's executable
and are revalidated on every apply; the frozen Bun project stays on disk as the
offline fallback. Codex also has a parallel Pixi-managed copy from
`deployment/common-tools.tsv`; it is a fallback/diagnostic installation, while
the provider launcher remains primary and the two pins are checked for drift.
Qoder's verified archive installs under `~/.qoder` with
managed `qoder`/`qodercli` launchers. The existing global Bun registry remains
intact. `dotfiles-agents install|update|status` wraps selection, pin refresh,
lock regeneration, reinstallation, and provider/version reporting. See
[agent installation](docs/AGENT_INSTALLATION.md),
[ADR 0011](docs/adr/0011-agent-provider-chain.md), and the
[device version overrides](docs/adr/0010-device-version-overrides.md).

Herdr integrations are installed or repaired for the selected managed agents
after the agent step, and Herdr's own skill is generated into the shared tree.
The shared skill library is one catalog with `auto` and the `caveman` and `lark`
tags; the four design skills and the lark documentation cluster are in the
default set, and `find-skills` is disabled. The 58-skill pstack suite and
`fast-anything` are automatic too: pstack's two same-named skills stay with the
reviewed rows that own those names, and `fast-anything` supplies instructions
for a CLI the device installs separately. Claude and MiniMax receive filtered
copies, the shared-tree
clients read the same profile, and a managed inventory prunes only what the
deployment wrote. The measured review gate and the client matrix are in
[skill review](docs/SKILL_REVIEW.md). The filtered research analysis subset —
17 K-Dense skills for single-cell, variant interpretation, and bioinformatics
deep learning, with three isolated environments — is in
[research analysis skills](docs/RESEARCH_SKILLS.md). The optional
`archify-figures` skill deploys only Archify's workflow renderer for
presentation and Nature-style journal figures; it tracks Archify's pinned
upstream commit and passes an offline export smoke check on refresh. See
[ADR 0012](docs/adr/0012-herdr-owned-integrations.md) and
[ADR 0013](docs/adr/0013-single-owner-skill-library.md). Legacy clients and
optional integrations remain documented under `deployment/inventory`.
Runtime configs merge through the public bootstrap, retaining existing settings
and authentication. [Client settings](docs/AGENT_SETTINGS.md) describes ownership,
CodeGraph discovery, and the checks for indexed and unindexed projects.

[Worktrunk](docs/WORKTRUNK.md) gives the agents one shared worktree model: the
`wt` command is a common tool on Unix hosts, its upstream skill reaches every
client through the shared skill library, and the Claude Code, Codex, opencode
and pi plugins report which worktree an agent is using. Native Windows keeps
the name for Windows Terminal and deploys neither the command nor the plugins.

### Model gateway

Magpie is the model gateway this deployment runs on `127.0.0.1:3425`. The
repository owns the intent in `deployment/magpie/`: the model providers, the
model ids, the routing groups, which agent sees which group, the per-agent
picked models, and the pinned plugins. Magpie owns the credentials, the
accounts, the usage store, and the generated agent files.

```bash
bash bootstrap.sh --plan | grep magpie    # what the run would do
dotfiles-magpie status                    # gateway, plugins, providers, groups, visibility, picks
dotfiles-magpie providers                 # the catalog and its credential sources
dotfiles-magpie test                      # one small completion per model role
```

The gateway step runs by default on macOS, Linux, and WSL and is turned off with
`--no-magpie` or `DOTFILES_MAGPIE=false`. macOS adopts the Homebrew cask when it
is present; app-absent macOS, Linux, and WSL use the pinned native CLI. Native
Windows installs the CLI only and does not wire or start a gateway. Claude Code
runs on `group/conductor`: Codex GPT-6.1 Sol at medium, then the paid OpenAI API's
GPT-6.1 Sol, then Kimi
K3.1 Pro at max. `group/openai-stack` keeps GPT-6.1 Terra for manual use. Pi
and `dsh` run on `group/workhorse` (MiniMax and DeepSeek, both at max). The
deployment writes the separate Magpie profile `~/.codex/magpie.config.toml`
(mode 0600), which only `codex -p magpie` uses; plain `codex` keeps its own
ChatGPT Pro configuration, which the deployment never writes. Provider
credentials are read from the stores that already hold them; the Kimi Code
China plan key lives in `~/.config/dotfiles/magpie.env` as
`KIMI_CODE_CN_API_KEY` (mode 0600). The Zed provider plugin is pinned and
installed, and its browser sign-in stays the operator's step. See
[Magpie](docs/MAGPIE.md) and
[ADR 0014](docs/adr/0014-magpie-owns-the-model-gateway.md).

### Caveman skills

Caveman is available only through standalone skills. The repository does not
install, configure, start, stop, or health-check the Caveman CLI or gateway.
Fresh homes receive no gateway configuration; existing device-side `~/.caveman`
state is left untouched. See [Caveman skills](docs/CAVEMAN.md) for selection and
voice activation.

Inside interactive Herdr shells, Codex launches through `codex-herdr` (health
preflight plus `with-proxy codex --no-daemon`) so its hooks inherit the pane
identity; a restore of a saved thread runs through the managed resume command
instead, so the thread keeps its own provider, model, and reasoning effort.
Non-interactive `with-proxy codex exec` keeps the shared daemon.
After a reboot, `dotfiles-host-up up` chains links, proxy, the Codex
daemon, and health; `up --restore` adds the saved Herdr workspace/agents. See
[host bring-up](docs/HOST_UP.md).
See [herdr](docs/HERDR.md).

Common pattern: **config in git, credentials on the host** — auth flows run
per host (`claude` login / env token, `codex login`, `kimi login`,
`pi auth login`).

Shared instructions and the fetched skill library deploy by default,
including with `--agents none` and `--apply-only`. One owned source produces
regular shared files and Claude's discovery adapter. Managed instruction blocks
preserve device-specific text; unrelated skills and built-ins remain intact.
See [agent payloads](docs/AGENT_PAYLOAD.md) for discovery, ownership, prerequisite
setup on use, and offline checks.

## Device-owned versions

The repository catalogs own the default version of every managed component.
A device may own a different version of the components it runs; the entry
lives in `~/.config/dotfiles/versions.tsv`, which the deployment reads and
never writes:

```text
agent|<name>|<exact version>     coding client, npm or native
tool|<package>|<exact version>    Pixi-managed command
cli|<name>|<minimum version>      installer-owned command
```

An `agent` entry installs that client from a device-owned manifest and lock,
so the frozen-install property is kept and the repository lock returns when
the entry is removed. A `tool` entry replaces that package's specification in
the merged Pixi registry. A `cli` entry raises the floor the device accepts
from its installer. The plan reports every effective override with the
catalog default it replaces. Atuin and the bootstrap managers keep their
repository pins. See
[ADR 0010](docs/adr/0010-device-version-overrides.md) and the
[deployment boundary](docs/DEPLOYMENT_BOUNDARY.md#device-owned-version-overrides).

## Validating on a simulated host

```bash
# Existing chezmoi can be supplied without installing into the current host.
simulated_home=$(mktemp -d /tmp/dotfiles-sim.XXXXXX)
DOTFILES_CHEZMOI_BIN=$(command -v chezmoi) bash bootstrap.sh \
  --source "$PWD" --home "$simulated_home" --class t9k --apply-only
eza --all "$simulated_home"
rm -rf "$simulated_home"

# Automated acceptance checks (no network or real account operations).
DOTFILES_TEST_CHEZMOI=$(command -v chezmoi) python3 -m unittest discover -s tests -v

# Separate real Linux network installation and harmless CLI diagnostics.
DOTFILES_TEST_INSTALL=1 python3 -m unittest discover -s tests -p test_common_install.py -v
```

The [Ubuntu Docker gate](docs/validation/t9k-docker.md) verifies the full default
remote-compute stack on Ubuntu 20.04 and 24.04, including fresh installation,
reapplication, real runtime checks and a skip audit. Its recorded results label
amd64 emulation and distinguish Docker compatibility from native T9K evidence.

## Maintenance

Optional [device-local hooks and mirrors](docs/SHARED_SHELL_SETTINGS.md) preserve
machine preferences without changing managed files. Skill versions deploy from
a [reviewed commit/checksum lock](docs/AGENT_PAYLOAD.md). The Linux CI workflow
requires runtime prerequisites for core checks; network installation checks
are a separate manual job. See [recovery](docs/RECOVERY.md) before deploying
over an existing configured home.

Fold any shared host-side config change back into the source file, validate on the
simulated host, then commit with the `[tag]: message` convention (tags:
`chore shell bash nu zsh claude agents codex devops direnv conda clash`) —
full workflow, invariants and secret rules in [AGENTS.md](AGENTS.md).

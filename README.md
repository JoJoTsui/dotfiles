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

Clone the repository, then run one command from its root.

```sh
git clone https://github.com/JoJoTsui/dotfiles.git
cd dotfiles
```

The scripts run directly in your shell. You can also install one client
first and ask it to help with the remaining steps.

| Goal | Linux, macOS or WSL | Windows PowerShell |
| --- | --- | --- |
| Install and configure only Pi | `bash bootstrap.sh --starter pi` | `.\bootstrap.ps1 -Starter pi` |
| Install and configure only OpenCode | `bash bootstrap.sh --starter opencode` | `.\bootstrap.ps1 -Starter opencode` |
| Full setup | `bash bootstrap.sh` | `.\bootstrap.ps1` |
| Full setup with clients when Pixi lacks the Codex pin | `bash bootstrap.sh --skip-pixi-codex` | `.\bootstrap.ps1 -SkipPixiCodex` |
| Full setup without agent packages or settings | `bash bootstrap.sh --without-agents` | `.\bootstrap.ps1 -WithoutAgents` |
| Reapply this device's profile and bundles | `bash bootstrap.sh --incremental` | `.\bootstrap.ps1 -Incremental` |
| Refresh only Yazi settings and previews | `bash bootstrap.sh --incremental --area yazi` | `.\bootstrap.ps1 -Incremental -Area yazi` |

Append `--plan` or `-Plan` to preview any row without writing files. A
starter prints the launcher path. Run it from the checkout and sign in to
your chosen provider. A new device still needs a full setup before its
first incremental run. See [starter and incremental setup](docs/NEW_HOST_SETUP.md#start-with-one-client)
for examples, including `git` and `starship` refreshes.

For a full setup with clients and no [Magpie gateway](#model-gateway),
add `--no-magpie`. On Windows `-NoMagpie` skips the Magpie CLI.
To inspect a compute profile or rehearse a file deployment, run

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
PowerShell 5.1 or newer. It provides Nushell, Git Bash and
[Starship launchers for PowerShell and CMD](docs/WINDOWS_STARSHIP.md).
The `desktop` bundle manages [Windows Terminal](docs/WINDOWS_DEPLOYMENT.md#windows-terminal)
on native Windows and [Orca preferences](docs/ORCA.md#catppuccin-terminal-colors)
on Windows, macOS and Linux workstations. See
[Orca on Windows](docs/ORCA.md#ssh-and-wsl-hosts-in-the-windows-app) for
remote SSH projects and local WSL 2 hosts. Windows and macOS workstations
also get the [Ego Lite launcher, shortcuts and companion skill](docs/EGO_LITE.md).
Install the GUI separately with `dotfiles-ego-lite install`.

To [set up one app](docs/COLLABORATION_HOST.md#set-up-one-app), choose
`dot`, `ego-lite`, or `tailscale`. Preview the command with `plan`, use
`install` to add missing components, then run `status`.

| Host | Example |
| --- | --- |
| Windows x64 | `.\deployment\collaboration.ps1 -Action plan -Only dot` |
| macOS | `bash deployment/collaboration.sh plan --only ego-lite` |
| Native Linux, Tailscale only | `bash deployment/collaboration.sh plan --only tailscale` |

Choose [Feishu, Dot and Orca collaboration](docs/COLLABORATION_HOST.md)
separately. Run `.\deployment\collaboration.ps1 -Action install` on
Windows x64 or `bash deployment/collaboration.sh install` on an Apple
silicon Mac. Each command prepares Magpie GUI first, then Orca, ChatGPT
and Feishu. Windows receives the private DMs. Both commands also prepare
Ego Lite support. Add `-WithEgoLite` on Windows or `--with-ego-lite` on
Mac to install or reuse the browser during setup. To set up just the
launcher and skill, use the [Ego Lite area](docs/EGO_LITE.md#prepare-the-launcher-and-skill).

From a local Orca chat, [send to your paired Feishu DM or Dot](docs/ORCA.md#start-from-an-orca-chat).
To read Feishu documents and chat history, [prepare Lark CLI](docs/COLLABORATION_HOST.md#prepare-lark-cli)
and authorize your user separately.

Use `--apply-only` for configuration validation. Follow the
[new-host setup guide](docs/NEW_HOST_SETUP.md) for installation, activation,
verification, and updates.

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
| `t9kJobs` | `DOTFILES_T9K_JOBS` | enabled by the T9K preset |
| `bundles` | `DOTFILES_BUNDLES` | no optional bundles |
| `agentSelection` | `DOTFILES_AGENT_SELECTION` | bootstrap records the selected clients |
| `withoutAgents` | `DOTFILES_WITHOUT_AGENTS` | bootstrap records `--without-agents` |
| `skipPixiCodex` | `DOTFILES_SKIP_PIXI_CODEX` | bootstrap records `--skip-pixi-codex` |
| `magpieEnabled` | `DOTFILES_MAGPIE_ENABLED` | bootstrap records whether the gateway or CLI was selected |
| `proxyUrl` | `HTTP_PROXY_URL` | `http://127.0.0.1:7890`; static value for the vscode-server setting — the shell helpers probe the port instead |
| `mirror` | `DOTFILES_MIRROR` | [`tuna` regional mirrors](docs/MIRRORS.md) or `upstream`. Ubuntu APT and WinGet use separate system commands |
| `kimiApiKey` | `KIMI_API_KEY` | `REPLACE_ME` |
| `mihomoSubscriptionUrl` | `MIHOMO_SUBSCRIPTION_URL` | `REPLACE_ME` |

For headless Mihomo, the preferred multi-subscription setup is the ignored,
device-only `dot_local/share/dotfiles/proxy/secrets/subscriptions.tsv` catalog;
the template value above is only its legacy single-URL fallback. See
[headless proxy](docs/PROXY.md) for primary/fallback ordering and the US/Japan
switch. Real subscription URLs never belong in the source index.

## Layout (chezmoi source state)

Edit the `dot_*` source for managed home files. Chezmoi renders `.tmpl` sources
and applies the result in copy mode. Keep authentication and credential files
on the device.

- Bootstrap resolves profiles and applies installation policy. See the
  [deployment contract](docs/DEPLOYMENT_BOUNDARY.md).
- Shared shell defaults live in [`.chezmoidata.toml`](.chezmoidata.toml).
- The [payload catalog](deployment/agent-payload/targets.tsv) maps resources
  copied by bootstrap, including shared agent instructions and skills.
- Use the [deployment tests](tests/test_deployment.py) to see what a public
  apply creates or preserves in a disposable home.

## Shells

Nushell is the preferred interactive shell. Set `DOTFILES_SECONDARY_SHELL=1`
to keep the account shell during login. For agent sessions, shell overrides,
and completion recovery, see [shared shell settings](docs/SHARED_SHELL_SETTINGS.md).

[Catppuccin Mocha](docs/CATPPUCCIN.md) is the default terminal palette.
[Yazi](docs/YAZI.md) and its preview tools are common across all platforms.
Run `ya env` in the terminal where you use Yazi to diagnose a missing preview.

Use `logs --print file.log` for unpaged output. Atuin owns Ctrl-R, and optional
unified utilities use `coreutils <command>`. System package-source changes
remain explicit host administration.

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

Use `--plan` to inspect the target's packages and exposed commands. The
[common catalog](deployment/common-tools.tsv) and
[bundle catalog](deployment/bundle-tools.tsv) own the declared pins.

The Pixi runtime registry belongs to the device. Bootstrap merges the managed
entries and preserves custom entries. Reducing bundle selection retains
existing installs. Direct versions are pinned. Solver-selected builds and
transitive dependencies can drift. Use the
[version update workflow](docs/verification/updates.md) to change pins.

All targets expose `ast-grep` for structural search. The short name `sg`
stays available to the system. For example, this query finds calls across
line breaks without matching comments.

```bash
ast-grep run -l python -p 'subprocess.run($$$ARGS)' deployment/update_skills.py
```

Linux, WSL and macOS include ShellCheck and shfmt for
[`dotfiles-dev-check shell`](docs/DEV_CHECKS.md).
Common defaults include the former portable CLI packages on their declared
platforms. `developer-portable` remains a compatibility/configuration selector
and adds no package rows. Select whole optional bundles explicitly:

```bash
bash bootstrap.sh --profile linux-remote-compute --bundles bio,gpu --plan
bash bootstrap.sh --profile linux-workstation --bundles bio,bio-extra,developer,developer-portable
bash bootstrap.sh --profile macos-workstation --bundles developer-portable
```

`bio-extra` adds the DuckDB CLI, Salmon, Sambamba, KMC, GDC Client and managed
curl on Linux and WSL. The existing `duckdb-python` command remains available
without the bundle. `--bundles none` is the
default. Check the [bundle inventory](deployment/inventory/README.md) for
supported targets and prerequisites. The common Rustup setup leaves compiler installation to the
user. Use the [native Windows guide](docs/WINDOWS_DEPLOYMENT.md) for that
adapter's setup.

On macOS, bootstrap can use the device's Homebrew from an authorized
account-home apply. See [installer order](docs/adr/0008-installer-order.md)
for adoption and fallback.

## Desktop proxy (Clash Verge)

The macOS Clash Verge Rev app keeps its routing policy in reference copies
under `clash/`: the global merge config, the per-profile rule and group
editors, and the per-profile script enhancement. The script owns the final
catch-all, because the rule editor appends behind the subscription's own
catch-all and deletes rules by exact string. The owned fallback is the single
final `MATCH` rule and routes to the `兜底` group. See
[the desktop proxy](docs/CLASH.md) for the pipeline, the invariant, and the
offline regression (`node --test clash/tests/`).

## BIOxAI development and research

Run `dotfiles-dev-check status` in a project to see which tools it can use.
Preview checks with `dotfiles-dev-check --plan python src` or
`dotfiles-dev-check --plan rust .`. See [development checks](docs/DEV_CHECKS.md)
for supported languages and tool ownership.

Agents consult [BIOXAI.md](deployment/agent-payload/BIOXAI.md) for libraries,
model validation and figures. Model architecture, training, data representation,
and scientific evaluation load the scoped
[BIOXAI_MODELS.md](deployment/agent-payload/BIOXAI_MODELS.md) guide on demand.
Keep project dependencies in their lockfiles. For standalone work,
[research environments](docs/RESEARCH_SKILLS.md#environments) let you add
`intervals`, `figures`, `transformers` (CPU) or `atac` independently.
For streaming tables, interactive pivots and local document extraction, see
[Polars, Perspective and Xberg](docs/RESEARCH_SKILLS.md#polars-perspective-and-xberg).
The [library scan](docs/BIOXAI_LIBRARY_SCAN.md) records focused additions for
genomics, single-cell and transformer training, and the checks before adopting
them.

Use the [collaboration guide](deployment/agent-payload/COLLABORATION.md) to
ask an idle Herdr agent for a review or exchange local notes across clients
with `dotfiles-handoff`. See the [transport choices](docs/AGENT_COLLABORATION.md)
and [incremental T9K rollout](docs/LEGACY_APPLY.md#bioxai-commands-and-guides).

## Coding agents

Run `bash bootstrap.sh --plan` (or `./bootstrap.ps1 -Plan` on Windows) to
inspect the client installation for this host. The
[provider catalog](deployment/agents/providers.tsv) declares commands, versions,
provider order, and each agent's `enabled` switch. The shipped switches turn
`kimi`, `qoder`, and `commandcode` off while leaving the rest on; flip one
field to `yes` to restore it. The same `enabled` column switches always-installed
tools such as `codegraph`, `fast-anything`, and `pnpm`; agent updates refresh
enabled tools and selected agents' client and MCP targets, while switched-off
tools and disabled skills stay untouched. Agent-related common tools in
`deployment/common-tools.tsv` (`graphify`, `worktrunk`, and `herdr`) have the
same `enabled` switch and are reconciled through Pixi during an update only
when enabled. Use `--agents none` or an explicit list such as
`--agents codex,pi` to control a run. Omitted clients keep their settings and
local state. See [agent installation](docs/AGENT_INSTALLATION.md) for
selection, updates, and launchers, and [client settings](docs/AGENT_SETTINGS.md)
for configuration and credential ownership. [Claude on T9K](docs/CLAUDE_SETUP_T9K.md)
covers watcher errors and legacy state recovery.

Herdr integrations are installed or repaired for the selected managed agents
after the agent step, and Herdr's own skill is generated into the shared tree.
The shared skill library is one catalog with `auto` and the `caveman` and `lark`
tags; the four design skills and the Lark document and messaging skills are in the
default set, and `find-skills` is disabled. The
[skill catalog](deployment/skills.tsv) lists the pstack selections,
`fast-anything`, which supplies instructions for its companion CLI, and each
skill's `enabled` switch, which keeps a disabled skill and its CLI out of
deployment, fetch, and refresh.
Claude and MiniMax receive filtered
copies, the shared-tree
clients read the same profile, and a managed inventory prunes only what the
deployment wrote. The measured review gate and the client matrix are in
[skill review](docs/SKILL_REVIEW.md). Maintainers can also run an
[opt-in offline SkillSpector scan](docs/SKILL_REVIEW.md#offline-skillspector-review)
on a staged public skill. See [research analysis skills](docs/RESEARCH_SKILLS.md)
for the 24 selected K-Dense skills and their optional environments. The optional
`archify-figures` skill deploys only Archify's workflow renderer for
presentation and Nature-style journal figures; it tracks Archify's pinned
upstream commit and passes an offline export smoke check on refresh. See
[ADR 0012](docs/adr/0012-herdr-owned-integrations.md) and
[ADR 0013](docs/adr/0013-single-owner-skill-library.md). Legacy clients and
optional integrations remain documented under `deployment/inventory`.
Runtime configs merge through the public bootstrap, retaining existing settings
and authentication. [Client settings](docs/AGENT_SETTINGS.md) describes ownership,
CodeGraph discovery, and the checks for indexed and unindexed projects.

[GitHub CLI](docs/AGENT_PAYLOAD.md#choose-a-skill) ships with a `gh` skill
for routine work on the owner's `jojotsui` repositories.
[Worktrunk](docs/WORKTRUNK.md) gives the agents one shared worktree model: the
`wt` command is a common tool on Unix hosts, its upstream skill reaches every
client through the shared skill library, and the Claude Code, Codex, opencode
and pi plugins report which worktree an agent is using. Native Windows keeps
the name for Windows Terminal and deploys neither the command nor the plugins.
In managed Unix shells, [merge cleanup](docs/WORKTRUNK.md#archive-and-clean-up-a-merged-task)
verifies a local archive tag before Worktrunk removes the task worktree.

### Model gateway

Magpie is the model gateway this deployment runs on `127.0.0.1:3425`. The
repository owns the intent in `deployment/magpie/`: the model providers, the
model ids, the routing groups, which agent sees which group, the per-agent
picked models, and the pinned plugins. Magpie owns the credentials, the
accounts, the usage store, and the generated agent files.

```bash
bash bootstrap.sh --plan | grep magpie    # what the run would do
dotfiles-magpie status                    # gateway, plugins, providers, groups, visibility, picks
dotfiles-magpie routes mcode              # declared worker and reviewer
dotfiles-magpie ask plan                  # preview a review route without sending text
dotfiles-magpie providers                 # the catalog and its credential sources
dotfiles-magpie test                      # one small completion per model role
```

The [daily routes](docs/MAGPIE.md#supervision-paired-strong-and-cheap-routes)
use DeepSeek V4.1 Flash via MiniMax, then via OpenCode Go, for work and helper
subagents. MiniMax Code and Claude Code keep a workhorse main loop with native
advisor review on the unified advisor route; OpenCode and the Codex Magpie
profile run their main session on the advisor route and delegate bounded work
to a workhorse child. Every wired agent sees the routes; Pi, DSH and other
sessions without a pair can also use
[one-shot consultation](docs/MAGPIE.md#one-shot-consultation).

The gateway step runs by default on macOS, Linux, and WSL. Use `--no-magpie`
or `DOTFILES_MAGPIE=false` to skip it. Windows bootstrap installs the CLI.
The [collaboration command](docs/COLLABORATION_HOST.md#windows-x64)
adds the Windows GUI on request.
Use `dotfiles-magpie status` for current model routes. Each provider row in
[deployment/magpie/providers.tsv](deployment/magpie/providers.tsv) has an
`enabled` switch: `no` disables the provider in Magpie and hides all of its
models from groups, picks, visibility and contexts, while `yes` restores them.
The shipped Kimi and Zed rows are `no`. `codex -p magpie` uses
the separate `~/.codex/magpie.config.toml` (mode 0600). Plain Codex keeps its
device-owned configuration. Provider credentials are read from the stores that
already hold them. The Kimi Code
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

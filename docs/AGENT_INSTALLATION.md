# Coding agent installation

To bootstrap a bare machine with one configured client, use the
[starter commands](NEW_HOST_SETUP.md#start-with-one-client). The starter
uses the selected Bun project and its checked-in lock, honoring existing
device version overrides where supported. It skips the Unix latest-version
lookup and shared skill, MCP and gateway setup. A preview checks whether
runtime files exist. Installation checks their versions and can supply
missing or incompatible runtimes under `~/.local/share/dotfiles/starter`
without replacing shared Node or Bun binaries. Explicit binary overrides
must meet the existing runtime requirements.
On Windows the installer also finds or installs Git Bash for Pi.
The client is available by its printed path without restarting the shell.

For a full setup that skips all agent installation and settings, use
`--without-agents` or `-WithoutAgents`. See [deployment scope](DEPLOYMENT_BOUNDARY.md#deployment-scope)
for the distinction from the client selector below.

Ordinary bootstrap installs the enabled agents declared in
`deployment/agents/providers.tsv`. With the shipped switches that is pi,
OpenCode, Claude Code, Codex, MiniMax Code, dsh, and dsh-tui through frozen Bun
projects, plus the independent CodeGraph, fast-anything, and pnpm tools. The
`enabled` column is each agent's quick switch, with the same yes/no shape as
the Magpie provider catalog. The shipped `kimi`, `qoder`, and `commandcode`
records are `no`, so they stay in the catalog but are skipped by the default
`all` selection, plan, installation, and updates; during bootstrap the selected
agents also gate Magpie wiring. Flipping that one field to `yes` restores them.
Explicit `--agents` names still select a switched-off agent for a deliberate
deployment.

`--agents all`, `--agents none`, or a comma-separated list selects which
client executables to install. Names are `kimi`, `pi`, `opencode`, `claude`,
`codex`, `minimax`, `dsh`, `dsh-tui`, `qoder`, and `commandcode`;
`kimi-code`, `claude-code`, and `minimax-code` are accepted aliases. Repeated
names are deduplicated in catalog order. Flags override `DOTFILES_AGENTS`.
Unknown/empty/mixed all-or-none selections fail before writing files. Turning
an agent switch off never uninstalls an existing client or removes its local
state; it only stops deploying it by default.

Codex also has a parallel Pixi-managed installation declared in
`deployment/common-tools.tsv`. The provider catalog owns the version; the common
catalog mirrors it and the version checker rejects drift. The selected provider
launcher remains primary, so the Pixi copy is an independent fallback and
diagnostic installation rather than a second PATH winner: the common installer
does not expose a launcher for a command a selected agent owns, and it keeps the
Pixi binary under `$PIXI_HOME/bin` as the fallback. Use
`dotfiles-agents update codex` to move both managed pins; `codex update` or a
manual `bun install -g @openai/codex` changes only device-local Bun state and is
not the repository update path.

If conda-forge lacks that pin, add `--skip-pixi-codex` or `-SkipPixiCodex`.
The installer leaves an existing Pixi Codex environment alone. A full
deployment saves this choice. An incremental deployment accepts the same
flag for one run and leaves the saved choice intact.

The two DeepSeek Harness agents are ordinary managed agents. Their package
pins, Node floors, exposed commands, and lockfiles come from
`deployment/agents/providers.tsv`; do not duplicate those versions in this
document. Neither agent has a Herdr integration kind or trusts a lifecycle
script. The TUI bootstraps its own profile on first run, delegating profile
plugin installs to pnpm, so the provider catalog installs a real `pnpm` from
a frozen Bun project (its trusted postinstall installs the native binary);
no Pixi or Homebrew pnpm is needed.

On Unix, only the `dsh-tui` and `dst` launchers prepend the managed DSH
project's `~/.bun/managed/dsh/node_modules/.bin` to PATH, ahead of the managed
Node/Bun directories. The headless adapter resolves DSH by following the first
`dsh` on PATH to a JavaScript entry; the managed `~/.local/bin/dsh` launcher is
a shell script that execs that shim, so the adapter rejects it as the first
candidate. Prepending the DSH project's bin puts the genuine `dsh` JS entry
first while Node/Bun tools stay resolvable. An explicit `DSH_TUI_CLI_DSH_BIN`
is left untouched and still takes precedence, and when DSH is not installed the
prepended directory simply holds no `dsh`, leaving other PATH entries available
for discovery. No other agent launcher changes, and the Windows `.cmd`
launchers already point directly at JavaScript.

This fixes discovery only. Headless automation still depends on the installed
TUI adapter's own `dst cli capabilities --json` verdict. The deployment reports
`validated`, `unvalidated`, or `unknown` separately from installation and does
not bypass an upstream rejection. At the 2026-11-27 audit, the catalog-pinned
pair still reported `validated:false`; `dsh-tui run` therefore remains outside
headless acceptance until the adapter validates the pinned DSH runtime.

`dst dsh <args...>` is a separate native DSH passthrough. It does not use the
automation adapter's version gate or provide its JSON automation contract. An
isolated `dst dsh --profile headless --help` probe confirms that DSH starts; it
does not establish profile initialization, Magpie routing, or a successful
headless model request. See the upstream
[DSH TUI repository](https://github.com/ccch1mneyyy/dsh-TUI).

Ordinary bootstrap selects CodeGraph and fast-anything, including with
`--agents none`.
Installation never indexes a repository or uninstalls omitted clients.
Ordinary source application deploys configuration, shared instructions, and
portable skills independently of the agent selection. See
[agent payloads](AGENT_PAYLOAD.md) for discovery and ownership.

Fast Anything normally runs the platform binary from its frozen Bun package.
On Linux and WSL, the installer checks for a missing glibc version even when
the binary exits successfully. If it sees that loader diagnostic, it builds
the same CLI version from crates.io with `cargo install --locked`. The build
needs a C toolchain. It uses the managed Rustup stable toolchain when Rustup
is installed, or an available Cargo otherwise. The installer checks the binary
before publishing either launcher, caches it by version under the managed
project, and records `cargo` as the observed provider.
Run `dotfiles-agents update fast-anything` to repair just this CLI on Unix.
On native Windows, run `./bootstrap.ps1 -AgentUpdate -Agents fast-anything`.

```bash
bash bootstrap.sh --agents codex,kimi --plan
bash bootstrap.sh --agents none
# Install/update selected clients with an already available toolchain.
bash bootstrap.sh --agents-only --agents claude,codex,qoder
```

The managed `dotfiles-agents` command wraps the same boundary:

```bash
dotfiles-agents install all          # apply source, install selected agents
dotfiles-agents update claude,codex  # reinstall at the resolved version
dotfiles-agents pin-refresh all      # move the repository pins and locks
dotfiles-agents status               # show intent, last apply, and live command
```

`install` runs `bootstrap.sh --agents-only` (or `bootstrap.ps1` on native
Windows). `update` reinstalls the selection through the same boundary at the
version an install resolves; it never edits the repository, so keeping agents
current on a device produces no commits. `pin-refresh` is the explicit
maintainer transaction: it asks `deployment/update_versions.py propose-agents`
for the selected upstream versions, rewrites pins and regenerates Bun locks only
when a proposal exists, and then reinstalls, so the refreshed manifests and
locks can be reviewed and committed. Agent updates use the narrower
dispatch described below. Vendor self-updaters are not invoked.
On Unix, neither command requires manually removing Bun-global launcher links;
recognized links are backed up automatically, and a legacy symlink home is
prepared and routed to its canonical live tree.

The update report distinguishes changed Homebrew versions from packages that
were already current or not installed. The `pin-refresh` report likewise shows
old and new pins, agents already at their catalog pin, and device-owned agents
as `no repository update`. A device override is never advanced implicitly: to
run a newer overridden native release, change `~/.config/dotfiles/versions.tsv`
and reinstall that agent through the targeted boundary.

## Updating a client CLI

`dotfiles-agents update [selection]` reinstalls the selected agents at the
version an install resolves: the device override, then a hold from
`deployment/agents/resolution.tsv`, then the newest published release, then the
catalog pin. It never edits the repository, so updating agents on a device does
not produce commits. The device records what it accepted, and its manifest and
lock live under `~/.local/state/dotfiles/agents/<name>/`.

`dotfiles-agents pin-refresh [selection]` is the explicit maintainer
transaction: it proposes repository pin changes, refreshes the tracked locks
and reinstalls. Use it when the repository itself should move.

### Which version an install targets

`deployment/agents/resolution.tsv` declares, per agent, whether an install
resolves the newest published release. An install targets the first version
that applies:

1. the device's `agent|<name>|<exact version>` entry in
   `~/.config/dotfiles/versions.tsv`;
2. a `hold` from the resolution table, which keeps every device on one exact
   version;
3. the newest published release from the npm registry, when the row resolves
   `latest`;
4. the catalog version from `deployment/agents/providers.tsv`, with its tracked
   lock.

`latest` applies to Bun installs. Native releases use their verified manifests,
and Homebrew owns the version of an adopted command. The
[resolution table](../deployment/agents/resolution.tsv) documents its row
format. When the registry or its version is unavailable, the install reports
the fallback to the catalog pin.

A version that differs from the catalog pin is installed the way a device
override is: the manifest and its lock are generated once under
`~/.local/state/dotfiles/agents/<name>/` and installed frozen, so every later
install of that version is identical. The catalog pin and its tracked lock
return when the resolved version matches the pin again.
`~/.local/state/dotfiles/agents.lock.tsv` records the version the device
accepted, with the catalog pin as the floor. The plan never reaches the
network: it reports the override, then a hold, then the catalog pin.

The Unix adapter (`bootstrap.sh`, for Linux, macOS, and WSL) reads this table.
The native Windows adapter installs the catalog pin and does not read it.

A catalog pin ahead of the registry's `latest` tag — a prerelease, or a release
published under another tag — needs a `hold`; otherwise the next install moves
the device back to that tag.

## Experimental Bun runtime

[`deployment/agents/runtime.tsv`](../deployment/agents/runtime.tsv) is the
per-agent JavaScript runtime switch. It currently selects Bun for
`pi`, `codegraph`, `codex`, `fast-anything`, and `kimi`. With a `bun`
row, the Unix managed launchers execute the frozen package entrypoint through
the managed Bun runtime. Node stays installed first on `PATH` for package
installs, child Node shebangs, native dependencies, and lifecycle scripts.
Native providers and Homebrew adoptions keep their own runtime. Set a row to
`node` or remove it to restore the Node launcher. The native Windows adapter
keeps Node.

Keep `dsh`, `dsh-tui`, and `dst` on Node. DSH loads a native add-on that
requires V8 context symbols during profile startup. A version probe can pass
under Bun even when both `dsh --profile headless --help` and
`dst dsh --profile headless --help` fail.

The native package entrypoints for `opencode`, `claude`, and `pnpm` remain
direct executables because they ship compiled binaries rather than JavaScript
entrypoints. `minimax` stays on Node because its `better-sqlite3` native
dependency is unsupported under Bun. `commandcode` stays on Node because Bun
resolves its symlinked entrypoint and changes the command name printed by its
CLI.

The JavaScript syntax check in `dotfiles-dev-check` uses
`bun build --no-bundle --target=bun` and does not execute the file. Skill smoke
checks run with Bun when it is available and fall back to Node otherwise. The
repo-owned `archify-figures` overlay launcher and documented commands use Bun;
the script still runs when invoked explicitly with Node.

The managed launchers own `~/.bun/bin/<command>` and `~/.local/bin/<command>`.
Before writing a selected agent's launchers, the installer checks every target.
An unmarked regular file and a foreign symlink are still preserved and stop the
update. A Bun-global symlink into the selected package (including its
platform-specific companion package) is a previous installation of the same
client: the installer moves the link, not its target, into a private recovery
batch and then writes the managed regular launchers. The global package itself
stays device-owned, so an extra binary it provides remains available; removing
that package is optional cleanup, not a prerequisite. Bun's global installer
links into the same directory and refuses to replace an existing file, so
`bun add -g @anthropic-ai/claude-code` fails with `EEXIST`. The package still
lands in `~/.bun/install/global/node_modules`, where it can never run: the
managed launcher keeps the command. The deployment reports every leftover it
finds, and `dotfiles-agents status` lists each copy with its version, the
commands it would provide, and the optional command that removes it.

On Unix, `status` runs independent version probes concurrently and queries
Bun's global registry location once per report. The pin proposal command
also overlaps independent registry lookups, excluding device overrides.
Both use at most four workers and retain catalog order. A probe failure
stays visible in the status row. A failed registry request still stops
the proposal before any repository changes.

On the legacy T9K symlink home, a targeted `--agents-only` or `--agent-update`
run made through `dotfiles-agents` identifies the persistent live tree shared
by the core state links and uses that canonical tree as its home. It creates
missing managed roots in the live tree, links them into the account home, and
moves a conflicting file, directory, or symlink to a timestamped backup before
publishing the correct link. A full deployment and an explicit `--home` still
use the public copy-mode boundary and refuse these links. Topology changes are
recorded in
`~/.local/state/dotfiles/legacy-agent-links/<batch>/restore.tsv` as `path|backup`;
`NEW` marks a root that did not previously exist. Targeted legacy runs also
accept compatible newer Bun/Node runtimes while keeping the frozen agent
package pins. Launcher changes are recorded separately in
`~/.local/state/dotfiles/agent-launchers/<batch>/restore.tsv` as `path|backup`;
the backup is the original symlink and can be moved back after removing the
managed launcher.

The Homebrew-managed clients are the other half of the same rule. Homebrew
owns an installed formula or cask: the catalog states a floor, and the
deployment adopts what is installed without installing it. The update brings
the device's own installation up to date first, including enabled common tools
marked `agent-tool=yes` that Homebrew manages (such as `worktrunk`), and never
upgrades a disabled one. That way a client the operator upgraded by hand and a
client the update upgraded end in the same place, and the deployment's launcher
follows the new version. Adoption verifies that the resolved executable lies in
the installed formula keg or staged cask before running its version probe. When
the formula exposes a package-scoped opt path, the launcher follows the active
keg even after a manual upgrade. Casks and formulae without a verified opt path
use the checked, versioned executable. A targeted update re-adopts that
executable after a manual upgrade and refreshes the last applied version in
either case.

`update` reconciles a nonempty selection in one batch. Aliases and repeated
names resolve once in catalog order. `all` selects the clients. Name an
independent tool such as `fast-anything` explicitly to repair it alongside
a client. `none` and `install` keep the ordinary `--agents-only` behavior.
Inspect the selected packages and steps with
`bash bootstrap.sh --agent-update --agents pi,codex --plan` or
`./bootstrap.ps1 -AgentUpdate -Agents pi,codex -Plan`.

A targeted update reruns each selected provider's install and diagnostics,
rebuilds its launchers, and merges the selected agents' client settings and MCP
targets. Enabled always-installed tools (`codegraph`, `fast-anything`, and
`pnpm`) follow their provider `enabled` switches in the same update, so they are
updated with the agents unless switched off. Enabled common tools marked
`agent-tool=yes` in `deployment/common-tools.tsv` (`graphify`, `worktrunk`, and
`herdr`) are reconciled through Pixi only when their `enabled` switch is `yes`;
disabled tools and their launchers stay untouched. Enabled skills and their
bundled CLIs are fetched from the reviewed lock and redeployed, while a skill
switched off with its catalog `enabled` column, or by a same-named disabled
provider or common tool, is neither fetched nor deployed. Each selected agent
merges the targets it owns under `deployment/client-settings/targets.tsv`; the
`agent` and `enabled` columns keep unrelated and switched-off targets out of
the update. The `codegraph` tool switch also gates its MCP targets and embedded
MCP defaults. If a frozen Bun install leaves a missing or failing package
entry, the adapter forces a reinstall of that package project and verifies the
launcher. The DSH TUI update also reconciles its DSH runtime. On Unix, the
selected agent's existing Worktrunk and Herdr integration steps still run when
their common-tool switches are enabled. A Codex update restores the managed
Herdr hook files when Herdr is available. On Windows a missing `.env_core` is
restored for the Git Bash launchers. The update checks the existing file against
the managed rendering without sourcing it. A different role's polling default
and trailing comments are accepted. Other changes to the shell program stop the
update and preserve the file. Put local shell inputs in
`.config/dotfiles/env.local.sh`.

Herdr's generated skill, shared instructions, and shared shell drift remain for
a full apply. The targeted client policy map under `deployment/client-settings/`
limits which settings are merged for each selected agent. Their defaults use
the current deployment profile without changing the device's Chezmoi
configuration. Existing device values within those settings keep the same
ownership policy as a full apply. See the
[paired timing measurements](verification/deployment-timing.md).

`update` never invokes a vendor self-updater and never edits the device's
global Bun registry. A device-owned version in
`~/.config/dotfiles/versions.tsv` stays in effect and is shown next to
the catalog's exact pin or floor. The last apply is reported separately and
may be unavailable. The live row shows the executable selected by PATH and
the version reported by a successful probe. For a Unix Bun install set to
`latest`, status accepts the exact release recorded at installation when the
live provider and version match and the recorded catalog pin is still current.
This check runs offline. A hold sets the Homebrew floor and the exact
deployment-owned version. A device override takes precedence over both.
Status recognizes the generated Codex launcher only with the expected
Herdr setup or a plain managed launcher. An unverifiable provider stays
unverified even when the version satisfies the policy. A failed probe
is unverified, while an observed policy mismatch or difference from the
last apply is drift.

Lock generation requires the exact Bun pin from the common catalog. When a
proposal changes Bun-managed pins, `pin-refresh` resolves each candidate from
its `package.json` without seeding the previous `bun.lock`; stale peer
resolutions from an older package graph must not survive a version bump.
`pin-refresh` reuses the selected Bun only at that
version; otherwise managed Pixi supplies a separate cached runtime through
`pixi exec --spec bun==<pin>`. The command verifies that runtime before refresh
and leaves device Bun intact. Empty and native-only proposals need no lock
runtime. Normal macOS agent installation continues to accept compatible newer
Bun versions.

`--agents-only` applies the working source and installs selected packages. It
skips common installation and shell preparation and requires compatible Bun/Node
already exposed through the common command directory. macOS uses regular
`~/.local/bin` launchers and accepts the runtime catalog floors. Older Pixi
exposures remain usable before those launchers exist. Other platforms enforce
the exact runtime pins under `~/.pixi/bin`. It conflicts with `--apply-only`. Its
completion message describes only file/agent deployment. Absolute
`DOTFILES_BUN_BIN` and `DOTFILES_NODE_BIN` paths can supply read-only runtimes
satisfying the selected platform's version policy for isolated checks. Package caches and client
state/config roots still follow the designated `--home`.

## Ownership, versions, and lifecycle scripts

Both bootstrap adapters share the [provider catalog](../deployment/agents/providers.tsv)
and [Herdr kind catalog](../deployment/agents/herdr-kinds.tsv). Read the public
plan's `agentPackages` for the selected provider and its `fallback` where
applicable.

Each Bun package has its own exact `package.json` and real text `bun.lock`. A
project under
`~/.bun/managed/<name>` installs with `bun install --frozen-lockfile`; an absent
lock is an error. Separate projects allow arbitrary selections while keeping
each manifest consistent with its lock. Locks contain upstream integrity
strings and foreign optional native payloads. Bun's
[lockfile](https://bun.sh/docs/pm/lockfile) and
[frozen installation](https://bun.sh/docs/pm/cli/install) are the supported
mechanism; a filtered monolithic manifest is not used.

On native macOS, the provider chain resolves Homebrew first and the frozen Bun
project second. Homebrew owns the installed version, and the deployment adopts
a package at or above the catalog floor. A missing,
below-floor, or removed package falls through to the frozen Bun project, and
the next apply repairs both managed launchers. Ordinary bootstrap adopts
installed packages. A device update may explicitly upgrade its selection. See
[ADR 0011](adr/0011-agent-provider-chain.md).

Both regular managed launchers use the checked executable or its package's
stable opt path, and every deployment rechecks it. The frozen Bun project
stays on disk as the offline fallback, so switching providers is a reapply
rather than a reinstall. On
macOS the managed launcher directory precedes the Bun directory in the managed
PATH, so the adopted command wins in an interactive shell. OpenCode
has one selected distribution, without `opencode-ai`. Historical inventories
remain under `deployment/inventory`. Source application and project
installation preserve the device's unrelated global Bun registry and tools.
Real executable launchers under `~/.bun/bin` and `~/.local/bin` point to the
same selected executable, preserve package-relative native resources, and prepend managed
Node/Bun paths. Both managed Qoder launchers point at the verified versioned
native binary. Existing vendor dispatchers and older releases retain their
device-owned state. Omitted launchers are unchanged.

The deployment records the observed provider, version, and floor of every
selected agent in `~/.local/state/dotfiles/agents.lock.tsv`, one
`name|provider|version|floor` row per agent. `dotfiles-agents status` reports
that provider and the effective version next to the installed state; without
device state it reports the provider the deployment would install.

The deployment also triggers Herdr's own integrations for the selected
managed agents. Each agent's Herdr kind is a column of the provider catalog,
and the deployment runs `herdr integration install <kind>` for the kinds that
are missing or outdated, after the agent step and before the final
client-settings merge. It never writes an integration file itself, never
passes an agent the selection does not own, and does nothing on a host
without Herdr. `dotfiles-agents status` reports the resulting state in its
`HERDR` column. See [ADR 0012](adr/0012-herdr-owned-integrations.md) and
[Herdr](HERDR.md).

A device may own a different version of a client than the catalog pins. The
entry `agent|<name>|<exact version>` in `~/.config/dotfiles/versions.tsv`
replaces that client's pin on this device. An installer-owned provider cannot
promise an exact version, so the entry forces the deployment-owned install.
Its manifest and lock are generated
once into `~/.local/state/dotfiles/agents/<name>` and installed frozen, so the
client keeps the frozen-install property and the repository lock returns when
the entry is removed. The client's `--version` diagnostic must report the
declared version. Native clients use the same entry; their release manifest
still supplies and verifies the archive digest. See
[ADR 0010](adr/0010-device-version-overrides.md).

Qoder is not executed from the vendor install script. The installer reads
`<manifest-base>/<version>/manifest.json`, requires that it advertises the
pinned version, selects the declared host archive, requires an HTTPS URL and a
64-character SHA-256 digest, downloads and verifies the archive, extracts
`qodercli`, checks its exact version, and places those verified bytes under
`~/.qoder/bin/qodercli`. Dotfiles owns that versioned executable and its two
launchers. The installer refuses symlinks in the release path before executing
or installing the binary, preserving their targets. Linux x64 falls back to the
manifest's baseline archive when the CPU lacks the required Bun feature flags. macOS
reports Apple silicon under Rosetta so the native archive is selected.

A native release that drops the baseline Linux archive cannot be pinned: the
fallback has nothing to install on a host without AVX and AVX2. The update
refuses such a bump, keeps that agent's pin, reports the skipped release, and
continues proposing or applying the other selected agents. A device that runs
a newer release owns that version in its own `~/.config/dotfiles/versions.tsv`.
The qoder pin is 1.1.82 for that reason: the 1.1.94 manifest no longer carries the baseline
archive.

The common toolchain supplies Bun 1.4.2 and Node 26.15.0. Bootstrap checks both
exact versions and catalog minimum Node versions, then executes each selected
CLI's `--version`. A failing install or diagnostic returns its nonzero status
and package step. Pin changes require compatible manifests, locks, engines,
and runtime diagnostics; a package-manager exit alone is not acceptance.

The deliberate lifecycle trust list contains Kimi Code, Claude Code, OpenCode,
and `better-sqlite3` (a direct MiniMax Code dependency). It does not enable
broad `--trust` or arbitrary dependency scripts. MiniMax Code's own postinstall
is a native-install verifier and remains untrusted; the managed project pins
`better-sqlite3` directly so Bun builds its binding against the managed Node
runtime before `mcode` starts. Kimi's optional `node-pty` is not trusted for
Linux source compilation by default. In shipped 2.1.1
`dist/main.mjs`, `BashTool` acquires only the process capability and calls
`HostProcessService`, which uses Node's `child_process.spawn`; the sole
`node-pty` import belongs to `HostTerminalService.spawn` (lines 175629,
175662, 176725–176747 of the exact
[published package](https://registry.npmjs.org/@moonshot-ai/kimi-code/-/kimi-code-2.1.1.tgz)).
Terminal CLI/shell tools therefore do not require that optional binding.
The optional browser terminal's Linux PTY needs separately provisioned native
build prerequisites; these CLI checks do not establish its availability.
Mac/Windows PTY prebuilds ship in the locked optional package and need native
validation. Lifecycle scripts explicitly run in non-global mode so Kimi's
legacy global-shim takeover does not probe or rename host tools.

## Pinned client configuration

OpenCode 2 uses `providers`, `settings`, `package`, and nested `mcp.servers`.
The template was verified by 2.2.0's actual `opencode debug config` loader.
The exact [config schema](https://raw.githubusercontent.com/anomalyco/opencode/v2.2.0/packages/schema/src/config.ts)
and [MCP schema](https://raw.githubusercontent.com/anomalyco/opencode/v2.2.0/packages/schema/src/config/mcp.ts)
are authoritative; the unversioned public schema still described V1 at
implementation time. `codemode: false` preserves direct CodeGraph tools;
the default integration is enabled through the [settings merge](AGENT_SETTINGS.md).
The historical Serena and Headroom download commands are preserved in the
ignored inventory, outside active configuration.

The exact [watcher schema](https://raw.githubusercontent.com/anomalyco/opencode/v2.2.0/packages/schema/src/config/watcher.ts)
supports ignore patterns only. The old `watcher.enabled` had no effect;
remote compute profiles ignore all project update events (`**`), while
workstations ignore noisy directories. This filters events; it does not claim
the client's underlying watcher is disabled.

OpenCode uses `update: "disable"`, Kimi uses `[upgrade].auto_install = false`,
Claude sets `DISABLE_AUTOUPDATER=1`, and Codex disables its startup update
check. MiniMax Code and Qoder are pinned by the managed installer; `update`
reinstalls the selected managed version instead of delegating to a vendor
self-updater. These are documented controls: [OpenCode config](https://dev.opencode.ai/v2/docs/config/),
[Kimi TUI preferences](https://moonshotai.github.io/kimi-code/en/configuration/config-files.html#tui-toml),
[Claude environment variables](https://code.claude.com/docs/en/env-vars), and
[Codex configuration](https://learn.chatgpt.com/docs/config-file/config-reference).
Actual Kimi `doctor config` and `doctor tui` validate rendered files without
logging in or making model requests. Pi and CodeGraph do not automatically
replace managed package pins through this installer.

## Evidence and remaining native checks

Deterministic public tests cover all/none/named selection, package failure
propagation, working-source application, and preserved global registries.
The explicit network test installs into a disposable Linux x86-64 home,
executes all seven real CLI selections, and repeats selections without deleting
clients. `DOTFILES_TEST_KIMI` and `DOTFILES_TEST_OPENCODE` enable actual pinned
config checks in ordinary test discovery.

```bash
DOTFILES_TEST_AGENT_INSTALL=1 \
DOTFILES_TEST_CHEZMOI=/absolute/path/chezmoi \
DOTFILES_TEST_BUN=/absolute/path/bun \
DOTFILES_TEST_NODE=/absolute/path/node \
python3 -m unittest discover -s tests -p test_agents.py -v
```

Native execution is separate CI acceptance, and has since passed for macOS,
native Windows and WSL2 x86-64; only WSL2 ARM64 is unscheduled. A
cross-platform lock proves resolution/integrity metadata, not execution of
foreign binaries or postinstall scripts. No account, credential, model request,
real shell history, or user-repository index is part of these checks.

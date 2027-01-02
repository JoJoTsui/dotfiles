# Set up a new host

This repository applies a user-scoped environment from its working tree. Start
with a new or test device; ordinary setup does not change `/etc`, your account
login shell, credentials, command history, or project indexes.

## Start with one client

Run one of the following pairs from the repository root. Substitute
`opencode` for `pi` in both commands to use OpenCode.

On Linux, macOS and WSL, run

```sh
bash bootstrap.sh --starter pi
"$HOME/.local/bin/pi"
```

On Windows, use PowerShell 5.1 or newer.

```powershell
.\bootstrap.ps1 -Starter pi
& "$HOME\.local\bin\pi.cmd"
```

The starter installs the client and merges its settings. It prints a path
that works in the current terminal before any shell profile is installed.
It leaves the shared skills, other clients, Magpie and shell profiles alone.
Choose a provider in the client and sign in yourself. You can then ask it
to preview the full setup, show the profile, bundles and packages, and wait
for your approval before applying. You can also run every step directly.

## Select the platform and role

Linux, macOS, and WSL use `bootstrap.sh`. The platform is detected, and the
role defaults to `workstation`, including over SSH. Preview the selection and
actions before installation:

```sh
bash bootstrap.sh --plan
bash bootstrap.sh --role remote-compute --plan
```

Apply on a workstation with the detected platform, or select a remote-compute
role explicitly:

```sh
bash bootstrap.sh
bash bootstrap.sh --role remote-compute
```

You can also select a complete profile explicitly, for example
`--profile macos-workstation`, `--profile wsl-remote-compute`, or
`--profile linux-remote-compute`. Platform and role can be given separately
with `--platform` and `--role`. Linux, WSL, and macOS support x86-64 and ARM64;
native Windows currently supports x86-64 only. WSL runs the Unix bootstrap
inside the distribution and provides Nushell, Bash, and Zsh.

Headless hosts that need the loopback proxy can add `--proxy` to a full
deployment. Put the device-only ordered catalog at
`dot_local/share/dotfiles/proxy/secrets/subscriptions.tsv` (mode `0600`), with
`良心云`, `Gaom`, `Fubq`, and `Dengx` in that order as `label<TAB>URL` rows. The
catalog is ignored by Git and excluded from source application. The legacy
`MIHOMO_SUBSCRIPTION_URL` remains a single-source fallback. See
[headless proxy](PROXY.md) for catalog setup, US/Japan selection, release
verification, and profile refresh.

For native Windows, run PowerShell 5.1 or newer from the checkout:

```powershell
./bootstrap.ps1 -Profile windows-workstation -Plan
./bootstrap.ps1 -Profile windows-workstation
./bootstrap.ps1 -Role remote-compute
```

Native Windows provides Nushell and PortableGit's Git Bash. Use the Unix
bootstrap inside WSL for the full three-shell setup. Read
[Windows deployment](WINDOWS_DEPLOYMENT.md) and
[WSL deployment](WSL_DEPLOYMENT.md) for their platform-specific boundaries.

The legacy `--class t9k` selector remains an alias for Linux remote compute.
It is kept for compatibility; new deployments should name the platform and
role they intend to use.

## Choose optional tools and agents

To set up shells, tools and your chosen bundles while skipping agents, use
`bash bootstrap.sh --without-agents` or `.\bootstrap.ps1 -WithoutAgents`.
This skips client packages and settings, shared instructions and skills,
Magpie, the Pixi Codex package and agent tools. Installed clients, including
a starter, stay in place. The older `--agents none` / `-Agents none`
selection still includes shared agent settings, tools and the Pixi Codex
package.

If conda-forge lacks the pinned Codex version for your platform, use
`bash bootstrap.sh --skip-pixi-codex` or `.\bootstrap.ps1 -SkipPixiCodex`.
This omits only the second copy supplied by Pixi. The selected Codex
client, settings and skills still deploy. Add `--no-magpie` or `-NoMagpie`
if you want to leave the gateway or its Windows CLI out of this setup.

The public plan shows the default agent and tool selection. The
`deployment/agents/providers.tsv` `enabled` switches control which agents belong
to `all` (currently `kimi`, `qoder`, and `commandcode` are off); explicit names
still select a switched-off agent for that run. Selecting agents controls new
installation and preserves clients already on the device:

```sh
bash bootstrap.sh --agents all
bash bootstrap.sh --agents codex,kimi,qoder
bash bootstrap.sh --agents none
```

The managed wrapper exposes the same operations plus pin refresh and status:

```sh
dotfiles-agents install all
dotfiles-agents update all
dotfiles-agents status
```

The optional `bio`, `bio-extra`, `gpu`, `desktop`, `developer`, and
`developer-portable` bundles are off by default. `bio-extra` supplies the DuckDB
CLI, Salmon, Sambamba, KMC, GDC Client and managed curl. The `bio` bundle
alone omits these commands.
Former portable CLI packages are common defaults, while `developer-portable`
adds no package rows. Select only bundles declared for the chosen platform and
architecture:

```sh
bash bootstrap.sh --bundles bio,bio-extra,developer,developer-portable
```

Unsupported bundle/platform combinations fail before deployment state is
created. The bundle inventory lists the supported targets and the host
capabilities that must be configured separately. Firefox is not part of the
desktop bundle and its legacy launcher is ignored, so selecting `desktop` does
not install Firefox. Existing device installations remain untouched.

On Windows x64 or macOS, select `desktop` on a workstation to get
[Ego Lite](EGO_LITE.md) launch settings and the `ego-lite` agent skill.
For just these files, run `.\bootstrap.ps1 -Area ego-lite` or
`bash bootstrap.sh --area ego-lite`. Use `dotfiles-ego-lite status` to
find an existing app and `dotfiles-ego-lite install` to add a missing one.

For a Windows x64 dispatcher or an Apple silicon Mac connected to Dot,
follow [Feishu, Dot and Orca](COLLABORATION_HOST.md). The separate
collaboration command prepares Ego Lite support even without `desktop`.
Add `-WithEgoLite` or `--with-ego-lite` to include the GUI.

Use `--apply-only` to apply and validate files without installing tools or
agents. Normal bootstrap installs pinned common tools and selected agents.
`--agents-only` is for a host with [compatible Bun and Node runtimes](AGENT_INSTALLATION.md).

On Linux, macOS, and WSL, system Bash defaults and account login-shell changes
are separate explicit opt-ins:

```sh
bash bootstrap.sh --system-config
bash bootstrap.sh --login-shell
```

`--system-config` backs up the platform Bash rc once and installs an owned,
repeatable block. `--login-shell` registers the managed Nu launcher in
`/etc/shells` and calls `chsh`; it requires a full deployment and the current
account home. These flags are unavailable on native Windows. Planning reports
the requested actions without applying them. Simulated homes cannot execute
either action.

## Start Nushell and shared history

Managed interactive launchers prefer Nushell. Bash and Zsh remain available on
Linux, macOS, and WSL for scripts and agent subprocesses. Native Windows uses
Git Bash for agent subprocesses. Shell settings share one canonical set of
values, with syntax and startup handled by each shell's adapter. The `logs`
command opens Tailspin; `logs --print FILE` emits the log without paging.

Atuin records local command history before sync activation. Run
`dotfiles-history status` and see [shared history](SHARED_HISTORY.md) for
explicit activation and import commands.

Use `first-device` once, then `join` on other devices with the same Atuin
account and privately backed-up encryption key. Import only the history files
you select. Regular bootstrap does not read or import existing shell history,
activate an account, or copy agent conversations. See
[shared history](SHARED_HISTORY.md) for the formats and secret filtering.

## Reapply this device

Run from the checkout whose files you want to deploy. Preview with
`bash bootstrap.sh --incremental --plan` or
`.\bootstrap.ps1 -Incremental -Plan`, then choose the scope.

| Scope | Linux, macOS or WSL | Windows PowerShell |
| --- | --- | --- |
| Packages and files for the saved selection | `bash bootstrap.sh --incremental` | `.\bootstrap.ps1 -Incremental` |
| Same, skipping agents this time | `bash bootstrap.sh --incremental --without-agents` | `.\bootstrap.ps1 -Incremental -WithoutAgents` |
| Skip only the Pixi Codex fallback this time | `bash bootstrap.sh --incremental --skip-pixi-codex` | `.\bootstrap.ps1 -Incremental -SkipPixiCodex` |
| Managed files only | `bash bootstrap.sh --incremental --apply-only` | `.\bootstrap.ps1 -Incremental -ApplyOnly` |
| One area only | `bash bootstrap.sh --incremental --area git` | `.\bootstrap.ps1 -Incremental -Area git` |

An incremental run reuses the profile, bundles, agent selection and Pixi
Codex choice saved by a previous source deployment. It can restore a
missing file even if Git has no new commits. Use a full setup to change
the saved choices. The starter alone does not save a deployment profile.

Choose `git` for Git defaults, `starship` for the prompt configuration or
`yazi` for settings, theme and preview files. Each requires Chezmoi and skips
package reconciliation, agent settings and shell preparation. The Starship
refresh leaves Windows Terminal profiles and keyboard shortcuts alone.
For a single agent use the [agent updater](AGENT_INSTALLATION.md#updating-a-client-cli).

## Verify and update

Run the local acceptance entry point from the checkout. It checks all fourteen
platform/architecture/role cells, agent selections, declared bundle outcomes,
the version catalogs, and the deterministic test suite. Plan checks and tests
use isolated temporary homes with inherited profile, credential, and legacy
tool-path variables removed:

```sh
python3 tests/verify_portable.py
```

To additionally install the pinned Linux common tools, install and diagnose the
default agents, run shell/history checks, and resolve
every common and declared bundle target with Pixi, opt in to the network layer:

```sh
python3 tests/verify_portable.py --network --report /tmp/dotfiles-verification.json
```

The network run creates and removes its installation, caches, homes, and
synthetic history under `/tmp`. It never deploys to the invoking user's home.
Network failures return nonzero. Native execution is a separate result: the
macOS, Windows, and WSL workflows run on native runners. A Linux render or
foreign package resolution is not a substitute for native execution. See
[the full matrix and evidence map](verification/complete-matrix.md).

### Native Ubuntu acceptance and the Magpie boundary

`tests/native_linux.py` is the native Linux x86_64 acceptance gate. Its runtime
preflight requires an unprivileged Ubuntu 20.04 or 24.04 Linux x86_64 userspace:
on macOS it fails before any installation, so a macOS host cannot claim a
native Linux pass. An emulated or foreign origin must be reported through
`--execution` rather than presented as native evidence. Its target is a fresh
synthetic home on that machine, with the account home, credentials, and
installed tool prefixes excluded from the environment.

The gate first validates the public plan for the selected agents, including its
Magpie gateway step and `magpie-apply` action, and records that plan in
`plan.json`. The default selection includes the enabled agents, including DSH
and DSH TUI; `--agents` also accepts the alternate eight-agent selection shown
below for compatibility and focused verification. CodeGraph remains independently
selected in both cases.
The bootstrap it actually executes then uses `--no-magpie`, so the synthetic
home never probes, starts, or uses a gateway and never touches real provider
accounts, credentials, or model traffic. A default-port `magpie status` from
that home could reach the real account's gateway, so the gate never calls it.
The report labels the live gateway and end-to-end Magpie path as
**excluded**, not verified.

The pinned native Magpie CLI is checked separately: the gate runs the public
`dotfiles-magpie install` command in the synthetic home, which verifies the
release digest without starting a gateway, then confirms the installed binary
is a regular executable whose version matches the release catalog. A gateway
lifecycle file in the synthetic home fails the gate.

The report also records the installed DSH TUI automation adapter's own
capability verdict for the pinned DSH runtime as `validated`, `unvalidated`, or
`unknown`. This verdict is separate from the installation result and does not
establish headless profile wiring, a model request, or Magpie routing. An
unvalidated or unknown adapter is not headless automation acceptance. When DSH
is excluded, the report records `not-selected` and performs no adapter probe.

```sh
python3 tests/native_linux.py --home /tmp/dotfiles-linux-home \
  --artifacts /tmp/dotfiles-linux-artifacts \
  --ubuntu-release 24.04 --execution native \
  --agents kimi,pi,opencode,claude,codex,minimax,qoder,commandcode
```

`--home` must be absent, outside the checkout, and distinct from the account
home; `--artifacts` must be absent or empty. The report records the runtime,
the agent selection and plan, the executed `--no-magpie` commands, the Magpie exclusions,
and the CLI evidence. Its result is native Linux evidence only; see
[Magpie deployment](MAGPIE.md) for the separately authorized device check that
wires a live gateway and provider accounts.

Version updates are proposal-driven. `dotfiles-agents update SELECTION` performs
the selected transaction; to review or run it manually, use the explicit
refresh and verification workflow:

```sh
python3 deployment/update_versions.py check
python3 deployment/update_versions.py refresh --proposal /tmp/version-proposal.json \
  --bun /absolute/path/to/pinned/bun
python3 deployment/update_versions.py verify --bun /absolute/path/to/pinned/bun \
  --pixi /absolute/path/to/pinned/pixi --resolve
```

Review the complete repository diff and rerun `python3 tests/verify_portable.py`
before committing an accepted update. See
[version update details](verification/updates.md).

The documented `linux-remote-compute` profile describes the current legacy
compute host for validation. That live host is not an apply target; use a
disposable home or a new device for installation checks.

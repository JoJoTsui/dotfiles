# Public deployment boundary

Native macOS discovery reuses rendered settings through an owned copy catalog;
read [macOS deployment](MACOS_DEPLOYMENT.md) when changing Nu/pip native paths
or generated autoload resources. Its adapter runs in every source-apply mode
and after shell/history preparation, validating source/destination paths before
any state mutation.

`bash bootstrap.sh --help` documents the Unix interface. Keep it compatible with
system Bash 3.2 so it can run on a fresh macOS host. For native Windows, see
[`bootstrap.ps1`](../bootstrap.ps1) and the [Windows guide](WINDOWS_DEPLOYMENT.md).
Planning proves selection. The [verification matrix](verification/complete-matrix.md)
records which targets have apply, package, and runtime evidence.

## Extending installers

Check the [profile resolver](../deployment/profile.sh) and
[public plan tests](../tests/test_deployment.py) when changing selectors.
Choose the compute role explicitly. A T9K worker also needs platform-provided
`kubectl` and a mounted service account. After switching away from that
preset, check for a leftover launcher or configuration before reusing the home.

Keep [installer adapters](../deployment/installers.sh) safe to source during
planning. Put installation in stage handlers. Review every new state root
against the selected home, including caches and client overrides.
Account activation, history import and indexing require separate decisions.
Use `DOTFILES_CHEZMOI_BIN` to supply a known executable for an isolated check.

## Deployment scope

Use the [setup examples](NEW_HOST_SETUP.md#start-with-one-client) for both
adapters. The public scripts can run without an AI client or a provider
session. Each resolves the same [stages](../deployment/stages.tsv).

- `--starter pi` or `--starter opencode` selects one client, its runtime
  prerequisites and owned settings. It uses temporary Chezmoi data and
  keeps any existing device profile. The starter has no shared payload stage.
- Windows `-Starter dot-mail` prepares Node, Bun and the frozen
  `@openai/codex` package for the [collaboration command](COLLABORATION_HOST.md).
  Its plan lists the package entry with no clients or public commands.
  It skips Chezmoi, client settings, launchers and agent receipts.
- `--without-agents` excludes agents from a full or file-only run. The
  source ignores agent files, the settings merger skips their targets and
  no skill inventory is pruned. The common manifest excludes Codex and
  `agent-tool=yes` rows. Pixi updates the selected environments by name so
  unrelated entries in the device registry survive without being solved.
- `--skip-pixi-codex` omits the parallel Codex environment from the
  common package plan and updates only selected environments. The
  provider catalog and client settings still follow the agent selection.
- `--incremental` reads the generated `[data]` fields in
  `~/.config/chezmoi/chezmoi.toml` before installing anything. It reuses
  platform, role, architecture, mirror, T9K mode, bundles, agent policy
  and the saved `skipPixiCodex` choice.
  It leaves the file intact and applies the current source. Older profiles
  without agent policy use the enabled client defaults with Magpie off.
  Review the plan or use `--without-agents` on such devices.
- `--incremental --area NAME` limits Chezmoi to the relative paths in
  [areas.tsv](../deployment/areas.tsv) and applies only the listed merge
  policies. Yazi also publishes its owned preview and theme files under
  AppData on Windows. A missing profile, invalid selection or unknown
  area stops the run before installation.
- [Ego Lite](EGO_LITE.md) supports a standalone `--area ego-lite` or
  `-Area ego-lite` on Windows and macOS workstations. Use it with or without
  an existing profile. The `skills` stage condition selects the pinned
  companion alone for this area. The copier preserves other inventory
  entries and skips quarantine and pruning. Temporary desktop data renders
  the native launcher, two Python modules and create-only settings. An
  incremental run also checks the saved role and agent policy.

The [collaboration installers](COLLABORATION_HOST.md) require their own
explicit command. Neither full nor incremental bootstrap selects the GUIs,
local bot files or account pairing. The Windows `bind` action requires
interactive confirmation. The Mac command prepares a second Dot computer
and leaves the Feishu listener on Windows. Collaboration calls the Ego
Lite area before pairing. Only `--with-ego-lite` or `--only ego-lite` invokes
its installer. Windows uses `-WithEgoLite` and `-Only ego-lite`.

The [single-app commands](COLLABORATION_HOST.md#set-up-one-app) reuse
the signed-in account guard. `--only dot` checks the desktop app and leaves
computer access to the user. Only `--only tailscale` with `install` can add
the VPN client through an operating system package manager. Windows uses
`-Only dot` and `-Only tailscale`. The adapters do not change package
sources or enroll a device. Plans are offline and status never installs.

Windows x64 also supports [`-Only lark-cli`](COLLABORATION_HOST.md#prepare-lark-cli).
It verifies the native executable or installs the pinned release in the
signed-in user's local bin directory. The regular collaboration install
skips it. The user configures and authorizes Lark separately. Neither
the installer nor the read commands start an event listener.

Use `--agents` or `--without-agents` on an incremental run to change agent
selection for that invocation. Choose one. A full source initialization
saves the next default. Profile and bundle changes require that full setup.
Account and system changes stay separate. See the
[isolated command tests](../tests/test_bootstrap_modes.py).

## Verified releases and the installation record

Use the [release policy](../deployment/releases.tsv) and the
[Unix](../tests/test_verified_releases.py) and
[Windows](../tests/test_windows_releases.py) acceptance cases when adding
a provider. Require publisher evidence for the exact target and verify the
installed executable before accepting a new version.

Inspect `~/.local/state/dotfiles/installations.tsv` for the device's
accepted release. Choose `--release-update LIST` (`-ReleaseUpdate LIST`
on Windows) only when you intend to advance those components.
Handle a deliberate rollback separately. Preserve a pre-existing binary
without a receipt until its ownership is clear.

Keep historical adoption proof separate from install sources. Check
[shared](../deployment/release-adoption.tsv) and
[Windows](../deployment/windows-adoption.tsv) evidence before migrating
a pre-record device. For a Windows bootstrap without a managed runtime,
review the [native release adapter](../deployment/windows-releases.ps1).
After an interruption, leave the verified backup available for recovery.

## The stage contract

[`deployment/stages.tsv`](../deployment/stages.tsv) defines the order, owners,
selection facts and Unix network classes for both adapters. The
[stage contract tests](../tests/test_stage_contract.py) exercise the public
plans and dispatch, including rejection of invalid records and missing
required stages before either adapter creates state.

Use `--plan` and inspect `steps` for dispatch order. The legacy `actions`
summary groups multiple steps. Compare the plan with the stderr trace
from `DOTFILES_STEP_TRACE=1` during a disposable-home apply.
A step starting does not prove a successful write. Keep secret values out
of both outputs.

Choose `--apply-only` to exercise the working source, `--agents-only`
for an agent installation with existing prerequisites, or the
[agent updater](AGENT_INSTALLATION.md#updating-a-client-cli) for a
targeted repair. A nonempty update batches the selected packages and their
dependencies, refreshes enabled skills and agent-related common tools, and
merges the selected agents' owned client settings, while disabled tools stay
untouched and shared source and unrelated settings remain for a full apply.
An empty update retains `--agents-only` behavior. Check the separate
CodeGraph selection when excluding client packages.

Unix-only `--system-config` adds the portable managed block to the existing
system Bash rc (`/etc/bash.bashrc` or `/etc/bashrc`), preserving the original
file in a `.dotfiles.bak` backup on first change. `--login-shell`
registers the deployed `~/.local/bin/nu-login` in `/etc/shells` and selects
it through `chsh`. Both options are off by default, appear in plan output when
requested, and reject foreign platforms or a target home different from the
current account's home. `--login-shell` requires normal shell preparation, so
it cannot combine with `--apply-only` or `--agents-only`. Native Windows uses
managed terminal shells and does not offer these account/system options.

Use `--no-magpie` for full rehearsals in synthetic or foreign homes.
The live gateway uses shared loopback state. Changing `HOME` cannot isolate
it. Check [bootstrap isolation](../tests/test_magpie_bootstrap_isolation.py)
and [direct command isolation](../tests/test_magpie_direct_isolation.py)
before changing the account guard. For isolated CLI verification, see
[Magpie](MAGPIE.md).

## Common tools and registry ownership

Edit [common tools](../deployment/common-tools.tsv),
[optional packages](../deployment/bundle-tools.tsv) and
[bundle prerequisites](../deployment/bundles.tsv) at their source.
Review the target's public plan against the [rendered manifests](../tests/test_deployment.py)
before diagnosing runtime registry drift.

Keep Chezmoi under [bootstrap ownership](../deployment/managers.sh).
For isolated Pixi checks use `DOTFILES_PIXI_BIN` with a compatible device
binary. Leave it outside the managed installation record.

Linux and WSL x86_64 use the official statically linked musl Chezmoi archive,
avoiding a host glibc dependency during source application. The upstream
[release build configuration](https://github.com/twpayne/chezmoi/blob/v2.73.3/.config/goreleaser.yaml)
declares static linking for that asset.

Review [provider selection](../tests/test_common_providers.py) before
changing macOS launchers. Reapply verifies providers and Pixi executables.
It keeps common launchers with matching bytes and mode `0755` and replaces
drifted managed launchers atomically. Adopt an existing Homebrew installation.
Preserve local Bun state and device aliases. Use the
[Pixi merger](../deployment/merge_pixi.py) to resolve ownership and see
[inventory migration and rollback](../deployment/inventory/README.md) for
recovery from alias conflicts.

The source state never applies over Pixi or Bun runtime registries. Pixi global
has no lockfile: exact direct versions leave build/transitive solver drift;
workspace resolution locks used for verification are evidence, not global
installation locks. See [Pixi's global manifest](https://pixi.prefix.dev/latest/global_tools/manifest/)
and [its CI lockfile limitation](https://pixi.prefix.dev/latest/integration/ci/github_actions/).

Select a Rust toolchain separately when you need Cargo or a compiler.
Keep each tool in its own environment to avoid conflicts between Python
or HTSlib dependencies. Verify GUI and GPU capabilities on the intended
host. See [bundle validation](validation/bundles.md) for solver and native
checks.

`deployment/shell.sh` calls the managed `dotfiles-shell-prepare` command during
required shell preparation. See [shared shell settings](SHARED_SHELL_SETTINGS.md#nushell-completions-and-fuzzy-finding)
for loader ownership, publication, and interactive discovery.

## Device-owned version overrides

The device owns `~/.config/dotfiles/versions.tsv`. Deployment reads it and
preserves it. Remove an entry to restore the catalog default.

```text
agent|<name>|<exact version>     coding client, npm or native
tool|<package>|<exact version>    Pixi-managed command
cli|<name>|<minimum version>      installer-owned command
```

Unix plans show the effective values and catalog defaults in `overrides`.
Native Windows uses the catalog pins. Atuin's history importer verifies the
storage schema of its pinned release, and manager versions stay paired with
their release evidence. See [ADR 0010](adr/0010-device-version-overrides.md)
and the [override tests](../tests/test_version_overrides.py).

## Isolated acceptance checks

Use the [simulated-home procedure](../README.md#validating-on-a-simulated-host).
Supply a real Chezmoi binary and inspect the skip list before claiming
application coverage. Failure fixtures exercise error propagation. A successful
native install needs its own evidence.

`DOTFILES_TEST_INSTALL=1 python3 -m unittest discover -s tests -p test_common_install.py -v`
runs real Linux network installation and harmless CLI diagnostics twice. Its
PATH contains only selected managed roots and system prerequisites. Pip and uv
must discover TUNA configuration, and an unrelated declared Pixi environment
must remain exposed after reapplication. An optional retained test home uses
`DOTFILES_TEST_INSTALL_HOME=/tmp/...`; downstream checks can use its binaries
read-only while writing to their own separate home/state roots. Do not copy or
share writable installed prefixes. Native macOS/Windows/ARM and shell behavior
remain separate checks; package-resolution success does not establish them.

A designated home whose pre-existing state directories are symlinks is rejected
before state creation. Ordinary and simulated deployments never perform system
or account changes; explicit options are blocked from simulated homes. Provider
environment values explicitly supplied by the device
owner are rendered only into the selected target; existing real-home auth files
are never loaded by bootstrap.

Chezmoi references: [global path flags](https://www.chezmoi.io/reference/command-line-flags/global/)
and [initialization behavior](https://www.chezmoi.io/reference/commands/init/).

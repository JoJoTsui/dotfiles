# Public deployment boundary

Native macOS discovery reuses rendered settings through an owned copy catalog;
read [macOS deployment](MACOS_DEPLOYMENT.md) when changing Nu/pip native paths
or generated autoload resources. Its adapter runs in every source-apply mode
and after shell/history preparation, validating source/destination paths before
any state mutation.

`bash bootstrap.sh --help` documents selectors and the CLI. The implementation
uses system Bash 3.2-compatible syntax so a fresh macOS host does not require
Python, Node, Bun, or managed Bash before bootstrap can start. Native Windows
gets a PowerShell entry point in ticket 11.

Planning supports the complete accepted platform/role/architecture matrix but
is selection evidence only. The ticket-01 actual execution checks cover Linux
workstation and remote compute file application; foreign native execution and
foreign execution is separate downstream work. Ticket 02 adds actual Linux
common-tool installation and separately records foreign package resolution.

## Extending installers

`deployment/profile.sh` resolves canonical `DEPLOY_PLATFORM`, `DEPLOY_ROLE`,
`DEPLOY_ARCH`, `DEPLOY_PROFILE`, and compatibility `DEPLOY_CLASS`. Public
flags override environment selections. Preset/component conflicts at the
explicit-flag tier fail. The `t9k` preset (including legacy class selection)
uses Linux remote compute and enables the T9K job payload. The plan records
the selection in `t9kJobs`. The T9K platform supplies `kubectl` and the pod's
mounted service account. Applying a different preset to a previously
deployed T9K home removes the managed agent instruction pointer. Chezmoi
keeps the previously installed launcher and configuration files.
Detected platform never supplies a compute role.

`deployment/installers.sh` is sourced after selection. It may declare plan
metadata (`DEPLOY_TOOLS`, `DEPLOY_ACTIONS`) and define the following functions;
sourcing it must never change files, call installers, authenticate, or index:

- `install_managers`: provision managers under the target home. Set
  `DEPLOY_CHEZMOI` to the actual chezmoi executable. A deliberate
  `DOTFILES_CHEZMOI_BIN` override can supply an existing binary for isolated
  validation; it changes neither config nor destination roots.
- `install_common`: install and expose selected common tools and bundles.
- `install_agents`: install selected coding agents and default CodeGraph.
- `prepare_shell`: create user-scoped startup artifacts after managed tools
  exist. Account activation/import/indexing remain explicit separate actions.

The boundary runs these stages in order, applying source between managers and
common tools. It exports HOME, XDG roots, Pixi/Bun/Cargo/Rustup roots, uv/pip/npm
cache roots, Atuin directories, and agent config directories under the selected
home. Required command failures propagate with their step and nonzero status.
No adapter may silently turn a required failure into a completion message.

## Verified releases and the installation record

`deployment/releases.tsv` is the release policy. Each record names one
component on one target, the provider that supplies it, the provider's own
name for that target, the version policy, the metadata the version is read
from, the asset, and the evidence that proves the bytes. The policy is finite
data: both adapters read it as a table, and a malformed record stops the
deployment before the plan is printed or anything is written.

The version is resolved from the provider's stable channel when a component
is installed, not from a repository pin. The evidence kinds are the ones the
publisher supports: a per-artifact SHA-256 file, a release checksum catalog,
the Rustup manifest's per-target digest, the digest the publisher's expanded
asset listing binds to one exact asset, and Magpie's signed `SHA256SUMS`. A
component whose publisher publishes no verifiable digest is not installed
from an unverified source; the run reports the unavailable provider and
preserves the installation it already has.

`~/.local/state/dotfiles/installations.tsv` is the device's record of what it
accepted: the component, the provider, the target, the resolved version, the
artifact, the integrity evidence, the probe that ran, and the time. The
record is device state. The deployment writes it only after the artifact
passed its probe, and it publishes the artifact and the record as one
transaction: a failed record write restores the previous runnable version.

An ordinary apply reuses the accepted installation, repairs a missing one
from the bytes its receipt names, and never advances a version. Only
`--release-update LIST` advances the named components, and it never moves an
accepted installation backward: a channel that points at an older release
leaves the accepted installation in place, and a deliberate rollback stays a
separate operation. A device-owned binary (`DOTFILES_PIXI_BIN`) is this run's
input and is never recorded as the managed installation.

`deployment/release-adoption.tsv` is one-time historical evidence. It proves
a pre-record installation by the digest of the installed executable, so a
device that predates the record is adopted only when the bytes prove it.
Nothing there is an install source, and a device that already has a record
never reads it.

The native Windows adapter keeps a cold seam of its own until the managed
runtime exists: `deployment/windows-releases.ps1` reads the same policy rows
for Pixi and Chezmoi, resolves the stable `github-tag` redirect once, verifies
the publisher's sidecar or checksum catalog, and records the same nine-column
receipt. The record separates the archive digest from the installed member
digest: a Zip member is proven by the archive digest before extraction and the
installed executable by its member digest before the probe runs. `-Plan`
reports each accepted identity read-only, and `-ReleaseUpdate LIST` resolves
and advances only the named components in the manager stage. The receipt is
validated as finite data wherever it is read or rewritten: a duplicate
component/target row and an unknown provider stop the run, and the plan and
the apply share the same home-ancestry guard, so a receipt behind an alias
above the selected home is refused in both. An apply holds a per-home manager
lease across its receipt read, proof, recovery, publication, and record write;
the lease is an OS handle, a second apply waits, and a plan takes none. The
live manager is replaced in
one filesystem operation and its displaced bytes are a digest-checked
transaction backup, so a failed or interrupted publication never removes the
runnable manager; an interrupted receipt is recovered offline from that
backup. A backup that is a link is never hashed or published; recovery copies
a matching regular file into a fresh sibling, confirms the copy, publishes
from it, and preserves the source path. Cleanup removes only the transaction's
own GUID-named backup. A file without a
receipt or historical proof is reported and preserved. Its historical Windows
evidence lives in `deployment/windows-adoption.tsv` in the shared six-column
schema; consolidating with the shared table moves those rows unchanged and
changes the one catalog value in the native seam. The remaining Windows assets
stay on their repository records until the shared engine is available there.


## The stage contract

`deployment/stages.tsv` is the stage contract. Each record names a stage, its
common order, the platform that owns it, the run facts it requires, and its
network class. Both public adapters resolve their ordered stages from that
table, so the plan and the dispatch consume the same sequence, and each
adapter keeps the handler of the stages it runs.

The required facts are a finite vocabulary: `source` (the run applies the
managed source rather than a targeted repair), `agents` (the run installs
agents), `full` (a full deployment with managers, common tools, and shell
preparation), `update` (a targeted agent repair), `gateway` (the Magpie
gateway or CLI is selected), `proxy` (the deployment proxy is requested),
`system` (the managed system Bash configuration is requested), and `login`
(the managed account login shell is requested). The network class is the Unix
adapter's routing decision: `proxy` (the stage's traffic goes through the
deployment proxy), `direct` (the stage's traffic goes out without it), or
`local` (the stage has no network traffic of its own). Native Windows never
starts the temporary deployment proxy, so the column is not a Windows claim:
the native single `apply-source` stage can fetch skill archives directly,
where the Unix adapter routes its skill stage. The native adapter keeps its
own phases: it applies the source in one stage where the Unix adapter
separates the skill, payload, settings, and discovery stages.

Both adapters validate the contract before the plan is printed and before
anything is written, using one case-sensitive canonical grammar: exactly six
`|`-separated columns, a lowercase stage identifier, a positive decimal order
up to 2147483647 without sign or padding, a lowercase
`all`/`unix`/`windows` platform, comma-separated lowercase facts with no empty element, a lowercase network class,
and a non-empty reason. A record that breaks that grammar, a duplicate stage,
an order that does not increase, a stage without a handler in the adapter that
owns it, and a handler whose stage the contract no longer gives that adapter,
are all rejected before the plan is printed. The data is read as data: no
adapter evaluates a record as shell or PowerShell.

The resolved plan must include manager preparation, source application for
ordinary modes or targeted preparation for a targeted update, and agent
installation when the mode requests it. Both adapters reject a contract that
filters out one of those required stages before creating state.

`--apply-only` still provisions or uses chezmoi, applies the working source, and
bypasses common-tool/agent/startup installation. `--plan` does neither and emits
JSON with profile selectors, source/home, tools/actions, state roots, and target
settings. The legacy `actions` summary is retained. Use `steps` for ordered
dispatch, including the manager stage in restricted modes and source-apply
stages that the summary groups together. On Unix a full run that selects the
gateway snapshots its client settings before installing managers. An explicit
proxy installation runs before Magpie wiring and shell preparation.

Both bootstrap adapters emit a `dotfiles: step <name> started` line on stderr
for each dispatched step when `DOTFILES_STEP_TRACE=1`. The list covers
dispatch after preflight and root preparation. A step can complete without
writing if its work is already satisfied. Planning does no dispatch, emits
no trace, and never runs installers. Secret values never enter the plan or
these trace lines.

`--agents all|none|<comma-separated names>` selects client installation while
CodeGraph remains an independent default. `--agents-only` applies source and
installs selected packages with existing pinned Bun/Node, skipping common/bundle
installation and shell preparation. It conflicts with `--apply-only`.
See [agent ownership and validation](AGENT_INSTALLATION.md) for supported
locks, runtime overrides, and partial deployment acceptance.

The managed agent updater uses `--agent-update` (Windows `-AgentUpdate`)
to repair a nonempty
selection (including `all`) and its declared dependencies in one batch. The
plan lists those packages and the targeted dispatch. Unrelated source,
skills, shell and client settings remain for an ordinary apply. An empty
selection retains `--agents-only` behavior.

Unix-only `--system-config` adds the portable managed block to the existing
system Bash rc (`/etc/bash.bashrc` or `/etc/bashrc`), preserving the original
file in a `.dotfiles.bak` backup on first change. `--login-shell`
registers the deployed `~/.local/bin/nu-login` in `/etc/shells` and selects
it through `chsh`. Both options are off by default, appear in plan output when
requested, and reject foreign platforms or a target home different from the
current account's home. `--login-shell` requires normal shell preparation, so
it cannot combine with `--apply-only` or `--agents-only`. Native Windows uses
managed terminal shells and does not offer these account/system options.

A full deployment also selects the Magpie gateway on macOS, Linux, and WSL. Its
status probe talks to a shared loopback port, so bootstrap fails closed before
creating any state when `--home` is not the current account's home on the
detected native platform. The check uses the native account resolver rather
than the inherited `HOME`, and the failure names `--no-magpie` as the opt-out
for simulated or foreign homes. Planning, `--apply-only`, `--agents-only`, and
an explicit `--no-magpie` or `DOTFILES_MAGPIE=false` are unaffected: a plan
still reports the default Magpie selection, and restricted modes never probe a
gateway. The direct `dotfiles-magpie` command separately requires the real
account home and a matching native platform for `apply`, `status`, `providers`,
`test`, `start`, and `stop`. Its `install` command remains available in a
synthetic home for isolated CLI installation and verification.

## Common tools and registry ownership

`deployment/common-tools.tsv` is the canonical common catalog. Each row names
an environment, exact package specifications, explicit exposed commands, and
`all` or `unix` conda targets. `deployment/common.sh` reads that catalog for
plan metadata; the chezmoi template renders the same rows into the desired
`~/.config/dotfiles/pixi-global.toml`, including the selected native subdir.
Optional inventories use `deployment/bundle-tools.tsv` and a separate desired
`~/.config/dotfiles/pixi-bundles.toml`. `deployment/bundles.tsv` declares each
whole bundle's targets and external host prerequisites. `--bundles` overrides
`DOTFILES_BUNDLES`; default `none` selects no optional tools. Selection and
unsupported-target rejection run before state creation. Plans include
`bundles`, `bundlePackages`, and `bundlePrerequisites` in addition to the common
package list; `tools` includes selected exposures and managed helpers.
In `--agents-only` mode, both installation package lists are empty because
that mode uses existing common/bundle prerequisites.

`deployment/managers.sh` provisions checksum-verified upstream Pixi and
Chezmoi assets. Chezmoi's one intended owner is the bootstrap binary under
`~/.local/bin`; it is absent from the Pixi catalog. `DOTFILES_PIXI_BIN` can
explicitly supply Pixi at its required pin for isolated boundary checks.
`--apply-only` provisions/uses Chezmoi without provisioning Pixi.

Linux and WSL x86_64 use the official statically linked musl Chezmoi archive,
avoiding a host glibc dependency during source application. The upstream
[release build configuration](https://github.com/twpayne/chezmoi/blob/v2.73.3/.config/goreleaser.yaml)
declares static linking for that asset.

The macOS installer resolves common providers before common installation.
Accepted device or Homebrew groups are recorded in installer state and
excluded from new Pixi desired entries at merge time. Existing registry entries
and device aliases are retained. Every common group has regular launchers in
`~/.local/bin` on macOS, including groups using the Pixi fallback.
Reapply checks the current providers and Pixi executables again. It keeps
an existing common launcher only if its bytes and mode (`0755`) match the
selected target. It replaces changed managed launchers atomically.

The common installer uses `pixi exec` with the catalog's exact Python pin to
run `deployment/merge_pixi.py` with common and selected-bundle desired manifests,
then runs `pixi global sync`. Both desired manifests merge atomically. The merge keeps
unrelated environments and extra dependency/exposure entries/channels. When
the namespaced uutils bundle entry is selected, it retires only the frozen
formerly owned identity aliases in that environment and saves a private
pre-migration registry backup. Custom aliases and unselected environments
remain intact; see [inventory migration and rollback](../deployment/inventory/README.md).
An
exposure collision across environments fails before writing the registry.
The source state never applies over Pixi or Bun runtime registries. Pixi global
has no lockfile: exact direct versions leave build/transitive solver drift;
workspace resolution locks used for verification are evidence, not global
installation locks. See [Pixi's global manifest](https://pixi.prefix.dev/latest/global_tools/manifest/)
and [its CI lockfile limitation](https://pixi.prefix.dev/latest/integration/ci/github_actions/).

Rustup is a checksum-verified pinned common manager installed with
`--default-toolchain none --no-modify-path`. It preserves existing toolchains;
a fresh common install does not claim usable Cargo/Rust compiler tooling.
Those toolchains belong to the developer inventory or explicit on-use setup.
Required errors identify their manager, merge, sync, Rustup, or exposure step.

Use separate feature modules for the later shell, agent, and bundle adapters;
their top-level functions remain in `installers.sh`. Agent selection must
preserve local Bun state. Shell preparation must leave account activation,
history import, and repository indexing to their explicit boundaries.

Bundle command verification runs after common exposure checks. It verifies
every selected Pixi wrapper, while harmless CLI diagnostics and specialized
GUI/GPU capability checks remain distinct. Selecting fewer bundles leaves
device entries intact. Each tool keeps a separate environment, avoiding
unrelated Python/HTSlib dependency conflicts. See [bundle validation](validation/bundles.md)
for real solver/native evidence and reproducible opt-in checks.

`deployment/shell.sh` calls the managed `dotfiles-shell-prepare` command during
required shell preparation. That command validates new Nu prompt/completion
resources before replacing working files and rejects symlinked startup state.
The completion module publishes the pinned loader to every canonical loader
path, takes a legacy loader over only when the file is demonstrably managed,
and retires a published generation only after no loader imports it and its
bytes prove the deployment published it: the publication writes only `.nu`
module files and creates a directory only for their parents, so a generation
that carries a device-created empty directory or a file of another kind stays
with that entry inside it. The macOS catalog does not copy the pinned loader,
and the preparation falls back to the documented macOS directories when the
Nu discovery command fails, so a canonical loader path is never omitted.
The shared shell model and actual interactive/non-interactive Nu distinction
are documented in [shared shell settings](SHARED_SHELL_SETTINGS.md).

## Device-owned version overrides

`~/.config/dotfiles/versions.tsv` is a device-owned manifest of the versions
this device runs. The repository catalogs keep owning the default version of
every component; the manifest moves ownership of the named components to the
device while an entry exists. The deployment reads the manifest and never
writes it.

```text
agent|<name>|<exact version>     coding client, npm or native
tool|<package>|<exact version>    Pixi-managed command
cli|<name>|<minimum version>      installer-owned command
```

An `agent` entry replaces the catalog pin of that client. The client is
installed from a device-owned manifest and lock that are generated once from
the overridden version, so the frozen-install property is kept and the
repository lock returns when the entry is removed. The client's `--version`
diagnostic must report the overridden version. A `tool` entry replaces the
catalog specification of that package when the desired manifests are merged
into the Pixi registry. A `cli` entry raises the floor the device accepts from
its installer; the installer still owns the installed version. The installer
order still decides the provider, so an adopted macOS command keeps its
installed version and a `cli` entry is the way to require a newer one.

The manifest is validated before any state is created: an unknown kind, an
unknown name, a malformed line, a duplicate entry, or a version outside the
accepted shape fails the deployment. The plan reports every effective
override with the catalog default it replaces. Atuin is rejected because the
history importer verifies one storage schema owned by the repository pin, and
manager versions are not overridable because their digests move with the
catalog version. The native Windows adapter keeps the catalog pins until that
adapter reads the manifest. See
[ADR 0010](adr/0010-device-version-overrides.md).

## Isolated acceptance checks

Run `DOTFILES_TEST_CHEZMOI=/path/to/chezmoi python3 -m unittest discover -s tests -v`.
The standard-library test runner is a development dependency, not a bootstrap
prerequisite. Actual file-application checks require a real chezmoi binary;
the suite reports those checks as skipped if none is supplied or on PATH.

The tests create disposable homes and a temporary working-source copy. They
clear inherited credential/manager variables, guard external network/account
commands, and use a synthetic marker to prove uncommitted source is applied.
Linux role targets are reapplied and compared (excluding chezmoi operation
state), checked for regular executable files, credential placeholders, and
bookkeeping exclusion. Plans cover all 14 supported profile/architecture
combinations. Controlled failing executables test only failure propagation;
they do not establish successful package/native execution.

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

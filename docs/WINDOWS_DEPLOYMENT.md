# Native Windows deployment

For a single configured client, run `.\bootstrap.ps1 -Starter pi` or
`.\bootstrap.ps1 -Starter opencode`. For a direct installation without
clients or their settings, run `.\bootstrap.ps1 -WithoutAgents`.
On an existing device, `.\bootstrap.ps1 -Incremental -Plan` shows the
saved selection. See [reapplying a device](NEW_HOST_SETUP.md#reapply-this-device)
for full and scoped refreshes. Inside WSL use `bash bootstrap.sh` and the
distribution's own home.

For [Feishu, Dot and Orca collaboration](COLLABORATION_HOST.md), preview
`.\deployment\collaboration.ps1 -Action plan`. The opt-in command installs
the Magpie GUI first. It uses `-Starter dot-mail` if the local Gmail
transport is missing. This package-only step preserves Codex settings.

Run the user-scoped boundary from Windows PowerShell 5.1 or newer:

```powershell
./bootstrap.ps1 -Profile windows-workstation -Plan
./bootstrap.ps1 -Profile windows-remote-compute
./bootstrap.ps1 -TargetHome "$env:TEMP/dotfiles-device" -ApplyOnly
./bootstrap.ps1 -Agents codex,kimi-code
./bootstrap.ps1 -Agents none
./bootstrap.ps1 -Bundles desktop
```

The platform is native Windows; its host role defaults to workstation. Explicit
profile/component selections override environment selections and conflicts fail
before writing. Windows ARM, Unix-only bundles, relative homes, source-as-home,
and symlink/reparse write paths are rejected. Use `bootstrap.sh` inside WSL for
the complete Nushell/Bash/Zsh environment. Native Windows supplies Nushell,
PortableGit's Git Bash and [Starship launchers for PowerShell and CMD](WINDOWS_STARSHIP.md).
Ordinary deployment changes neither system PATH, account
login shell, registry, Known Folder registration, nor driver/toolchain settings.

When upgrading an existing Windows install, run a full bootstrap with your
usual profile and bundles before the next `dotfiles-agents update`. This
installs the preview tools and Clink and refreshes the shared Git Bash
environment. `-ApplyOnly` refreshes the configuration without installing
the new tools. A targeted agent update [checks the existing shell
environment](AGENT_INSTALLATION.md#updating-a-client-cli) and preserves it
if it differs from the managed version.

The deployment needs no elevation. Every write lands inside the selected home,
and the copy mode keeps plain files where Windows would otherwise need
Developer Mode for symlinks. The boundary refuses a symlinked target instead
of writing through it. The one security change is a protected DACL that grants
the account full control; re-applying that DACL to a target that already
carries it needs the `SeSecurityPrivilege` an unelevated process does not
hold, so the deployment adopts such a target without rewriting it. A target
whose protected DACL grants anything else still needs an elevated run.

`-Plan` retains the legacy `actions` summary and reports the actual dispatch
order in `steps`. It also reports the release target and each migrated
component's accepted identity (or `latest`); it resolves no provider and
writes nothing, so a plan stays offline. The manager stage still resolves
Chezmoi in apply-only and agents-only modes. A full run lists the selected
Magpie CLI installation before shell preparation. The native adapter resolves
those stages from the shared stage contract (`deployment/stages.tsv`), which
the Bash adapter reads too, so both adapters agree on the stage identifiers and
their order while each keeps the handler of the stages it runs. The contract's
network column routes the Unix stages through the temporary deployment proxy;
the native adapter never starts that proxy, and its single `apply-source` stage
fetches skill archives directly when the selected skills are not cached. Set
`DOTFILES_STEP_TRACE=1` to observe started steps on stderr during execution.
[Deployment boundary](DEPLOYMENT_BOUNDARY.md)

`TargetHome` designates HOME, USERPROFILE, APPDATA, LOCALAPPDATA, XDG roots,
Pixi/Bun/Cargo/Rustup caches and registries, Python configuration/cache roots,
Atuin state, and agent homes. Managed `dotfiles-shell.cmd` starts Nushell after
establishing those roots; `dotfiles-git-bash.cmd` opens the secondary shell.
Nushell and POSIX values come from the canonical shared settings. Git Bash PATH
entries use `cygpath -u`, while native tools receive Windows-absolute state
paths. Managed Git Bash is on PATH after Pixi; Pixi remains the exposed Git owner.
Kimi and Claude receive supported Git Bash environment overrides. Pi receives
a missing-default `shellPath`, preserving an explicit device choice.

Under `%USERPROFILE%\.local\bin`, run `dotfiles-powershell.cmd`,
`dotfiles-pwsh.cmd` (with PowerShell 7 installed), or `dotfiles-cmd.cmd`.
A full install supplies portable Clink for CMD. The `desktop` bundle adds
[Starship profiles and shortcuts](WINDOWS_STARSHIP.md) and the
[Mocha color scheme](CATPPUCCIN.md). On workstations it also manages
[Orca's portable terminal preferences](ORCA.md#catppuccin-terminal-colors).
Use the separate Orca adapter for installation, version checks,
[SSH discovery and WSL 2 pairing](ORCA.md#ssh-and-wsl-hosts-in-the-windows-app).
For [private Feishu dispatch](ORCA.md#private-feishu-dispatch-on-windows),
select `opencode`, open Orca and
[set up MiniMax through local Magpie](ORCA.md#select-minimax-for-new-opencode-chats).
Start Magpie again after signing in to Windows if it is stopped.
Install the [bot's model and approval policy](ORCA.md#require-windows-approval-for-commands-and-edits).
Run `.\deployment\orca.ps1 -Action dispatch-check` to verify the gateway
and the Feishu Dispatch catalog for DeepSeek V4.1 Flash 1214 Max.
Then [test one local prompt](ORCA.md#test-a-local-prompt-before-pairing)
with `.\deployment\orca.ps1 -Action dispatch-test`. Confirm **Ask for approval**
in the new side chat before sending. This uses one DeepSeek turn.
The policy exempts only `orca --help` from shell prompts. For
[read-only T9K status](ORCA.md#allow-read-only-t9k-status), bind the
reviewed local monitor separately in the bot folder.
For [owner DM dispatch](ORCA.md#dispatch-without-feishu-buttons), bind
the verified OpenCode conversation and SSH route on this device.
[Session reports](ORCA.md#what-the-session-report-includes) show workspace,
tab, agent, current state and a dated summary when available. Copy the
full `pane@fingerprint` target for a follow-up. Status checks and prompts
to named idle workers need no Feishu approval button.
To [send a task to ChatGPT Dot](ORCA.md#send-a-task-to-dot-on-windows),
bind the signed-in Gmail account, Dot address and Windows computer name
on this device. Use `dot <task>` for Windows by default or `mac <task>`
after pairing the Mac. With `send dot fallback orca <chat-id> <task>`
you can name one idle worker to take over if Dot explicitly declines.
For a direct worker prompt, use `prompt orca` or `prompt herdr`.
The separate [`/dot` command](ORCA.md#draft-a-message-for-chatgpt-dot)
returns a draft for you to copy.
Keep Feishu, ChatGPT and bot sign-ins on the host. The desktop bundle
does not register a message listener or replace an account.

### Windows Terminal

Only native Windows reads [the shared settings](../deployment/windows-terminal/settings.json).
The `desktop` bundle fills missing preferences in Stable, Preview and unpackaged
Terminal settings under `%LOCALAPPDATA%`. When none exist, it seeds Stable
with [Terminal's first-run profile](https://github.com/microsoft/terminal/blob/v1.25.3131.0/src/cascadia/TerminalSettingsModel/CascadiaSettingsSerialization.cpp#L271-L292).
It looks for PowerShell Core in the standard Program Files, Store, .NET tool
and Scoop locations and falls back to Windows PowerShell. Existing files
keep their choice, including an omitted `defaultProfile`.
New defaults use CaskaydiaMono Nerd Font Mono, acrylic at 65% opacity,
half-width alphanumeric input and plain-text copying with automatic copy on
selection off. New Starship profiles use Catppuccin Mocha.
The font must be installed separately. Windows may list it as
`CaskaydiaMono NFM`.

Each edition keeps its default shell, window size, profile order, explicit
colors, font choices and custom shortcuts. A changed file gets a private
backup in `%USERPROFILE%\.local\state\dotfiles\backups\windows-terminal`
before the adapter writes JSON. An unchanged file keeps its comments and
timestamp. Without `desktop`, only an existing generated Nu profile with no
command line gets the managed shell launcher.

All managed shells can use [Yazi previews](YAZI.md). Native Windows reads
the merged Yazi files, flavor and Office previewer from
`%APPDATA%\yazi\config`. The managed shell defaults point `YAZI_FILE_ONE`
at PortableGit's `usr\bin\file.exe` without putting all of Git's Unix
utilities ahead of the Windows commands on PATH.

Pixi owns the supported common environments, including RTK, uv, Nushell,
Tailspin, less, zoxide and Node. Pixi and Chezmoi themselves are resolved from
the shared release policy (`deployment/releases.tsv`): the deployment reads the
provider's stable channel, verifies the publisher's digest, and records the
accepted result in `~/.local/state/dotfiles/installations.tsv`. An ordinary
apply reuses a proven installation or repairs it from the bytes its receipt
names; it never advances a release. `-ReleaseUpdate LIST` (or `all`) advances
the selected components from the [Windows release adapter](../deployment/windows-releases.ps1).
It runs only the manager stage. Preflight is scoped to the selected components
and their receipt. The plan is read-only. Upgrades require a strictly newer
verified candidate. See the [release tests](../tests/test_windows_releases.py)
for scoped preflight, concurrent applies, digest verification, and recovery.

An interrupted update recovers from the last accepted receipt. If the first
publication was interrupted before it had a receipt, deployment preserves the
file and reports it for manual disposition. Unproven device files are preserved
and reported. `DOTFILES_PIXI_BIN` and `DOTFILES_CHEZMOI_BIN` remain device-owned
inputs for one run. See the [deployment boundary](DEPLOYMENT_BOUNDARY.md#verified-releases-and-the-installation-record).

See [windows-assets.json](../deployment/windows-assets.json) for pinned assets
and the [release catalog](../deployment/releases.tsv) for stable-channel
components including Git Bash. Downloads are SHA-256 verified before
extraction or execution. Rustup installs its manager with no
default compiler toolchain. Windows build SDKs and graphical session
prerequisites remain explicit, on-use dependencies. Rclone is a common Pixi
default; managed Nu and Git Bash receive the `pvc:` remote overlay and the
`pvc-pull`, `pvc-push`, and `pvc-ls` shortcuts. Existing rclone configuration
and T9K forwarding remain device-owned. See [managed rclone](RCLONE.md).

A device that predates the installation record is adopted only when
`deployment/windows-adoption.tsv` proves its installed bytes by the
normalized member digest, and the probe agrees with the historical version.
A version string alone is not proof. That table carries the same six-column
record as the shared `release-adoption.tsv`; consolidating them moves the two
Windows rows unchanged into the shared table and changes the one catalog
value in `deployment/windows-releases.ps1`.

PortableGit ships internal filesystem links. The installation has its own
lifecycle. A repeat apply of the same pin reuses the verified installation
and leaves its tree untouched. The reuse requires every launcher
(`bin/git.exe`, `bin/bash.exe` and `git-bash.exe`) to be a regular file and
git to report the pinned version: an incomplete runtime is replaced instead
of reused, and the recovery backup beside it is not discarded on that
decision. A different pin is extracted into a confined staging location and
must expose the same three launchers as regular files and report the pinned
version before it replaces the active runtime, so an incomplete extraction
never takes the device's Git Bash away.
The replaced tree is removed one entry at a time: a vendor link is removed as
a link and never entered, so the device file behind it survives. The
installation root and the launcher paths are checked for reparse points, and a
substituted destination or parent path is refused.

The previous runtime moves aside into `.git-bash.previous` beside the
installation before the new one is published, and a failed publication
restores it, so the device keeps a usable Git Bash and a retry starts from a
known state. That recovery directory carries a marker, which is the
deployment's evidence that it owns it. The marker is read without following a
link, and a device file that carries the marker's name is neither removed nor
overwritten: an upgrade stops with a diagnostic while such an entry occupies
the marker path. A sibling entry at the recovery path without the marker
belongs to the device: it is never deleted and never restored as a runtime.
An upgrade that must move the active runtime aside stops with a diagnostic
while such an entry occupies the recovery path, so the entry stays untouched
until it is moved aside by hand. An interrupted publication leaves a marked
recovery directory, which the next run recovers before it stages the new
runtime: the last verified runtime becomes the active runtime again, the
unverified candidate at the installation path is discarded, and the
known-good tree stays the rollback source until the new publication is
verified. A failed publication restores that tree instead of the candidate.

The [agent provider catalog](../deployment/agents/providers.tsv) selects the
Bun projects and CodeGraph. Its `enabled` switch controls which selectable
agents the default `all` selection installs; the shipped `kimi`, `qoder`, and
`commandcode` switches are `no`, and an explicit `-Agents` name still selects a
switched-off agent. Qoder uses its pinned native Windows release manifest with the
same SHA-256 verification. The verified executable is copied directly to
`.qoder/bin/qodercli/qodercli-<version>.exe`; both managed Qoder commands invoke
that pin. Existing vendor dispatchers, older versions and device state survive.
Cached binaries and downloaded payloads must report the exact pinned version;
an invalid cache is repaired only after the replacement passes verification.
Bun projects live under
`.bun/managed`; existing global Bun and Pixi registries survive. Omitted agents
keep their launchers and their last successful records in `agents.lock.tsv`.
The installer publishes selected records after the agent checks succeed.
Native command launchers
bind JavaScript entries to the validated `DOTFILES_NODE_BIN` override when
supplied, or managed `.pixi/bin/node.exe` by default. Git Bash companions use
the same selected runtime. CodeGraph MCP registrations spawn `node.exe` plus the pinned
`npm-shim.js` directly because a `.cmd` launcher is not universally executable
by a client's stdio subprocess implementation. Bootstrap creates no index.

Git Bash receives bare POSIX companion launchers alongside native `.cmd`
launchers for the agents, CodeGraph and bunx. Each companion invokes the pinned
managed runtime; shell discovery is included in the native acceptance gate.

The same raw payload catalog copies real skills/instructions without executing
their helpers. The same Chezmoi client-merge template stages all configs before
replacing any; device values and separate auth/trust/session files survive.
Native Nu and uv files deploy under `AppData/Roaming`; pip uses `pip/pip.ini`.
Only source-owned Nu settings are copied there: existing history, plugins and
unrelated files are preserved. Interactive `logs` uses Tailspin; zoxide uses the
explicit managed data directory. Native Nu startup artifacts also have a real
RoamingAppData discovery adapter.

Windows Known Folder APIs ignore changed HOME/USERPROFILE/APPDATA in several
Rust directory helpers. An isolated launch establishes absolute XDG roots
**before** Nu starts; setting them inside env.nu is too late for its pre-resolved
configuration/autoload paths. Applying to the ordinary native home also deploys
the normal RoamingAppData files, but this Linux environment cannot establish
unredirected native discovery. The native disposable-home tests retain the XDG
startup boundary and use no individual `--config` flags. They never scaffold
the CI user's actual Known Folder. Redirected enterprise profile policies need
separate native validation. [Pinned Nu resolver](https://github.com/nushell/nushell/blob/0.117.0/crates/nu-config/src/resolve.rs),
[native environment access](https://github.com/nushell/nushell/blob/0.117.0/crates/nu-config/src/env_access.rs).

`dotfiles-history.cmd` exposes status, explicit first-device/join setup, import,
and sync. New deployments report pending activation and retain offline history.
The Windows console adapter masks all attached-console activation input with
GetConsoleMode/SetConsoleMode and restores the original mode after the child
exits. Redirected/non-console input or output is rejected before starting auth.
Cancellation terminates and waits for the child before restoring input mode.
Hosted Hub authentication remains Atuin's browser flow; account credentials,
TOTP and the shared key remain outside git and command arguments.

Native Nu migration requires an explicit selected file:

```text
dotfiles-history import nu --file C:\selected\history.txt
dotfiles-history import nu-db --file C:\selected\history.sqlite3
```

The wrapper never invokes Atuin's Windows Nu Known Folder importers. Its
version/schema-guarded parser reads only the selected file or read-only SQLite
snapshot, stages unauthenticated rows, runs native secret pruning, transfers
accepted metadata, then builds the native encrypted record store. The explicit
`nu-file`/`nu-db-file` aliases expose this adapter on every platform for parity
checks. Pin 18.23 text behavior counts only LF-terminated lines, preserves CR,
skips invalid UTF-8 and expands literal `<\n>`. SQLite preserves lossy text,
exit/cwd, signed session hex, and the pin's **unscaled** duration_ms. Timestamps
that cannot fit the native integer history schema fall back to epoch. Import
markers are local and original files stay unchanged. File logging, including
the search/daemon/AI child overrides, is disabled to prevent native-home logs.
[Pinned native import mapping](https://github.com/atuinsh/atuin/blob/v18.23.0/crates/atuin-client/src/import/nu_histdb.rs).

## The pinned Magpie CLI on native Windows

For the desktop app, use the separate
[collaboration command](COLLABORATION_HOST.md#windows-x64).

A full native Windows deployment installs the pinned Magpie CLI. The shared
release catalog `deployment/magpie/releases.tsv` owns the version every
target shares and the SHA-256 digest that verifies each asset; the Windows
adapter consumes its `windows-amd64` row and never resolves a release at run
time. The download must use HTTPS and the payload is verified against the
catalog digest before it is executed or placed. Windows ARM is outside the
supported architecture matrix, so the `windows-arm64` row is never consumed
here.

The binary lives at `~/.local/share/dotfiles/magpie/bin/magpie.exe`, beside
the POSIX companion that Git Bash runs. The native launcher
`~/.local/bin/magpie.cmd` starts the pinned binary; the bare POSIX launcher
in the same directory belongs to the source application and is never
rewritten. A binary found at the managed CLI path is hashed before it is
executed: only bytes matching the catalog digest are reused, and the
`--version` check runs only after that. A device binary whose digest differs
is preserved unchanged and fails with a diagnostic that says to move it
aside; it is neither executed nor overwritten. The `.cmd` launcher resolves
the binary relative to `%~dp0` instead of embedding the home path, so non-ASCII
names and literal percent characters do not become batch-file text. It disables
delayed expansion to preserve exclamation marks. These paths still need native
Windows verification.

Both managed launchers (`~/.local/bin/magpie.cmd` and the POSIX companion
beside the binary) are preflighted before the binary is downloaded or either
launcher is written. A byte-identical launcher left by an earlier run is
adopted without a rewrite, which keeps repeated runs idempotent. Any other
existing launcher — a device file, a directory, or a symlink — is preserved
and fails with an actionable diagnostic before the CLI or a launcher is
mutated. The normal symlink guards on all other managed paths still apply.
The deployment reads no credential, writes no provider key, and starts no
service.

This slice installs the CLI only. The model gateway, the provider catalogs,
the credential store, the client wiring, and the service lifecycle stay
outside the Windows boundary: the catalogs and the POSIX engine are kept out
of the Windows home, and the deployment does not wire Claude Code, Pi, or any
other client to a gateway. `-Plan` reports the two apart, so an installed CLI
is never read as a gateway-ready deployment:

```text
magpie.cli             the CLI this run installs
magpie.version         the pinned version from the shared catalog
magpie.target          windows-amd64
magpie.url             the pinned release URL
magpie.sha256          the pinned digest
magpie.path            .local/share/dotfiles/magpie/bin/magpie.exe
magpie.gateway         false on native Windows
magpie.gatewayReason   why the gateway wiring is not part of this run
magpie.reason          why the CLI was skipped, when it was
```

The CLI is installed by default in a full deployment. `-NoMagpie` turns the
step off for one run, `DOTFILES_MAGPIE=false` turns it off for the device,
and the restricted modes (`-ApplyOnly`, `-AgentsOnly`) never install it; each
skip prints its reason. Those runs read no Magpie release catalog, report no
pin in the plan, and do not reject symlinks at the Magpie-only CLI/launcher
paths they will not write; the plan still keeps the two slices apart.

These checks are source-reviewed and covered by the public fixture tests;
the Windows behavior tests run only where PowerShell is available. The
installed CLI did not wire a gateway or provide native acceptance evidence.

Run `tests/native/windows.ps1` on Windows for the native acceptance gate.
For a host deployed with `-SkipPixiCodex`, run
`tests/native/windows.ps1 -Role workstation -SkipPixiCodex`. This excludes
only the secondary Pixi Codex environment from installation and reapplication.
The gate still checks the pinned Bun Codex agent. A passing report with
`skip_pixi_codex: true` covers only this profile. Run the gate without the
switch to verify the default installation.

The workflow uses windows-2025 for both roles with read-only permissions and pinned
Actions. It exercises actual installs/reapplication, stock PowerShell, managed
Nu/Git Bash paths, TUNA discovery, all five skill-discovery interfaces, native
MCP launches/connections, temporary CodeGraph indexing only, and real Windows
console/history/sync fixtures. Uploaded artifacts contain reports only.
Both roles passed natively in run
[38524061998](https://github.com/JoJoTsui/dotfiles/actions/runs/38524061998),
before the Magpie CLI changes described above. Those changes still need a native
Windows gate; [Windows evidence](verification/windows.md) records the earlier
result and the two gates left deferred for an interactive Windows host.

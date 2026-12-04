# Native Windows deployment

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
the complete Nushell/Bash/Zsh environment. Native Windows supplies Nushell and
PortableGit's Git Bash. Ordinary deployment changes neither system PATH, account
login shell, registry, Known Folder registration, nor driver/toolchain settings.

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

Pixi owns the supported common environments, including RTK, uv, Nushell,
Tailspin, less, zoxide and Node. Pixi and Chezmoi themselves are resolved from
the shared release policy (`deployment/releases.tsv`): the deployment reads the
provider's stable channel, verifies the publisher's digest, and records the
accepted result in `~/.local/state/dotfiles/installations.tsv`. An ordinary
apply reuses a proven installation or repairs it from the bytes its receipt
names; it never advances a release. `-ReleaseUpdate LIST` (or `all`) advances
only the named components (Pixi and Chezmoi today) to a strictly newer release
and runs only the manager stage, without applying source, skills, agents, or
shell preparation. Its plan and its state preflight select only those managers
and the installation receipt: an unrelated agent, Magpie, or asset catalog is
neither read nor required, and a device alias on a path the update never writes
cannot block it. It also creates no state up front: download scratch is made
on demand behind the safe-path guard, and the selected manager and receipt
create their own parents, so an unrelated `.config` or `.cache` entry is never
followed. An apply holds a per-home manager lease from the state preflight
through the last receipt write, so a second apply waits instead of reading a
receipt another run is about to replace; the lease is an OS file handle and is
released by process exit. A plan takes no lease and stays read-only. A
candidate that is older, an equal numeric release spelled
differently, and a version the native comparator cannot order all preserve the
accepted installation at its exact accepted version. The
record carries the archive digest and the installed member digest separately,
so a repaired Pixi zip is proven without executing it and the installed
`pixi.exe` is proven before its probe runs. A standalone download is staged as
`.exe` so Windows PowerShell classifies the verified bytes as a program for
the probe; an archive keeps `.zip` and only its verified member is ever run.
The live manager is replaced in one filesystem operation: a failed receipt
write restores the displaced accepted bytes, and a run killed before the
receipt is recovered on the next apply from the digest-checked transaction
backup, offline, at the accepted version. A cold publication interrupted
before its receipt keeps its verified bytes: the next run preserves them and
reports manual disposition rather than guessing, and a pending-publication
record remains a T02 design item. A backup that is a link is never
hashed or published; recovery copies a matching regular file into a fresh
sibling this run owns, confirms the copy, publishes from it, and leaves the
source path intact. Cleanup removes only the GUID-named backup this
transaction created, never a device file that shares the prefix. A
device file at a managed path
without that proof is preserved and reported, never executed or replaced;
`DOTFILES_PIXI_BIN` and `DOTFILES_CHEZMOI_BIN` remain device-owned inputs for
one run and are never recorded as the managed installation.
[Deployment boundary](DEPLOYMENT_BOUNDARY.md#verified-releases-and-the-installation-record)

The remaining upstream Windows exceptions are in
[windows-assets.json](../deployment/windows-assets.json): Bun baseline, Atuin,
PortableGit, Helix with its runtime, jq and Rustup. Each download is SHA-256
verified before extraction or execution. Rustup installs its manager with no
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

The eight Bun-managed agents and CodeGraph use the same manifests and frozen Bun
locks as Unix. Qoder uses its pinned native Windows release manifest with the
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

Run `tests/native/windows.ps1` on Windows for the native acceptance gate. The
workflow uses windows-2025 for both roles with read-only permissions and pinned
Actions. It exercises actual installs/reapplication, stock PowerShell, managed
Nu/Git Bash paths, TUNA discovery, all five skill-discovery interfaces, native
MCP launches/connections, temporary CodeGraph indexing only, and real Windows
console/history/sync fixtures. Uploaded artifacts contain reports only.
Both roles passed natively in run
[38524061998](https://github.com/JoJoTsui/dotfiles/actions/runs/38524061998),
before the Magpie CLI changes described above. Those changes still need a native
Windows gate; [Windows evidence](verification/windows.md) records the earlier
result and the two gates left deferred for an interactive Windows host.

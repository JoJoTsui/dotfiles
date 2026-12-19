# Legacy apply

The public `bootstrap.sh` is not operable against the legacy T9K home. Its
state-root guard rejects the home's symlinked `.local`, `.config`, `.codex`,
`.cache`, and similar entries, and the agent-payload/client-settings validators
reject symlink ancestors. Running it anyway would write through the symlinks
into the live tree and could replace device-owned files.

`deployment/legacy/apply.sh` is the targeted alternative. It applies only the
files listed in `deployment/legacy/apply.tsv`:

- agent-stack executables: health, `codex-herdr`, the managed resume command the
  Herdr launcher reaches for, the hook installer, the host-up command,
  `nu-login`, the Herdr status helper, and the custom Codex resume hook;
- the shared history action helper, whose legacy opt-in routes through the
  local-storage launcher;
- `dotfiles-dev-check` and `dotfiles-handoff` in the agent group;
- the DeepSomatic installer, which copies the runtime tree into a prefix such
  as `/opt`;
- the Herdr config.

For Codex the agent group also refreshes the Herdr terminal handling in
existing managed Bun launchers at `~/.bun/bin/codex` and `~/.local/bin/codex`.
It keeps their installed entry point and runtime paths. Missing launchers
and device-owned regular executables are reported as `SKIP`.
The adapter also upgrades the previous stock `with-proxy` by its SHA-256.
A device's own proxy launcher stays in place.

It deliberately excludes client settings, agent instruction blocks, shell rc,
authentication, `.caveman` runtime state, worktrees, and packages. Use
`link-home.sh` for the symlink topology and this adapter for the listed files.

```bash
bash deployment/legacy/apply.sh --check
bash deployment/legacy/apply.sh --dry-run
bash deployment/legacy/apply.sh --apply          # only with owner permission
```

`--check` reports `OK`, `DRIFT`, `MISSING`, `FOREIGN`, or `CONFLICT` and exits
nonzero on drift. `--dry-run` prints the planned writes and unified diffs.
`--apply` backs up an existing target as `<target>.bak.YYYYmmdd-HHMMSS`,
publishes from a sibling temporary file with an atomic rename, and applies the
manifest mode. It refuses symlink targets and any target that resolves
outside the live tree. It never creates missing parent directories.

The global integration adapter records the observed Herdr integration state of
the kind it manages in `~/.local/state/dotfiles/herdr.tsv`, the same record
the public deployment writes, so the health check can report the live state on
a legacy host. The observation needs the status helper, so a host installs the
agent stack with this adapter before the integration adapter records the
state; without the helper the adapter names the gap and leaves the record
alone. A row of another owner stays untouched, and a replaced record reaches
the recovery journal.

`--groups agent` selects only the agent-stack files. `--groups config` selects
Herdr and an existing stock Atuin config. The adapter upgrades the known
pre-filter Atuin file and keeps its permissions. It skips custom or missing
configs and symlinks. For a device override, merge the
[`history_filter` entries](../dot_config/atuin/config.toml) locally.
`--groups tool` selects the DeepSomatic installer.
`--groups all` (the default when the flag is absent) selects every manifest
group. `--targets` narrows either selection to comma-separated
target paths from the manifest; unknown targets fail before any writes. An
unknown group name also fails before any write, so a mistyped group is never a
silent no-op. The membership check reads only the manifest's file records: a
blank or comment line, such as the manifest's own header, names no group and
no target, so naming one fails like any other unknown selection. A name is
compared literally, so a spelling such as `\141gent` is unknown rather than a
decoded `agent`. An explicit `--groups` or `--targets` selection must carry
names: an empty selection or an empty comma-separated member is refused
instead of selecting everything, while the absent flag still selects
everything. For a focused restart repair on a legacy home, use:

```bash
bash deployment/legacy/apply.sh --check --targets .local/bin/dotfiles-agent-health,.local/bin/dotfiles-host-up,.config/herdr/config.toml
```

Use the same selection with `--dry-run` or an authorized `--apply`. Keep the
legacy `nu-login` until its shared environment is migrated: the managed wrapper
requires `_dotfiles_can_start_nu`, which older live `.env_core` files lack.

## BIOxAI commands and guides

Preview these two independent changes from the checkout. To select just one
command, use its single target path. Neither preview needs a skill fetch.

```bash
targets=.local/bin/dotfiles-dev-check,.local/bin/dotfiles-handoff
bash deployment/legacy/apply.sh --targets "$targets" --dry-run
bash deployment/legacy/agent-integrations.sh --guides --dry-run
```

`--guides` selects the [catalog](../deployment/agent-payload/targets.tsv)'s
file and block entries. It copies `BIOXAI.md`, `COLLABORATION.md`, `CLIENTS.md`
and `RTK.md` into `~/.agents` and refreshes the shared Linux instructions in
the seven listed destinations. Keep personal text outside the managed markers.
The adapter preserves existing file modes and leaves settings, agent
definitions, skills, retired destinations and the separate T9K jobs block alone.
An apply with changes records its recovery journal under
`~/.local/state/dotfiles/guides/`.

After verification and explicit account-home authorization, apply the desired
steps and check for remaining drift. A check exits nonzero on drift.

```bash
bash deployment/legacy/apply.sh --targets "$targets" --apply
bash deployment/legacy/apply.sh --targets "$targets" --check
bash deployment/legacy/agent-integrations.sh --guides --apply
bash deployment/legacy/agent-integrations.sh --guides --check
```

Use [development checks](DEV_CHECKS.md) to inspect existing tools. Add
[scientific environments](RESEARCH_SKILLS.md#environments) separately as needed.

## Incremental deployment on the legacy T9K host

The legacy host is not a chezmoi home: its entries are symlinks into the live
tree, so the public bootstrap refuses it. The incremental deployment is the
set of explicit adapters, in this order:

```bash
# 1. The repo-owned agent stack, the history helper, and the Herdr config.
bash deployment/legacy/apply.sh --check
bash deployment/legacy/apply.sh --dry-run
bash deployment/legacy/apply.sh --apply

# 2. The approved global agent policy: instructions, skills, client settings.
bash deployment/legacy/agent-integrations.sh --check
bash deployment/legacy/agent-integrations.sh --apply

# 3. The T9K job automation.
bash deployment/legacy/agent-integrations.sh --t9k-jobs --check
bash deployment/legacy/agent-integrations.sh --t9k-jobs --dry-run
bash deployment/legacy/agent-integrations.sh --t9k-jobs --apply

# 4. The symlink topology of the home. The utility relinks by default; with
# --links-only it leaves the agent-stack preparation to the adapters above.
bash deployment/legacy/link-home.sh --check
bash deployment/legacy/link-home.sh --dry-run
bash deployment/legacy/link-home.sh --links-only
```

The order matters in one place: the integration adapter records the observed
Herdr integration state, and the observation needs the status helper that the
first adapter installs. Every other adapter is independent, and each one is
safe to run again.

Two constraints belong to this host:

- The proxy launcher stays the live tree's own `with-proxy`. It does not know
  the `--if-available` option, so the Codex launcher asks the launcher before
  it uses the option and keeps the plain proxied route when it cannot answer.
  That launch depends on the proxy stack, so the narrow health check keeps
  the proxy readiness for such a launcher.
- The shell startup files are links into the live tree. The tree holds the
  managed bytes, so a link carries the current configuration, and the
  rehearsed shell migration replaces them with the rendered resources it
  prepares. Linking them is the last step, not a repair.

## Agent package updates on the legacy home

The managed `dotfiles-agents install` and `dotfiles-agents update` commands can
target the legacy home without manually deleting its Bun-global or vendor
launcher links. They still call the public bootstrap, but only in the targeted
`--agents-only` / `--agent-update` modes. Before the public state-root guard,
bootstrap identifies the live tree shared by at least three of `.local`,
`.config`, `.cache`, `.pixi`, and `.bun`, then uses that tree as the deployment
home. It prepares `.local`, `.config`, `.cache`, `.pixi`, `.bun`, `.codex`,
`.claude`, `.kimi-code`, `.pi`, `.qoder`, `.minimax`, `.minimax-code`,
`.minimax-code-install-logs`, `.cargo`, `.rustup`, `.agents`, `.opencode`,
`.codegraph`, `.herdr`, `.dsh`, and `.dsh-tui`: missing roots are created under
the live tree and linked into the account home; a conflicting file, directory,
or symlink is moved to `<path>.bak.<UTC timestamp>` first. A full deployment or
an explicitly supplied `--home` remains a failure at the copy-mode boundary.
A symlink inside the live tree is still refused rather than followed.

Topology changes are journaled under
`<live-root>/.local/state/dotfiles/legacy-agent-links/<batch>/restore.tsv` as
`path|backup`; `NEW` marks a previously missing root. The same preparation
normalizes the managed skill roots `.agents/skills`, `.claude/skills`, and
`.minimax/skills`: a legacy alias such as `.minimax/skills ->
../.agents/skills` is backed up and replaced with the regular copy root the
repository manages. To roll back one entry, remove the prepared symlink or
directory and move its backup back, or remove the new link/directory for a
`NEW` row. The adapter never merges a displaced directory silently; its bytes
remain in the backup for review.

Selected launcher symlinks are validated as a set before any of them move.
Recognized links are moved, not copied or followed, into a private batch under
`<live-root>/.local/state/dotfiles/agent-launchers/`. The batch's `restore.tsv`
records `path|backup`; the backup preserves the original link text. On a fresh
home the automatic adoption is narrower: only a Bun-global link into the same
package or its platform-specific companion package is retired. An unmarked
regular file or any other symlink still stops the update. The Bun-global package
is left installed, so commands it provides beyond the managed launcher (for
example `mcode-tools`) keep working. `bun remove -g <package>` is optional
cleanup after reviewing those extra commands. Targeted legacy runs accept
compatible newer Bun/Node runtimes; fresh Linux installs still enforce the
exact common pins.

To roll back one link deliberately, remove the managed regular launcher and
move its recorded backup back to the original path. Keep the recovery batch
until the updated agents and their integrations have been exercised.

## Incremental T9K jobs

Use the explicit T9K job mode on the existing symlink-managed T9K host.
The default live root is the parent of this checkout. Use `--home` and
`--live-root` for a disposable rehearsal or a different legacy layout.

```bash
bash deployment/legacy/agent-integrations.sh --t9k-jobs --check
bash deployment/legacy/agent-integrations.sh --t9k-jobs --dry-run
bash deployment/legacy/agent-integrations.sh --t9k-jobs --apply
```

`--check` reports drift and exits nonzero if updates are needed. `--dry-run`
lists the files the adapter would write. Both leave the live tree untouched.
With owner authorization, `--apply` installs `~/.local/bin/t9k-run-job`, the
kubeconfig, runbook and storage probe under
`~/.local/share/dotfiles/t9k-automation`, and a
separate managed T9K block in the supported clients' instruction files.
Personal instructions and the global agent policy block stay intact.

The mode uses the checkout offline and needs no Chezmoi, skill cache, or
cluster access. It stages the plan before writing, confines destinations to
the legacy live tree, and publishes files by atomic rename. A changed apply
prints its private recovery journal under
`~/.local/state/dotfiles/t9k-automation/`. The journal records each replaced
file and its prior mode, or marks a newly installed file as `NEW`.

## Global agent integrations

`deployment/legacy/agent-integrations.sh` is a separate, explicit adapter for
the approved global integration policy. It does not run the public bootstrap.

```bash
# Once, before reboot: prepare reviewed source and the existing settings codec.
with-proxy bash deployment/legacy/agent-integrations.sh --fetch
bash deployment/legacy/agent-integrations.sh --check
# Apply only with owner authorization.
bash deployment/legacy/agent-integrations.sh --apply
```

`--apply` is offline. It stages all files before writing, reuses the public
instruction copier and settings codec, and confines canonical destinations to
the designated persistent live tree. Personal text outside managed blocks
survives. Use `DOTFILES_SKILLS=graphify` with `--fetch`, `--check` and
`--apply` to refresh the pinned Graphify skill. Ordinary legacy startup
preserves existing skill directories. Index creation and project integration
require a separate operator decision.

Serena MCP registrations are removed. Explicit Claude plugin-disable flags stay
false, since deleting them could enable an installed plugin. Other MCP servers,
providers, credentials, trust, and sessions are preserved. The 37 disabled
DeepMind skill directories move outside discovery; shared aliases are handled
once per physical entry. Packages and unrelated skills remain installed.

Recovery batches are private under
`~/.local/state/dotfiles/disabled-integrations/`. `files.*/restore.tsv` records
original paths, backups, and original modes; `NEW` marks a newly created file.
The shared managed-skill inventory is recoverable state too, so it is backed up
and journaled once before its first change in an apply, and an unchanged
inventory is left alone. `skills.*/restore.tsv` records original relative
discovery paths and the moved directories. For an explicitly authorized rollback, revert the source policy
first, then restore the recorded resources and modes. Review `NEW` paths before
removing them. Rerunning the current policy intentionally disables restored
resources again. Interrupted applications retain their backups and can be retried.

### Skill ownership in the legacy tree

The adapter copies a selected skill as a unit and follows the public copy-root
ownership policy, so a device entry never loses to the deployment:

- a symlink at the skill path is preserved and reported; the adapter never
  follows it and never writes through it
- a regular file at the skill path is preserved and reported
- a directory the managed-skill inventory does not record is adopted when it
  already holds the pinned bytes, without a rewrite, and preserved and
  reported when its bytes differ
- a directory the inventory records belongs to the deployment, so the pinned
  copy replaces it and the bytes it no longer carries are gone

The inventory is the same record the public deployment writes,
`~/.local/state/dotfiles/managed-skills.tsv`. The adapter adds its own rows and
keeps every row of another owner. An owned directory is replaced as a unit,
and the replaced bytes are copied into the recovery batch before the change, so
the rollback still restores it. The inventory path is confined to the live tree
and checked before that ownership is read, so an inventory that is a symlink
out of the live tree is refused instead of authorizing an overwrite; a leaf
alias inside the live tree keeps its canonical path. The candidate is staged
beside the canonical destination and published there, so a failed copy leaves
the active owned skill in place. The inventory itself is journaled in the
recovery batch, so a rollback that withdraws a new skill also withdraws the row
that recorded it and a later apply does not overwrite a new device directory.
A preserved entry is reported once per physical
path, because a shared alias names one entry. A preserved entry is not drift:
`--check` reports it and stays green, because the deployment has nothing to
change there.

A copy the tree carried before the inventory existed is reported rather than
replaced. When it already holds the pinned bytes it is adopted, so a later
apply owns it; when the pinned bytes moved on, remove that directory
deliberately to take the new bytes.

`dotfiles-host-up up` invokes the adapter after Mihomo and shell preparation,
then applies the Magpie catalogs and starts the gateway before the Codex daemon
or Herdr restore. Shell preparation runs the source-owned preparer, completion
module, and completion catalog with `HOME` and XDG roots under the canonical live
root, so a symlinked account home cannot block or redirect generated resources.
The Magpie step reads the current checkout's engine and catalogs directly, so an
incremental source update does not depend on stale rendered copies. It sources
the engine in a child shell with `HOME` set to the canonical live root, which
keeps the direct command's account-home guard while using the legacy tree's
real managed directories. For apply it also loads the payload and client-settings
mergers with Chezmoi and XDG roots under that live home, so Claude Code and Pi
receive the same backed-up gateway migration as a full deployment. Missing
cached skill source or a policy/gateway failure stops preparation. Running
clients retain their existing skill catalogs until they restart; the adapter
never restarts them.

The same adapter enforces the source-owned Claude, Codex and Kimi updater
controls without applying provider defaults or replacing device authentication.

## Rehearsed shell migration

`deployment/legacy/migrate-shell.py` accepts a separately rendered and tested
home through `--rendered-home`, plus explicit `--home` and `--live-root` paths.
Its default validates the complete fixed destination set without applying it;
`--apply` requires the same prior owner authorization as other legacy adapters.
Use both simulated profiles and the native shell checks before applying.

It copies prepared Nu modules, generated resources, helpers and desired-state
metadata. The old POSIX environment remains opaque and gets an idempotent
rendered managed block; the old Nu environment becomes a private device hook,
with its missing JOEY/JSHELL bootstrap supplied first. Extra btm/curl completion
imports and existing device hooks survive. Existing Bash startup customization,
Git settings, account state, credentials, history and proxy service layout stay
device-owned. It never starts a shell, service or agent itself.

Destinations and recovery state must resolve inside the explicit live tree.
Each changed file receives an atomic replacement and a private recovery entry
under `.local/state/dotfiles/host-alignment/shell.*/restore.json`, recording its
old bytes and mode or `NEW`. Link the new Zsh/logout top-level files afterward
with `link-home.sh --groups config --links-only`. This leaves strict public
copy-mode guards intact; ordinary shell/history preparation commands still
reject symlink homes. Regenerate their resources in an isolated home and use
this explicit adapter for the legacy tree.

# Legacy home links

`deployment/legacy/link-home.sh` is the maintained, opt-in relinker for the
pre-chezmoi T9K-style home layout. Ordinary deployments never use it: the
public boundary applies this repo in **copy mode**, and `deployment/` is
excluded from `$HOME` by `.chezmoiignore`.

Use it only when the host's home entries are already symlinks into a live tree
that contains this checkout, for example:

```text
/t9k/mnt/.bashrc -> /t9k/mnt/joey/SHELL/.bashrc
/t9k/mnt/.qoder  -> /t9k/mnt/joey/SHELL/.qoder
```

The live tree is the **parent of the repository checkout**, not the chezmoi
source state. The script never runs a Chezmoi apply. Running it on a managed
host would replace copy-mode files with symlinks. Do not do that.

A full link pass targeting the account's own `$HOME` also loads the linked
`.env_core` and runs host preparation from the current checkout. It checks
Mihomo, shell resources, client integrations, Magpie, the Codex daemon and
the OpenCode shared service before preparing the saved Herdr session. It
starts missing services through the proxy and leaves healthy ones running.
On Linux, if `~/.config/orca/orchestration.db` exists, the relinker then
[restores the Orca server](HOST_UP.md#restore-orca-on-t9k) on
`127.0.0.1:16768`. This uses the existing pairing and leaves a healthy
server running. Use `--no-agent-services` to skip Codex, OpenCode and Orca.
The earlier `--agent-services` flag still works. On a host with a
persistent `.codex` directory, the relinker also refreshes the managed Codex
launchers, the proxy launcher, the Herdr wrapper, the resume command, and the
SessionStart hook. Install the health script through the approved legacy apply
before running host preparation.
On a migrated history host, preparation also restores the notebook-local
SQLite databases from the persistent history snapshot. The `.local` link
preserves the launcher and snapshots, not the active SQLite/WAL files; see
[shared history](SHARED_HISTORY.md#legacy-restart-recovery).
Use `--links-only` for topology maintenance without preparation. Partial or
simulated relinks skip host bring-up. If the DeepSomatic installer is present,
a relink checks the installed tree before requesting an update. `--dry-run`
can call it in preview mode. See [host bring-up](HOST_UP.md).

## Usage

From the repository root:

```bash
# Inspect before changing anything.
bash deployment/legacy/link-home.sh --check
bash deployment/legacy/link-home.sh --dry-run

# Relink, restore configured Orca and prepare for remote Herdr attach.
bash deployment/legacy/link-home.sh

# Alternatively, start Herdr locally after the dependency checks.
bash deployment/legacy/link-home.sh --restore

# Relink only the agent roots, or use an explicit source and destination.
bash deployment/legacy/link-home.sh --groups agents
bash deployment/legacy/link-home.sh --source /srv/legacy --home /home/example

# List manifest entries without touching the filesystem.
bash deployment/legacy/link-home.sh --list
```

A legacy host can expose the utility through a convenience symlink such as
`~/link-home`; the script resolves its own symlink chain before locating the
manifest.

The manifest names entries relative to the live tree; the directory must already
exist there. A manifest entry whose source is absent is skipped, and `--strict`
turns that into a failure. To adopt a home-only root such as `.herdr` or
`.lark-cli`, stop the service that owns it, move or copy it into the live tree
first, then run the relinker. Keep the same target name so existing absolute
paths continue to resolve through the symlink. The default source is the parent
of this checkout. The default home is `$HOME`. Both must exist and resolve to
different directories. For applying the listed repo-owned files rather than
links, see
[legacy apply](LEGACY_APPLY.md).

## Safety model

Before writing, the script validates the whole selected set:

- manifest paths are top-level, relative, unique, and contain no `..` or `.`
  components;
- the selected source tree contains at least one entry (an empty or wrong
  `--source` fails instead of silently doing nothing);
- no target would contain its own source, which would create a symlink loop;
- `--strict` makes any missing selected source fatal before any change.

Then, for each selected entry:

- an already-correct symlink is left alone, so repeat runs are idempotent;
- a regular file, directory, or wrong symlink is moved to
  `<target>.bak.YYYYmmdd-HHMMSS` before the new symlink is created;
- a same-second backup collision gets a `-1`, `-2`, ... suffix;
- if symlink creation fails, the backup is moved back;
- missing sources are skipped with a warning, unless `--strict` was used.

`--dry-run` performs the same validation and prints planned changes without
creating backups, directories, or links. `--check` is read-only and exits `1`
when a selected target is missing or points somewhere else.

Exit status is `0` for success, `1` for an operational failure or detected
drift, and `2` for invalid arguments.

## A shadowed entry after a reboot

The home directory and the live tree can live on different storage. On the T9K
container the home is an overlay that is replaced when the pod restarts, while
the live tree under the persistent volume keeps every agent's state. A restart
that drops the home layer therefore removes the links and keeps their targets,
and the client that starts next recreates its own directory on the ephemeral
layer instead of following the link. Everything it writes from that point lands
in a directory the next restart discards.

The drift is visible before it costs anything:

```text
$ bash deployment/legacy/link-home.sh --check --groups agents
DRIFT    .minimax (directory)
[ERROR] drift: 1 wrong, 0 missing, 17 correct, 0 source missing   # exit 1
```

A repair preserves the shadowed bytes before it relinks, so nothing is
destroyed, but the client stops reading them:

```text
$ bash deployment/legacy/link-home.sh --groups agents
[INFO] backup: .minimax -> .minimax.bak.20261206-162057
[OK] linked: .minimax -> /t9k/mnt/joey/SHELL/.minimax
```

Anything the client wrote while shadowed is in that backup and nowhere else; it
is lost at the next restart unless an operator moves it into the live tree.
This is why `dotfiles-host-up up` repairs links before it starts any agent, and
why a run that starts an agent without repairing them can silently fork an
agent's state. `--check` exits `1` for exactly this case, so a post-reboot check
can gate agent startup on it.

## Manifest

`deployment/legacy/home-links.tsv` is the single list of linked entries. Rows
are `group|path`, where `path` is relative to home:

```text
config|.bashrc
agents|.qoder
agents|.minimax
```

Groups are `config`, `runtime`, `dev`, `vscode`, `trae`, `other`, and `agents`.
Add new state roots to the appropriate group and keep the file limited to
top-level home entries. The agent group deliberately includes the Qoder,
MiniMax Code, and MiniMax install-log roots.

## DeepSomatic runtime refresh

A link pass also refreshes the DeepSomatic runtime when the target home carries
`.local/bin/deepsomatic-install`, the command the legacy apply installs from
this checkout. The installer copies its source tree (default
`/t9k/mnt/joey/bio_utilities/deepvariant_opt`) into its prefix (default `/opt`)
with an idempotent `rsync`, so a reboot that keeps `/opt` transfers nothing and
a reset layer is reinstalled. `--links-only` skips it, `--dry-run` only
previews the transfer, and `--check`/`--list` never run it. A prefix the user
cannot write is installed through `sudo`, exactly like the `--system` Bash rc
action. See [legacy apply](LEGACY_APPLY.md) for the installer's own deployment.

Workers can use `--skip-privileged` for the same user-owned link pass without
ever waiting for sudo. It implies `--links-only`, ignores `--system`, and skips
the DeepSomatic installer and account preparation. Use it for a fresh worker
home whose links should point into a trusted mounted live tree:

```bash
bash deployment/legacy/link-home.sh \
  --source /mounted/live \
  --home /mounted/job-env/home \
  --skip-privileged
```

The worker must pre-stage any system-owned files or installers in its image or
persistent environment. The relinker never receives a password and never
attempts an interactive sudo call in this mode.

## System Bash opt-in

`--system` sets the `/etc/bash.bashrc` link to `<source>/bash.bashrc` via `sudo`.
Use it only for an authorized system change on a confirmed legacy symlink host.

```bash
bash deployment/legacy/link-home.sh --system
```

`--system` controls the `/etc/bash.bashrc` link. The separate DeepSomatic
installer can invoke `sudo` for an unwritable prefix. Use `--links-only` to
skip it. On a chezmoi-managed host, the public `--system-config` action manages
a marked block and refuses symlinked system files.

## Tests

The utility is covered by `tests/test_legacy_link.py`, which uses disposable
homes and never touches the real account or `/etc`:

```bash
python3 -m unittest tests.test_legacy_link -v
```

The full suite remains the release gate:

```bash
DOTFILES_TEST_CHEZMOI=$(command -v chezmoi) \
  python3 -m unittest discover -s tests -v
```

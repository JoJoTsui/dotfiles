# Host bring-up

`~/.local/bin/dotfiles-host-up` chains the post-reboot stack instead of starting
each daemon by hand:

```bash
dotfiles-host-up status      # check dependencies without starting services
dotfiles-host-up up          # prepare the host and start the Codex daemon
dotfiles-host-up up --agent-services     # start both shared agent services
dotfiles-host-up up --no-agent-services  # leave both shared agent services alone
dotfiles-host-up up --restore # optional local Herdr startup; not the T9K laptop flow
```

`status` checks the link manifest, Mihomo `9090`, the managed Nu config and
completion loader, the Codex app-server daemon, Herdr, and the health preflight.
`up` repairs legacy links, starts Mihomo, and prepares shell and agent
dependencies. By default the direct command starts the Codex daemon under
`with-proxy` when absent. Use `--agent-services` to also start and check the
OpenCode shared service through the proxy. Use `--no-agent-services` to
skip starting either service. The dependency preflight checks whether the
host is ready before Herdr starts. A failed requested service or preflight
stops bring-up.

On the migrated legacy home, history checks run before agent preparation.
`up` restores notebook-local Atuin SQLite stores from the persistent snapshot
when local storage has disappeared; `status` validates without restoring.
Both verify local integrity and snapshot checksums/counts. An unmigrated
legacy home retains the older WAL-index recovery adapter. A failed history
check stops preparation before agent restore. See
[shared history recovery](SHARED_HISTORY.md#legacy-restart-recovery).

`--restore` additionally starts Herdr and lets `session.json` restore the
workspace, panes, and agents, only after the dependency preflight passes and
the saved configuration enables agent restore. A full health check runs after
Herdr starts. It does not restart a running Herdr server; that
would tear down every pane and agent. Attach afterwards with `herdr`. The repo
Herdr config sets `[session] resume_agents_on_restore = true`; apply it to a live
host only with the owner's permission.

During `up`, with Herdr stopped, the helper validates the saved session and removes
duplicate native session references, preferring panes with explicit resume
commands. It backs up the original snapshot before an atomic replacement.
This handles stale shell references left by the shared Codex daemon: Herdr
0.9.4 uses different deduplication keys for native references and custom resume
commands. A running server's snapshot is never edited by this helper.

`--restart` recycles the selected shared agent services and recovers the
Mihomo supervisor if Mihomo is down. Pair it with `--agent-services` to
restart both services under the current proxy. Herdr stays running.

There is no systemd unit and no login-shell hook. Run the command once after a
reboot; it is deliberately manual because starting or restoring agents is
disruptive. The legacy live host does not receive this command until a permitted
legacy apply.

On the legacy T9K notebook, run this in Bash over SSH **before attaching to Herdr**:

```bash
bash /t9k/mnt/joey/SHELL/dotfiles/deployment/legacy/link-home.sh
```

The approved legacy apply must already have installed the health script into
the persistent live tree and enabled Herdr agent restore. The relinker runs
host preparation from the current checkout. It restores the links, loads
`.env_core` inside the preparation process,
starts the longstanding Mihomo supervisor if absent, prepares the managed Nu
startup and completion generation, starts both shared services through
`with-proxy`, checks CodeGraph and Graphify, and prepares the saved Herdr session.
The full account relinker selects both shared services by default. After
preparation succeeds it also [restores a configured Orca server](#restore-orca-on-t9k).
Pass `--no-agent-services` to skip all three or `--links-only` to stop after
relinking.

Repeat the same command after a failed step or a lost service. It checks
the selected live tree, refreshes Nu resources when their inputs or files
change, and checks the startup configuration and completion loader before
reuse. It checks integration drift and Magpie readiness before applying
repairs. It probes the Codex daemon and checks both OpenCode service status
and API readiness. A failed API probe with a running OpenCode service blocks
restore. Use `dotfiles-host-up up --agent-services --restart` only when
recycling the shared services is safe.

Between Mihomo and the agent daemons, the offline global integration adapter
deploys the official Graphify skill/guidance and excludes Serena and the disabled
DeepMind skill group. Its pinned resources must be fetched once before reboot;
see [the legacy integration adapter](LEGACY_APPLY.md#global-agent-integrations).
An already-running service is reused. MCP servers are launched by their agent
clients on demand; no project is indexed during preparation. Graphify is the
common `graphifyy` package; its exact pin has one owner in
`deployment/common-tools.tsv`.

By default the laptop starts Herdr. For local startup instead, use
`link-home.sh --restore`. Neither path restarts a running Herdr server.
Only after preparation reports success, run this on the laptop:

```bash
herdr --remote ssh://t9kuser@127.0.0.1:23331
```

The laptop's existing SSH forwarding must already expose port 23331. The remote
command starts/attaches to the server on the notebook and resumes the prepared
agents. Do not connect while preparation is running or after it fails. Loading
`.env_core` in the link script cannot modify its parent shell, but the started
dependencies inherit it. The SSH shell separately loads the linked startup files.
This flow does not run the public bootstrap against the legacy symlink home.

## Restore Orca on T9K

Run the normal full `link-home.sh` command once per notebook start.
If the notebook already runs that command at startup, no separate Orca
command is needed. The relinker does not register a boot hook.

On Linux the relinker checks for the existing
`~/.config/orca/orchestration.db` after host preparation. The
[Orca helper](../deployment/legacy/orca-up.py) uses the managed
`~/.local/bin/orca-ide` and the same persistent profile. The `.local`
and `.config` links preserve both. Herdr's `--restore` flag is independent.

The helper also checks the Codex skills `orca-cli` and `orchestration`, even
when Orca is already running. The helper runs `orca-ide skills install` to add
missing skills under `~/.agents/skills/`. The `.agents` link keeps them on the
persistent volume. The helper leaves existing skills in place. If Orca skips a
conflicting directory, inspect that folder under `~/.agents/skills/` and move
it aside before you retry.

The helper verifies that the local runtime is ready and its PID owns
`127.0.0.1:16768`. It reuses an existing server, including one in tmux.
For a stopped server it starts `orca-ide serve` with `--supervise`,
`--no-pairing` and the fixed loopback endpoint. Native supervision covers
server exits while the notebook stays up. The
[Windows tunnel guard](ORCA.md#keep-the-t9k-tunnel-open-on-windows)
reconnects through SSH.

If Orca reports `stale_bootstrap` and no live process, the helper lets
Orca recover its own profile. If the port belongs to another process or
Orca refuses a shared profile lock, inspect the owner before retrying.
Never remove the lock or force a second server.

Check the notebook and then the paired client.

```bash
~/.local/bin/orca-ide status --environment local --json
~/.local/bin/orca-ide orchestration run-list --environment local --json
```

```powershell
orca status --environment T9K --json
orca worktree ps --environment T9K --json
```

Recovery preserves saved work. Check the existing Run and its Dispatches
before assigning any interrupted work. A successful chat turn alone does
not establish that a formal Task completed.

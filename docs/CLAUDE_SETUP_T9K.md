# Claude Code on T9K

The managed remote-compute profile uses the Bash terminal profile for VS Code,
preserves the secondary-shell guard, and sets watcher polling in the rendered
`~/.vscode-server/data/Machine/settings.json`. Inspect that effective file
and the managed shell startup files during a [disposable-home rehearsal](../AGENTS.md#validating-a-change-simulated-host).

If Claude fails with `EINVAL`, identify the failing file operation and check
whether its path is on the T9K network mount. For `ENOSPC`, distinguish a
watcher-limit error from an out-of-space or inode error before changing
configuration.

Check `~/.claude` and the project's `.claude` with `ls -ld` before recovery.
Older setups sometimes linked these directories to container-local `/tmp`.
Back up any recoverable target privately to persistent storage and preserve
project files and credentials. For a Chezmoi-managed home, use the
[preview and rollback workflow](RECOVERY.md). For the legacy T9K live tree,
follow the [legacy adapter's rehearsal and recovery instructions](LEGACY_APPLY.md).
Each live repair requires the operator's authorization.

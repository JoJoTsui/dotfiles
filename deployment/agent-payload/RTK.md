# RTK

Check `rtk --help` for supported wrappers. Prefix each supported command
in a chain separately. Verify that RTK finds a working `rg` on the managed
PATH and use `fd` directly for discovery.

Use the native command or `rtk proxy <command>` for exact source, diagnostics
or machine-readable output. Recover omissions with `rtk recall <hash>` when
a hint is available. Use `rtk gain` to inspect recorded savings.

Keep `rtk hook claude` out of Codex. Its rewrite response lacks the permission
decision required by Codex's `PreToolUse` hook.

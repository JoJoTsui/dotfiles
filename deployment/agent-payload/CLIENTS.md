# Client adapters

## Instruction files

When instructions appear to be missing, inspect the client's effective
home and project files. Put personal edits outside the managed markers.
Check overrides and truncation before assuming the shared conflict policy
took effect.

| Client | What to check |
| --- | --- |
| Codex | `CODEX_HOME` and the project chain from root to cwd. An `AGENTS.override.md` can shadow `AGENTS.md`. |
| Claude Code | Check `CLAUDE_CONFIG_DIR`, `CLAUDE.md` and `CLAUDE.local.md`. A project `CLAUDE.md` can suppress project `AGENTS.md`. |
| Kimi Code | Look for user instructions in `~/.agents/AGENTS.md`. Check project `.kimi-code/AGENTS.md` separately. |
| Pi | Inspect `PI_CODING_AGENT_DIR` and `AGENTS.override.md` for system instructions. |
| OpenCode V2 | Look for concatenated instructions under `OPENCODE_CONFIG_DIR` and project ancestors. Later text may conflict. |
| MiniMax Code | Inspect `AGENTS.md` under `MINIMAX_DATA_DIR`. |
| Qoder | Check `QODER_CONFIG_DIR`, project `AGENTS.local.md` and `.qoder/rules` for truncation. |

## Skills

Check the client's own discovery output before resolving a duplicate.
Pi can also discover `~/.pi/agent/skills`. OpenCode scans
`~/.config/opencode/skills` and project `.opencode/skills`. Review extra
configured paths with the device owner. Leave built-in skills and plugin
payloads under client control.

Use the native skill tool where available. For Qoder, inspect
`qoder skills list`. For MiniMax Code, check its own `skills` directory.
If a required tool is unavailable, use an equivalent only when it preserves
the workflow. Report any remaining gap.

Honor explicit invocation even when a client lists the skill automatically.
Review each integration's prerequisites and authorization before first use.

# 06: Give Codex the pair as two profiles

**What to build:** Codex's supervisor profile exists beside its executor profile, both in the Magpie-owned profile file, so a session can be launched on either route without editing the device-owned base configuration.

**Blocked by:** 03: State the supervision policy once.

**Status:** wontfix

- [ ] The Magpie-owned profile file carries a supervisor profile whose model is the catalog's supervisor route and whose reasoning effort is the strong setting; the executor profile the agent already selects is unchanged.
- [ ] The deployment writes no key into `~/.codex/config.toml`; its existing content guard still passes, and an unowned or device-rewritten profile file is reported rather than adopted.
- [ ] `dotfiles-codex-resume` and `dotfiles-codex-herdr` are unaffected: a restored thread keeps its saved provider, model, and reasoning effort.
- [ ] The catalog row is `enabled=yes` and `status` reports `on`; with `enabled=no` nothing is written and the status line is `gated`.
- [ ] A test proves the supervisor profile's keys, the untouched device configuration, the gated path, and idempotence on a second apply.

## Finding (2026-12-07)

A single Magpie-owned profile file cannot carry both profiles. In a fresh
`CODEX_HOME`, `magpie.config.toml` held the executor keys plus a
`[profiles.supervisor]` table with an intentionally invalid
`model_provider = "does-not-exist"`. `codex -p supervisor debug prompt-input`
still exited 0, so Codex never read that table: `-p supervisor` looks for
`supervisor.config.toml`, and `magpie.config.toml` is loaded only as the
`magpie` profile layer.

A second `magpie-supervisor.config.toml` would need its own copy of the
gateway bearer credential, which Magpie owns. The Magpie CLI has no command
that writes a second profile, so this ticket needs either a Magpie CLI feature
or an explicit ownership decision. The deployment must not invent a second
credential copy.

## Decision (2026-12-07)

The operator asked to enable a self-contained advisor or supervisor mode if Codex has one like MiniMax Code, and otherwise ignore it.

Codex 0.174.0 has no such mode. `codex --help` offers no advisor or supervisor command. `codex features list` shows only the guardian approval family (`guardian_approval` stable) plus multi-agent collaboration features; the guardian reviews permission requests, not the session's work. `codex review` is a one-shot code-review command, not an advisor on the live session. The binary's `codex-auto-review` entry is the same approval reviewer. There is therefore nothing to enable, and the profile pair is ignored.

## Addendum (2026-12-09): the subagent surface, verified

Re-inspection against Codex 0.175.0 in a synthetic `CODEX_HOME` with a fake
Responses provider found the surface the earlier pass did not test: a custom
agent definition at `~/.codex/agents/supervisor.toml` (`name`, `description`,
`developer_instructions`, `model`, `model_reasoning_effort`) registers a
`supervisor` role in the `spawn_agent` tool's `agent_type` enum with its model
pinned, and spawning `agent_type=supervisor` sent the child its request on
that model while the parent ran a different one. `model_provider` in the
definition was ignored (the child stayed on the parent session's provider
even with a dead-port second provider declared), and `sandbox_mode` was
accepted but not applied (the child inherits the parent's sandbox). So Codex
has no self-contained advisor like MiniMax Code's, but it has the checkpoint
subagent OpenCode uses.

The profile pair above stays wontfix. Instead the codex row is
`group/openai-stack|group/conductor|subagent|yes`: the payload copier writes
the definition under its agent-definition ownership rules, nothing enters the
device-owned base configuration, and `status` reads the definition's model.
The pair is effective only in `codex -p magpie` sessions, because children
inherit the parent provider. The same-day executor flip then moved the
codex wiring row and this row's executor to `group/workhorse`, so the
profile's main loop is the cheap route and only the spawn spends the strong
account. See the amendments in `docs/adr/0022-supervise-a-cheap-executor.md`.

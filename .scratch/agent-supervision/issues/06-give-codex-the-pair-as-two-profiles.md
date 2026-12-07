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

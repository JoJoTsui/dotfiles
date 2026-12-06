# 06: Give Codex the pair as two profiles

**What to build:** Codex's supervisor profile exists beside its executor profile, both in the Magpie-owned profile file, so a session can be launched on either route without editing the device-owned base configuration.

**Blocked by:** 03: State the supervision policy once.

**Status:** ready-for-agent

- [ ] The Magpie-owned profile file carries a supervisor profile whose model is the catalog's supervisor route and whose reasoning effort is the strong setting; the executor profile the agent already selects is unchanged.
- [ ] The deployment writes no key into `~/.codex/config.toml`; its existing content guard still passes, and an unowned or device-rewritten profile file is reported rather than adopted.
- [ ] `dotfiles-codex-resume` and `dotfiles-codex-herdr` are unaffected: a restored thread keeps its saved provider, model, and reasoning effort.
- [ ] The catalog row is `enabled=yes` and `status` reports `on`; with `enabled=no` nothing is written and the status line is `gated`.
- [ ] A test proves the supervisor profile's keys, the untouched device configuration, the gated path, and idempotence on a second apply.

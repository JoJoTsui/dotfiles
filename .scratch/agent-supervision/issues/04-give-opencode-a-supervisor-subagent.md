# 04: Give OpenCode a supervisor subagent

**What to build:** OpenCode's repository-owned configuration declares a `supervisor` child agent on the strong route, and the supervisor side of its row is enabled. Its executor keeps whatever the wiring row selects; this ticket does not flip it.

**Blocked by:** 03: State the supervision policy once.

**Status:** ready-for-agent

- [ ] `deployment/client-settings/opencode.jsonc.tmpl` declares one agent record named `supervisor` whose `model` is the catalog's supervisor route and whose `mode` is `subagent`, rendering nothing when the host has no Magpie gateway.
- [ ] The supervisor record carries a `description` that says when to use it and a prompt that points at the shared policy rather than restating it.
- [ ] The executor's configuration is untouched: the template's existing keys and the client's own `model` selection are preserved, and a device that carries its own `supervisor` agent keeps its bytes and is reported.
- [ ] The agent record is not repeated in `cli.json`, and `skills`, `mcp`, and `watcher` keep their current shape.
- [ ] A test renders the template twice and proves the record is stable and the rest of the file is unchanged; a second test proves a device `supervisor` is preserved and reported.
- [ ] The catalog row is `enabled=yes` in the same change, and `status` reports it as `on`.


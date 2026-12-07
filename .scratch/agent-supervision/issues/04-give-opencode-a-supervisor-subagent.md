# 04: Give OpenCode a supervisor subagent

**What to build:** OpenCode's repository-owned configuration declares a `supervisor` child agent on the strong route, and the supervisor side of its row is enabled. Its executor keeps whatever the wiring row selects; this ticket does not flip it.

**Blocked by:** 03: State the supervision policy once; and a wiring row, which OpenCode does not have yet.

**Status:** done

- [x] `deployment/client-settings/opencode.jsonc.tmpl` declares one agent record named `supervisor` whose `model` is the catalog's supervisor route and whose `mode` is `subagent`, rendering nothing when the host has no Magpie gateway.
- [x] The supervisor record carries a `description` that says when to use it and a prompt that points at the shared policy rather than restating it.
- [x] The executor's configuration is untouched: the template's existing keys and the client's own `model` selection are preserved, and a device that carries its own `supervisor` agent keeps its bytes and is reported.
- [x] The agent record is not repeated in `cli.json`, and `skills`, `mcp`, and `watcher` keep their current shape.
- [x] A test renders the template twice and proves the record is stable and the rest of the file is unchanged; a second test proves a device `supervisor` is preserved and reported.
- [x] The catalog row is `enabled=yes` in the same change, and `status` reports it as `on`.


## Comments

OpenCode is not wired to the gateway: `magpie agents` reports its model as `—`,
`wiring.tsv` has no `opencode` row, and its `visible.tsv` and `picked.tsv` rows
do not exist. A supervisor agent whose `model` is `group/conductor` would point
at a route its sessions cannot reach, so this ticket now starts from wiring the
agent: a `wiring.tsv` row, `magpie opencode <group>`, the visibility and picked
rows, and the executor model Magpie writes into the repository-owned
`opencode.jsonc`. Only then does the `supervisor` agent record mean anything.

## Verification (2026-12-07)

OpenCode is wired to `group/workhorse` in `wiring.tsv` with its own visible and picked rows. The `supervisor` subagent record is merged into `opencode.jsonc` only during the gateway migration, with `mode: subagent` and `model: magpie/group/advisor`; the apply-only test proves it is absent otherwise. A device-owned supervisor is preserved and `status` reports the pair as `drift (group/chatgpt)`. The supervisor row is `enabled=yes`, and the migration test asserts `supervision|opencode|group/workhorse|group/advisor|subagent|on`.

The coexistence claim was checked against the installed OpenCode 2.4.5 with a
temporary project configuration holding both an `opencode-go` model and the
`magpie` provider: `opencode models` listed
`opencode-go/deepseek-v4.1-flash`, `magpie/group/workhorse`, and
`magpie/group/advisor` together, and `opencode debug agents` loaded
`supervisor` with mode `subagent`.

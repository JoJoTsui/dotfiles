# 05: Ship the supervisor definition where a client reads a directory

**What to build:** Claude Code, Kimi Code, and Qoder get the same supervisor definition as a file in the directory each client documents, through a managed payload kind that preserves a device entry of the same name.

**Blocked by:** 03: State the supervision policy once.

**Status:** wontfix

- [ ] The payload copier gains one kind that writes a directory of single-file agent definitions, with the ownership rules the skill copier already uses: a device entry of the same name is preserved and reported, the deployment's own entry is replaced as a unit, and the replaced bytes reach the recovery batch.
- [ ] The default definition is written once, in the deployment's source, and rendered into each client's directory in that client's own format: Claude Code and Qoder take the frontmatter their pinned versions read, Kimi Code takes its agent profile file.
- [ ] Each definition names the supervisor model from the catalog, and a test proves a client whose row is gated gets no file.
- [ ] The definition's prompt points at the shared policy; it does not restate the checkpoints.
- [ ] On the pinned client versions, one real round trip proves the definition's model reaches the gateway as the supervisor route; the result is recorded in the ticket and a client that refuses the model id is reported rather than forced.
- [ ] The executor flip for each client is a separate catalog or wiring edit and is not part of this ticket.


## Comments

The copier half is done: `deployment/payload.sh` understands the `agent-def`
kind - a directory of single-file definitions, gated by the client's
`supervision.tsv` row, with the skill copier's ownership rules (a device entry
is preserved and reported, a recorded entry is replaced as a unit, and the
replaced bytes reach a recovery batch with a restore record). The written
definitions are inventoried in
`~/.local/state/dotfiles/managed-agent-definitions.tsv`, and
`tests/test_agent_payload.py` proves the gated path, the preserved device file,
the recoverable replacement, and idempotence.

Still open: no target uses the kind yet. The default definition, each client's
directory and format, and the real round trip need a host with the pinned
Claude Code, Kimi Code, and Qoder clients; this host has none of them, so the
definition content was not guessed.

## Client formats (2026-12-07, read-only inspection of the installed clients)

| Client | Global directory | Extension | Required frontmatter | Model field |
| --- | --- | --- | --- | --- |
| Claude Code 2.1.337 | `~/.claude/agents/` (recursive) | `.md` | `name`, `description` | `model` accepted |
| Kimi Code 2.9.0 | `~/.kimi-code/agents/` and `~/.agents/agents/` (depth 8) | `.md` | `description` (`name` optional) | **none** |
| Qoder CLI 1.1.82 | `~/.qoder/agents/` (top level) | `.md` | `name`, `description` | `model` accepted |

The formats do not carry the same contract. Kimi's agent file has no model
field at all, so a definition there cannot name the supervisor route; the route
would have to be chosen when the agent is launched. Kimi and Qoder also have no
Magpie wiring row, so their supervision rows are gated and the copier
deliberately writes nothing for them today. A uniform "each definition names
the supervisor model" needs a product decision, not another copy adapter.

## Decision (2026-12-07)

The operator chose to ignore the Kimi Code and Qoder supervisor definitions. The `subagent` rows for those clients stay `enabled=no`; no definition files are shipped for them. OpenCode is the only `subagent` adapter.

Addendum (2026-12-09): Codex joined the `subagent` adapters through this
copier — `agent-def|agent-definitions/codex|.codex/agents` with the row
enabled — after a synthetic Codex 0.175.0 run proved the pinned-model spawn.
Kimi Code and Qoder stay parked for the reasons above; Claude Code keeps its
native advisor instead of a definition file.

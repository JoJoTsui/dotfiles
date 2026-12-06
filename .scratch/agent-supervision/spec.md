# Cross-agent supervision: a cheap executor and a strong supervisor

**Status:** ready-for-agent

## Problem Statement

The model catalogs already hold both halves of an efficient arrangement —
`group/workhorse` (DeepSeek V4.1 Flash, MiniMax M3.1 Flash, Zed Luna) and
`group/conductor` (Sol, MiniMax M4, K3.1 Pro) — but each agent is wired to
exactly one of them. An agent therefore runs expensive all the time or cheap
all the time, and nothing reviews its work.

MiniMax Code is the exception: its own advisor runs a second model on the
session, and the deployment now writes the four scalars that turn it on
(`group/advisor`, M4 then K3.1 Pro). The operator wants that shape — cheap
model does the work, a strong model guides and reviews — available for every
agent this deployment manages, not only for MiniMax Code.

The clients do not offer the same mechanism for it. Three shapes exist:

| Client | Mechanism | Evidence |
| --- | --- | --- |
| MiniMax Code | native advisor on the live session | `advisor.*` and `defaultAdvisor.*` keys in its own `config.yaml` |
| Claude Code | named child agent with its own model | `--agents <json-or-file>`; agent definitions on disk |
| OpenCode | agent record with `mode` and `model` | the pinned binary carries `mode: ["subagent","primary","all"]` and a per-agent `model`, and a subagent returns its reply to the parent — but OpenCode is not wired to the gateway, so a supervisor route is unreachable today |
| Kimi Code | agent profile | `--agent <name>`, "custom profiles are discovered from agent directories or loaded via `--agent-file`" |
| Qoder | custom agent | `--agents <json>`, `--agent <name>`, `agents` subcommand |
| Codex | `-p` profile carrying model and effort | `-p, --profile`; profiles live in `config.toml` |
| Pi, DSH, DSH-TUI | none | one model per session; no child-agent surface the deployment can write |

Anything the deployment built without that split would be a lie about two
clients (Pi, DSH) and a second writer of files it does not own (Codex's base
configuration).

## Solution

One catalog declares, per client, the executor route, the supervisor route, and
the mechanism that connects them. Each adapter implements the mechanism its
client really has, and only for a row the operator enables. A row whose
mechanism has no adapter reports `unimplemented` and writes nothing, so the
catalog states the intent and the device states the truth; neither claims the
other.

MiniMax Code's advisor is the first adapter and does not change behaviour: its
fixed target moves from a constant into the catalog. Claude Code is the second:
`magpie claude advisor <group>` is a real field on the installed CLI, it has the
same shape as the MiniMax Code advisor, and the file it edits is one the CLI
already owns, so the deployment reads the result back instead of writing it.

The clients without a mechanism this deployment can write stay disabled, and the
catalog says why rather than implying otherwise. OpenCode, Kimi Code, and Qoder
would need a child-agent definition *and* a gateway wiring row none of them has;
Codex would need a second `-p` profile; Pi and DSH hold one model per session.
Enabling one of those rows before its adapter exists stops the apply by name, and
`status` reports the row as `unimplemented` so an operator sees the finding
instead of a silent skip.

## User Stories

1. As the device owner, I want one place that says which route does the work and which route supervises it, per agent, so that the pair is reviewable instead of implied.
2. As the device owner, I want an agent I disable to keep its written configuration, so that turning supervision off is a catalog edit and not a rewrite.
3. As the device owner, I want a pair whose mechanism nobody implemented to say so, so that I am never told an agent supervises when its client cannot.
4. As the device owner, I want MiniMax Code's advisor to keep working exactly as it does today, so that this change adds no risk to the one agent that already has supervision.
5. As the device owner, I want OpenCode's supervisor to be a real child agent on the strong route, because its configuration is repository-owned and needs no new payload kind.
6. As the device owner, I want every client that reads agent definitions from a directory to get the same supervisor definition, with a device entry of the same name preserved, so that the deployment never overwrites an operator's own agent.
7. As the device owner, I want the instruction that says *when* to consult the supervisor written once, so that five clients cannot drift into five policies.
8. As the device owner, I want checkpoint supervision rather than per-step review everywhere, so that the strong account is spent deliberately.
9. As the device owner, I want `status` to report each pair and its state, so that drift and an unimplemented mechanism are visible and fail the status.
10. As the device owner, I want the executor flip to be per agent and off until measured, so that a cheaper main loop never arrives as a surprise.

## Implementation Decisions

### The catalog

`deployment/magpie/supervision.tsv`, one row per client, same validation style
as the other catalogs:

```text
agent|executor|supervisor|mechanism|enabled
```

- `agent` is the client's name in `deployment/agents/providers.tsv` (`minimax`,
  `claude`, `opencode`, `codex`, `pi`, `kimi`, `qoder`, `dsh`), not Magpie's
  own id for the agent. The catalog names a *client* whose configuration an
  adapter edits; an adapter that needs Magpie's id (`minimax-code`) maps it the
  way `wiring.tsv` already does.
- `executor` and `supervisor` are declared group ids, or `-` when the client
  has no supervisor route. `supervisor` may also name `group/advisor`, which
  exists for the native advisor.
- `mechanism` is one of `native-advisor`, `subagent`, `profile`, `route-only`,
  `none`.
- `enabled` is `yes` or `no`. A disabled row keeps its pair for `status` and
  the plan, writes nothing, and leaves whatever an earlier apply wrote.

Shipped rows: `minimax|group/workhorse|group/advisor|native-advisor|yes`,
`claude|group/conductor|group/advisor|native-advisor|yes`,
`opencode|group/workhorse|group/advisor|subagent|no`,
`codex|group/openai-stack|group/conductor|profile|no`, `kimi` and `qoder`
(`subagent`, no), `pi` and `dsh` (`route-only`, no).

The `executor` column is a constraint, not a wish: an enabled row must name the
group its `wiring.tsv` row names, so the pair cannot drift from what the client
actually runs on. That is why `claude` shows `group/conductor` — enabling its
pair adds a reviewer without moving its main model — and why `codex` shows
`group/openai-stack` rather than the workhorse route its ticket would migrate it
to. Making sessions cheaper is a separate wiring edit.

### Validation

- The header grammar is the existing one: pipe-separated columns, exact count,
  no empty field, a comment allowed only as a whole line.
- Each agent appears once, and must be declared in the provider catalog.
- A non-`-` route must be a declared group in `groups.tsv`; `enabled=yes`
  requires a `yes` row in `wiring.tsv` for the same client, so a pair is only
  enabled for an agent the gateway actually wires.
- `mechanism=route-only` and `mechanism=none` must carry `supervisor=-`, and
  `enabled` must be `no` for them.
- An `enabled=yes` row whose mechanism has no adapter in the running adapter
  fails the apply by name rather than silently skipping. The catalog validator
  accepts the row — an operator may declare a mechanism before it is built — and
  the apply runs a separate adapter check before anything is written, so `status`
  can report the same row as `unimplemented` instead of dying at validation.
- Catalog validation runs before the backup, with the other catalogs.

### Adapters

One adapter per mechanism, each owning only the keys or files ADR 0020 already
entitles the deployment to own:

- `native-advisor` — MiniMax Code and Claude Code. MiniMax Code's fixed target
  becomes the catalog's `supervisor` value; the four scalars, the editor, the
  backup, the forced rewire, and the status line are unchanged. Claude Code's
  advisor is written only through `magpie claude advisor <group>`, which
  validates the route against the live gateway, and is verified by reading
  `advisorModel` back with one trailing context suffix (`[1m]`) stripped, so the
  same route under another suffix is not a change. Ticket 07 records the
  evidence.
- `subagent` — a child agent whose `model` is the supervisor route. OpenCode
  takes it inside the repository-owned `opencode.jsonc`; Claude Code, Kimi
  Code, and Qoder take it as a definition file in the directory their client
  documents.
- `profile` — Codex. The pair is two profiles: the executor profile the agent
  already selects, and a supervisor profile naming the strong route. The
  deployment may only write the Magpie-owned profile file; a profile it cannot
  own is reported, never written.

Nothing in this catalog changes another agent's `wiring.tsv` row. Flipping an
executor to `group/workhorse` is a separate edit an operator makes, and the
`enabled` flag gates only the supervisor side.

### Status and state

- `status` prints `supervision|<agent>|<executor>|<supervisor>|<mechanism>|<state>`
  where `state` is `on`, `gated`, `unimplemented`, or `drift (<what>)`.
  `unimplemented` and `drift` fail the status the way the advisor's drift does.
  No value from any client configuration is ever printed.
- The state records `supervision|<agent>|<mechanism>` for every row the apply
  planned, so a later run can tell "never applied" from "applied and gated".
- The apply summary prints one line per enabled pair, the way it prints the DSH
  compaction line.

### Documentation

- `AGENTS.md`: the Magpie invariant gains the supervision sentence: the catalog
  owns the pair, the adapters own the mechanism, and a disabled row writes
  nothing.
- `GLOSSARY.md`: define *executor route*, *supervisor route*, and *checkpoint
  supervision*.
- `docs/MAGPIE.md`: the catalog reference, the mechanism table, the status
  line, and the cost note that a proactive advisor and a checkpoint supervisor
  both spend the strong account.

## Testing Decisions

- The seam is the existing fake Magpie CLI plus a synthetic home, as the other
  Magpie tests use.
- Catalog tests assert the shipped rows and each validation refusal: an
  undeclared group, an unlisted agent, a duplicate agent, a `route-only` row
  naming a supervisor, and an enabled row whose mechanism has no adapter.
- Adapter tests assert the written bytes and the preserved ones: MiniMax Code's
  four scalars unchanged, OpenCode's agent record with `mode: "subagent"` and
  the supervisor model, a device agent of the same name preserved and reported,
  the executor's own model untouched, and rollback through the backup.
- Status tests assert each state string and the failure for `drift` and
  `unimplemented`.
- Every adapter test runs twice to prove idempotence, and a gated row writes
  nothing and keeps the file's modification time.

## Out of Scope

- Writing Codex's device-owned `config.toml`, or any profile the deployment
  cannot own.
- A child-agent surface for Pi, DSH, or DSH-TUI. Their rows stay `route-only`.
- Per-step review on clients without a native advisor.
- Native Windows, which does not wire a gateway.
- Measuring which executor flip pays for itself. The `enabled` flag is the
  switch; the measurement is the operator's call.

## Further Notes

- A supervisor that is consulted on every turn costs more than the single strong
  route it replaced, because the executor's tokens are added to the
  supervisor's. The saving depends on how rarely the supervisor is consulted,
  which is why the policy text names checkpoints rather than a cadence.
- OpenCode runs a subagent in the background and returns its reply to the
  parent, so a supervisor review arrives as a message rather than a blocking
  call. Claude Code's child agents behave the same way. A client whose child
  agent blocks the parent is still usable; it just spends the wall-clock time.
- The `advisor` group drains the same M4 and Kimi accounts `group/conductor`
  uses, so an enabled advisor and an enabled conductor supervisor compete for
  the same quota. The pair per agent is declared, not scheduled; nothing in
  this change decides which agent gets the account first.

---
status: accepted
---

# Supervise a cheap executor with a strong model

Every agent this deployment installs is wired to exactly one routing group, and
that group is the only model the agent's main loop ever uses. The catalog
already carries the two halves of a cheaper arrangement: `group/workhorse`
(DeepSeek V4.1 Flash, then MiniMax M3.1 Flash, then Zed Luna) and
`group/conductor` (Sol, MiniMax M4, K3.1 Pro). Nothing in the deployment
combines them, so an agent either runs expensive all the time or cheap all the
time. The one exception is MiniMax Code, whose own advisor is the second
mechanism the operator wants everywhere: a cheap main loop, and a strong model
that reviews its work.

Three shapes are available, and they are not interchangeable.

- **Native advisor.** MiniMax Code runs a second model on the live session
  itself (`advisor.enabled`, `advisor.mode: proactive`,
  `advisor.reviewEverySteps`). No workflow change, and review happens on every
  tenth step whether or not anyone asked. No other client has this.
- **Supervisor subagent.** Claude Code (`--agents`), OpenCode (an agent record
  with `mode: "subagent"` and its own `model`), Kimi Code (agent profiles on
  disk or `--agent-file`), and Qoder (`--agents`) can run a named child agent
  on a chosen model and return its answer to the parent. The executor chooses
  when to consult it, so review happens at checkpoints.
- **Profile pair.** Codex selects a `-p` profile, and the profile carries the
  model and reasoning effort. Supervision is a second pinned profile the
  executor launches, not a child of the current turn.

Pi and DSH hold one model per session; they have no child-agent surface this
deployment can write. For them the pair exists as two routes an operator
switches between, and calling that a supervisor would be a fiction.

The deployment therefore declares the pair once, per client, in a catalog, and
lets each adapter implement the mechanism that client really has. A row that
names a mechanism no adapter implements stays `enabled=no` and reports
`unimplemented`, so the catalog never claims a behaviour the device does not
have. MiniMax Code's advisor is the first adapter and keeps its current
behaviour; the target it uses moves from a constant to the catalog so the
advisor and the supervisor are the same decision.

Two consequences are deliberate. First, review costs the strong account: a
proactive advisor on a `drain` route spends the same MiniMax M4 and Kimi
accounts `group/conductor` falls back to, and a checkpoint supervisor spends
`group/conductor` directly. The pair is an efficiency claim only while the
strong model is consulted at checkpoints; per-step review on every agent would
be strictly more expensive than today's single-route setup. Second, flipping an
agent's main loop from `group/conductor` to `group/workhorse` changes the
quality of every ordinary turn, so that flip is an operator decision per agent
and starts `enabled=no` for the clients whose main loop currently runs strong.

The alternative — one launcher per role, or a bespoke script per agent — was
rejected because every one of them would restate the same pair and drift from
the group catalogs. Writing each client's whole agent configuration was
rejected for the reason ADR 0020 records: the deployment would become a second
writer of files the clients and the gateway also edit.

Three adapters exist today: MiniMax Code's four scalars and Claude Code's
`advisorModel`, both native advisors written only through the CLI that owns the
file, and OpenCode's `supervisor` subagent record, merged into its configuration
when the gateway migration runs. Kimi Code and Qoder still need a gateway
wiring row before a child agent could reach a route; Codex needs a second
profile; Pi and DSH have no surface this deployment can write. Their rows are
declared and disabled, so the catalog states the intent and the device states
the truth.

Rollback is a catalog edit: `enabled=no` stops the adapter from writing, the
`status` line reports the row as gated, and the previously written keys stay
until an operator removes them or restores the backup the adapter took.

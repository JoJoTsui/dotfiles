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

Amendment (2026-12-09): Codex gained a fourth adapter, and it is not the
profile pair. A synthetic run against Codex 0.175.0 in a fresh `CODEX_HOME`
showed that a custom agent definition (`~/.codex/agents/supervisor.toml`)
registers a `supervisor` role in the spawn surface with its model pinned,
that a spawned child really runs on that model under the parent session's
provider, and that a `model_provider` key in the definition is ignored. The
profile pair is still blocked by the credential-ownership finding in ticket
06 — a second `-p` profile would need a second copy of the gateway credential
Magpie owns — but the definition file needs no credential, so Codex's row is
now `subagent|yes` on its wiring executor, written by the payload copier's
agent-definition kind. The limits stand as recorded for every adapter: the
supervisor route resolves only where the parent's provider serves it, so the
pair is effective in `codex -p magpie` sessions, and making the executor
cheaper remains the separate wiring edit this decision already reserved.

Amendment (2026-12-09, executor flip): the operator goal then took that
reserved decision for the two clients whose main loops still ran strong.
Claude Code's tiers and Codex's magpie profile now run `group/workhorse` —
wiring rows, supervision executor columns, and Claude's tier templates moved
together, so every enabled pair is a cheap executor reviewed by its strong
route (`group/advisor` native for Claude Code and MiniMax Code, the
`group/conductor` spawn for Codex, the advisor subagent for OpenCode). The
cost is the one this decision already stated: ordinary turns are now bound
by the cheap model's quality everywhere, and the strong model is spent only
where the mechanism consults it. `group/conductor` and `group/openai-stack`
stay picked and visible as manual routes; neither is a default any more.

Amendment (2026-12-13, daily use). The [automatic groups](../MAGPIE.md#supervision-paired-strong-and-cheap-routes)
use both Flash subscriptions for execution, the advisor for routine
review and the conductor for difficult decisions. Removing Zed and direct
API fallback from these groups keeps automatic routing within the selected
provider set. Manual pickers stay available. A stale group can still serve
all its models, so status also checks order, effort and routing.

Amendment (2026-12-14, API Astra fallback). Conductor and advisor now place
OpenAI API GPT-6.3 Astra directly behind subscription Astra. The ChatGPT
weekly quota can be exhausted while API quota remains, so the strong routes
keep serving Astra without waiting for the subscription reset. This narrows
the 2026-12-13 rule above. The automatic groups still omit Zed and every
other direct API model, and a catalog test pins each openai member behind a
codex member. Drain does not return to an earlier member until the stay rule
allows it, so after a subscription reset the routes can keep spending API
credit until the gateway returns to the subscription member.

Amendment (2026-12-16, unified model settings). Both workhorse members now
pin `max` effort and a 1M context. Conductor and advisor pin both Astra
providers to `medium` at 272K, Sol to `medium`, and M4 and Kimi to `max`.
`group/openai-stack` gives its API Sol and Terra members the ChatGPT-equivalent
500K contexts and `medium`/`high` efforts. Managed groups advertise their
smallest effective member window. Explicit contexts let 1M entries use their
whole window instead of Codex's default 272K compaction cap. Agent defaults
are `max` where the client supports
an effort field. Direct Astra picks follow that agent default because Magpie
cannot set an arbitrary provider model's default effort; the managed Astra
groups guarantee `medium`. MiniMax Code exposes no effort field, so its
managed M4 routes pin `max` while direct picks retain the client default.
The [model policy](../MAGPIE.md#context-windows-and-thinking-effort) records
all values and the `optimization.tsv` backup records the previous contexts,
window policies and supported effort fields.

A [one-shot consultation](../MAGPIE.md#one-shot-consultation) lets Kimi,
Pi, DSH and other clients submit a bounded question without taking over the
session. It requires an explicit send and has no tools or automatic retry.
The executor keeps the context and verifies the result. A native verdict
on the same evidence covers that checkpoint.

Amendment (2026-12-18, cost/performance balance). The automatic strong routes
now drain the subscriptions before pay-as-you-go API fallback: `group/advisor`
is subscription Astra, MiniMax M4, then API Astra; `group/conductor` is
subscription Astra, Sol, MiniMax M4, then API Astra. MiniMax Code's native
advisor runs in `tool` mode so the executor consults it at the shared
checkpoints instead of paying for proactive reviews every ten steps and before
every final reply. All enabled supervisor rows now use `group/advisor` for
routine review, including Codex's spawned supervisor, while `group/conductor`
is reserved for planning and hard failures. Every Magpie-wired agent's
visibility and picked catalogs include `group/advisor`, so route-only clients
can also switch to the review tier deliberately or use one-shot consultation.
Kimi Code and Qoder remain gated because they are not wired to the gateway;
Pi and DSH have no supervisor mechanism this deployment can write.

Amendment (2026-12-18, orchestrator inversion). OpenCode and the Codex Magpie
profile reverse their pair's model selection, not the mechanism split: their
main session runs on `group/advisor` and delegates bounded work to a `workhorse`
child on `group/workhorse`. `supervision.tsv` records them with mechanism
`orchestrator`, executor `group/advisor` and second route `group/workhorse`,
and `wiring.tsv` follows the main route. OpenCode writes a `workhorse` subagent
record and retires the older managed `supervisor` record; Codex ships
`~/.codex/agents/workhorse.toml` and recovers the old managed `supervisor.toml`.
MiniMax Code and Claude Code keep their native advisor over the workhorse main
loop.

Rollback is a catalog edit: `enabled=no` stops the adapter from writing, the
`status` line reports the row as gated, and the previously written keys stay
until an operator removes them or restores the backup the adapter took.

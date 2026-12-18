---
status: accepted
---

# Put MiniMax Code on Magpie and turn its advisor on by default

MiniMax Code was installed by the deployment but not managed by the Magpie
gateway: it had no catalog row, so it kept the device's own model and could
not reach any provider Magpie serves, and its advisor was off by default with
no route. The operator wants it to accept every provider through Magpie, to
start on the cheap workhorse group, and to have the advisor on by default,
running proactively on MiniMax M4 first and Kimi K3.1 Pro second.

Magpie already owns a native MiniMax Code integration. `magpie minimax-code
magpie/<model>` writes `custom_provider.magpie` into the client's
`config.yaml` with every model the agent may see, keyed by the id's flat
spelling (`group/workhorse` becomes `group~workhorse`), and sets
`defaultModel`. The deployment therefore declares the agent in the catalogs
the way it declares Pi and DSH, and adds the one thing Magpie does not own:
the advisor keys. Writing the whole configuration by hand would have made the
deployment a second writer of a file the client and Magpie both edit; writing
only the advisor scalars keeps every other key device-owned.

The advisor needed a route that serves M4 before K3.1 Pro. `group/conductor`
already holds both, but it is Sol-first because Claude Code starts on it, so
reordering it would have changed another agent's main model. A dedicated
`advisor` group keeps Claude Code as it is and gives the advisor exactly the
two members the operator named, in that order.

The step writes four scalars and nothing else: `advisor.enabled`,
`advisor.mode`, `defaultAdvisor.enabled` and `defaultAdvisor.model`. It
runs after Magpie's wiring, verifies that the generated entry really lists the
advisor model, edits the file in place with the standard library so comments
and order survive, fails closed on any shape it cannot edit safely, and keeps
the pre-change bytes in the Magpie backup. Keys an operator may want to tune
stay theirs: `advisor.reviewEverySteps`, `defaultAdvisor.thinking.effort`
and `defaultAdvisor.contextWindow`.

Proactive review sends the session's context to the advisor every ten steps.
The advisor route drains the same M4 and Kimi accounts `group/conductor`
falls back to, so a busy advisor can spend the account Claude Code would use
next, and then stays on K3.1 Pro until the gateway's stay rule lets it return.
The client reads its configuration at start-up, so running sessions keep their
model and advisor; new sessions pick up the new default.

Amendment (2026-12-18): the deployment now sets `advisor.mode` to `tool`
rather than `proactive`. The operator wanted the strong model spent at the
shared review checkpoints instead of automatically every ten steps and before
every final reply; `reviewEverySteps` stays device-owned for a device that
chooses proactive mode explicitly. The advisor route itself is subscription
first, with MiniMax M4 before pay-as-you-go API Astra.

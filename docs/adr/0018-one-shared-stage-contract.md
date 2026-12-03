---
status: accepted
---

# Resolve the deployment stages from one shared contract

The two public adapters each carried their own ordered list of deployment
stages. The Bash adapter wrote them as a sequence of `run_step` calls in
`bootstrap.sh`, and the native PowerShell adapter built an ordered table of
its own phases. A second table, `deployment/proxy-policy.tsv`, said which
stages reach the internet through the deployment proxy. The stage names, the
order, and the network decision therefore lived in three places, and a change
to one of them did not have to reach the others.

`deployment/stages.tsv` is now the stage contract. Each record names a stage,
its common order, the platform that owns it, the run facts it requires, and
its network class. Both public adapters resolve their ordered stages from that
table, so the plan and the dispatch consume the same resolved sequence, and
the two adapters cannot drift apart on the identifier or the order of a stage.

The required facts are a finite vocabulary: `source`, `agents`, `full`,
`update`, `gateway`, `proxy`, `system`, and `login`. Each adapter maps its own
mode onto those names, so a stage declares when it runs instead of each
adapter re-encoding the mode rules. The network class replaces the separate
proxy policy file: `proxy` routes a stage through the deployment proxy,
`direct` sends its traffic out without one, and `local` marks a stage with no
network. The contract reader replaces the proxy policy reader in
`deployment/proxy.sh`, so the deployment proxy keeps its own machinery and
loses its own copy of the routing decision.

Each adapter keeps the handler of the stages it runs. The Bash adapter maps a
stage to its shell function in `deployment/stages.sh`; the native adapter maps
a stage to its PowerShell function in `bootstrap.ps1`. The native phases stay
the native ones: it applies the source in a single stage where the Unix
adapter separates the skill, payload, settings, and discovery stages. A stage
without a handler in the adapter that owns it stops the deployment before
anything is written, so the contract cannot name work that no adapter can
perform.

Both adapters validate the contract before the plan is printed and before the
first write. A record with an unknown platform, fact, or network class, a
duplicate stage, an order that does not increase, or a stage without a
handler is rejected as malformed data. The records are read as data: no
adapter evaluates a record as shell or PowerShell, and the cold-start
prerequisites stay unchanged, because the contract reader is plain Bash 3.2
and plain Windows PowerShell 5.1.

The legacy `actions` summary of both adapters stays as it was. It is a
compatibility summary that never matched the dispatch order, and the plan
continues to report `steps` for the ordered dispatch. The stage identifiers,
the order, and the trace lines are unchanged, so a plan and its trace still
compare exactly.

Consequences: adding a stage is one contract record plus the handler in the
adapter that runs it, and the deployment proxy routing for that stage comes
from the same record. The stage set becomes reviewed data, so removing a
record changes what a deployment does and is visible in the plan.

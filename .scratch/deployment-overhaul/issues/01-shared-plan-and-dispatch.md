# 01. Drive public plan and dispatch from one stage contract

**Status:** done

**Blocked by:** None.

## What to build

Both public adapters resolve their ordered stages from the same validated data. Plans remain offline and each adapter runs the stages it listed.

- [x] Move stage selection by mode and platform into one compact contract. Share stage identifiers, common order, and network policy facts. Keep each handler with its adapter. Validate finite keys before mutation and avoid evaluating catalog data as shell or PowerShell.
- [x] Preserve legacy actions, step names, Unix temporary proxy routing, Windows phase distinctions, failure and cleanup behavior, and trace parity.
- [x] Exercise both public plan paths and isolated apply/trace tests. Add a regression showing the contract reaches both adapters and malformed data fails before writes. Keep the plan usable on the cold-start prerequisites and record unavailable checks.

## Comments

`deployment/stages.tsv` is the stage contract. Each record names a stage, its
common order, the platform that owns it, the run facts it requires, and its
network class (`proxy`, `direct`, or `local`). The Bash adapter reads it in
`deployment/stages.sh`, the native adapter in `bootstrap.ps1`, and both
resolve the same ordered stages from it, so the plan and the dispatch consume
the same sequence. The required facts are a finite vocabulary: `source`,
`agents`, `full`, `update`, `gateway`, `proxy`, `system`, `login`. Each
adapter keeps its own handler for the stages it runs, and the native phases
stay native: the native adapter applies the source in one stage where the
Unix adapter separates the skill, payload, settings, and discovery stages.

The separate `deployment/proxy-policy.tsv` is retired. Its routing decision
is the contract's network column, and `deployment/proxy.sh` keeps only the
proxy machinery. The legacy `actions` summary, the step names, the trace
lines, and the Unix temporary proxy routing are unchanged: the plans of both
adapters are byte-identical to the pre-contract plans for every mode, and the
Unix dispatch still releases the staged skill library right after the prune.

Both adapters validate the contract before the plan is printed and before the
first write. An unknown platform, fact, or network class, a duplicate stage,
an order that does not increase, or a stage without a handler in the adapter
that owns it stops the deployment. The records are read as data; no record is
evaluated as shell or PowerShell, and the cold-start prerequisites are
unchanged (plain Bash 3.2 and plain Windows PowerShell 5.1).

New regression: `tests/test_stage_contract.py` reads both public plan paths,
an isolated Unix dispatch, and an isolated native apply/trace, and shows that
a contract change reaches both adapters and that malformed data fails before
anything is written. Against the pre-contract checkout 16 of its 20 checks
fail; the four that pass are the ones that assert the preserved behavior.

Records the accepted limitation: no native Windows host and no Bash 3.2
runtime exist on this host, so the native install gate and the macOS
cold-start gate remain unrun here. The native adapter was exercised with a
local portable PowerShell 7.5.13 for the plan, the apply-only dispatch, the
trace, and the malformed-contract cases.

The review fixes are integrated at `49749c4`, with production changes through
`ee05f30`. Final checks passed 26 stage regressions and 112 portable plans
across 14 cells, including 70 bundle outcomes and zero matrix skips. Both
simulated Linux profiles applied and started their generated Nushell configs.
See [the review and evidence](../review-01.md) for the findings and remedies.

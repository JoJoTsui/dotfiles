# 01. Drive public plan and dispatch from one stage contract

**Status:** done

**Blocked by:** None.

## What to build

Both public adapters resolve their ordered stages from the same validated data. Plans remain offline and each adapter runs the stages it listed.

- [x] Move stage selection by mode and platform into one compact contract. Share stage identifiers, common order, and network policy facts. Keep each handler with its adapter. Validate finite keys before mutation and avoid evaluating catalog data as shell or PowerShell.
- [x] Preserve legacy actions, step names, Unix temporary proxy routing, Windows phase distinctions, failure and cleanup behavior, and trace parity.
- [x] Exercise both public plan paths and isolated apply/trace tests. Add a regression showing the contract reaches both adapters and malformed data fails before writes. Keep the plan usable on the cold-start prerequisites and record unavailable checks.

## Comments

The [stage catalog](../../../deployment/stages.tsv) replaced the separate
proxy policy. The [Bash adapter](../../../deployment/stages.sh) and the
[PowerShell adapter](../../../bootstrap.ps1) validate and consume the same
contract. The native adapter keeps a single source-application phase where the
Unix adapter separates skill, payload, settings, and discovery stages.

The [contract regressions](../../../tests/test_stage_contract.py) exercised
both plans and isolated dispatch. At migration, the public plans matched
their pre-contract counterparts. Sixteen of the first 20 checks failed
against the pre-contract checkout. The four checks for preserved behavior
passed.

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

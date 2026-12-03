# 01. Drive public plan and dispatch from one stage contract

**Status:** ready-for-agent

**Blocked by:** None.

## What to build

Both public adapters resolve their ordered stages from the same validated data. Plans remain offline and each adapter runs the stages it listed.

- [ ] Move stage selection by mode and platform into one compact contract. Share stage identifiers, common order, and network policy facts. Keep each handler with its adapter. Validate finite keys before mutation and avoid evaluating catalog data as shell or PowerShell.
- [ ] Preserve legacy actions, step names, Unix temporary proxy routing, Windows phase distinctions, failure and cleanup behavior, and trace parity.
- [ ] Exercise both public plan paths and isolated apply/trace tests. Add a regression showing the contract reaches both adapters and malformed data fails before writes. Keep the plan usable on the cold-start prerequisites and record unavailable checks.

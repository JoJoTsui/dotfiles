# 02: Route MiniMax Code's advisor through the catalog

**What to build:** The advisor target the deployment already writes becomes the catalog's supervisor route for `minimax`, so the advisor and every later supervisor are one decision. Behaviour does not change.

**Blocked by:** 01: Declare the supervision catalog.

**Status:** ready-for-agent

- [ ] `MAGPIE_MINIMAX_ADVISOR_TARGET` is resolved from the `minimax` row's `supervisor` value instead of a constant; the four scalars, the editor, the fail-closed rules, the backup, the forced rewire, the selection gate, and the apply summary are byte-identical in behaviour.
- [ ] A `minimax` row whose mechanism is not `native-advisor`, or whose `enabled` is `no`, leaves the advisor step out and prints no advisor line.
- [ ] A `minimax` row whose `supervisor` is not the declared advisor route fails catalog validation, the way an undeclared group does today.
- [ ] The existing `tests/test_magpie.py` advisor tests pass unchanged except where they assert the constant.


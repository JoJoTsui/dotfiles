# 05: Detect and reconcile Magpie wiring drift

**What to build:** Gateway status reflects actual managed client wiring, and reapply repairs missing or drifted managed wiring without overwriting unrelated device state.

**Blocked by:** 04: Gate and back up Magpie client migration.

**Status:** done

- [x] Missing or incorrect required wiring is reported and produces the documented status result.
- [x] Reapply repairs managed wiring even when recorded desired state is unchanged.
- [x] Tests exercise drift and preservation using disposable client state.

## Comments

The first uncommitted implementation falsely reported healthy wiring because the Python heredoc consumed the expected keys, and it used the wrong Pi thinking-level key. A later synthetic probe confirms both cases now report drift. The updated Magpie suite passed all 118 tests, including drift reporting and regeneration of Pi's missing model file. This ticket remains blocked by ticket 04 and final integration review.

## Verification (2026-12-07)

`status` now reads live wiring for Codex (profile), Claude and Pi (their settings files), OpenCode, DSH, and MiniMax Code, and reports `drift (...)` or `unreadable` as a failing finding. The reapply plan forces a rewire when the live getter disagrees with the catalog even when `state.tsv` still names the group; `test_the_reapply_repairs_opencode_wiring_drift` proves it and keeps the recorded state unchanged. Existing Codex-profile and missing-Pi-model repair tests still pass.

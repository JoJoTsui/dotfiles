# 03: Gate, heal, back up, record and report the advisor

**What to build:** The advisor step honours the bootstrap agent selection and the wiring row, heals a missing advisor route by rewiring, keeps the pre-change configuration in the Magpie backup, records its state, and reports itself in `status` and the apply summary.

**Blocked by:** 02: Write the advisor keys after Magpie wires the agent.

**Status:** done

- [x] The advisor route is the fixed target `group/advisor`; catalog validation fails when the target is not a declared group.
- [x] A bootstrap selection that is set and does not contain `minimax` leaves the agent's visibility, picked list, wiring and advisor alone, records `selection|minimax-code|excluded`, and retains the last recorded wiring.
- [x] A parked row (`enabled=no`) or a row that is not Magpie-owned leaves the advisor alone and prints no advisor status line.
- [x] The wiring loop forces a rewire of `minimax-code` when the generated entry does not list `group~advisor`, the way a missing Pi model file forces Pi's.
- [x] `magpie_snapshot_clients` and `magpie_backup_create` keep the pre-change configuration as `minimax/config.yaml` at 0600 whenever the step is planned to change the file.
- [x] The state records `minimax-advisor|group/advisor` when the step is not gated.
- [x] `status` prints `advisor|minimax-code|on|custom_provider:magpie/group~advisor` when the live file matches, `drift (<key paths>)` or `unreadable` otherwise and fails for both, and no line when gated; it never prints a value from the configuration.
- [x] The apply summary prints the advisor line the way it prints the DSH compaction line.
- [x] Tests cover the gate, the forced rewire, the backup, the state, and each status line.

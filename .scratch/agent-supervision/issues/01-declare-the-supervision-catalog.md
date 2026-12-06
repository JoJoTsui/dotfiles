# 01: Declare the supervision catalog

**What to build:** One catalog says, per client, which route does the work, which route supervises it, and how the client connects the two. Catalog validation rejects every row the deployment could not honour, and `status` reports every pair with its state.

**Blocked by:** none.

**Status:** ready-for-agent

- [ ] `deployment/magpie/supervision.tsv` declares `agent|executor|supervisor|mechanism|enabled` with the header comments the other catalogs carry, and one row per client: `minimax|group/workhorse|group/advisor|native-advisor|yes`, `opencode|group/workhorse|group/conductor|subagent|no`, `claude|group/workhorse|group/conductor|subagent|no`, `kimi|group/workhorse|group/conductor|subagent|no`, `qoder|group/workhorse|group/conductor|subagent|no`, `codex|group/workhorse|group/conductor|profile|no`, `pi|group/workhorse|-|route-only|no`, `dsh|group/workhorse|-|route-only|no`.
- [ ] Validation runs with the other catalogs, before the backup, and refuses: an exact-column violation, an empty field, a duplicate agent, an agent the provider catalog does not declare, a route that is not a declared group, `enabled=yes` without a `yes` wiring row for that client, `route-only` or `none` with a supervisor route, `route-only` or `none` with `enabled=yes`, and an unknown mechanism.
- [ ] The catalog reaches the managed home with the other Magpie catalogs, and the shipped-catalog test asserts it.
- [ ] `status` prints `supervision|<agent>|<executor>|<supervisor>|<mechanism>|<state>` for every row, with `state` in `on`, `gated`, `unimplemented`, `drift (<what>)`; `drift` and `unimplemented` fail the status; a gated row prints nothing else and never a value from a client configuration.
- [ ] An `enabled=yes` row whose mechanism has no adapter in the running adapter fails the apply by name, and the failure names the agent and the mechanism.
- [ ] The state records `supervision|<agent>|<mechanism>` for each planned row.
- [ ] Tests cover the shipped rows, every refusal, each status state, and the unimplemented failure.


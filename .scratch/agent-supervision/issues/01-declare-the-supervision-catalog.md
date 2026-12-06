# 01: Declare the supervision catalog

**What to build:** One catalog says, per client, which route does the work, which route supervises it, and how the client connects the two. Catalog validation rejects every row the deployment could not honour, and `status` reports every pair with its state.

**Blocked by:** none.

**Status:** done

- [x] `deployment/magpie/supervision.tsv` declares `agent|executor|supervisor|mechanism|enabled` with the header comments the other catalogs carry, and one row per client: `minimax|group/workhorse|group/advisor|native-advisor|yes`, `claude|group/conductor|group/advisor|native-advisor|yes`, `opencode|group/workhorse|group/advisor|subagent|no`, `codex|group/openai-stack|group/conductor|profile|no`, `kimi|group/workhorse|group/conductor|subagent|no`, `qoder|group/workhorse|group/conductor|subagent|no`, `pi|group/workhorse|-|route-only|no`, `dsh|group/workhorse|-|route-only|no`.
- [x] Validation runs with the other catalogs, before the backup, and refuses: an exact-column violation, an empty field, a duplicate agent, an agent the provider catalog does not declare, a route that is not a declared group, `enabled=yes` without a wiring row for that client (a parked row gates the pair instead of failing the catalog), an `enabled=yes` row whose executor is not the group its wiring row names, `route-only` or `none` with a supervisor route, `route-only` or `none` with `enabled=yes`, and an unknown mechanism.
- [x] The catalog reaches the managed home with the other Magpie catalogs, and the shipped-catalog test asserts it.
- [x] `status` prints `supervision|<agent>|<executor>|<supervisor>|<mechanism>|<state>` for every row, with `state` in `on`, `gated`, `unimplemented`, `drift (<what>)`; `drift` and `unimplemented` fail the status; a gated row prints nothing else and never a value from a client configuration.
- [x] An `enabled=yes` row whose mechanism has no adapter in the running adapter fails the apply by name, and the failure names the agent and the mechanism.
- [x] The state records `supervision|<agent>|<mechanism>` for each planned row.
- [x] Tests cover the shipped rows, every refusal, each status state, and the unimplemented failure.


## Comments

The plan named `claude` as a `subagent` client on `group/workhorse` and
`opencode` as the first `subagent` adapter. Two pieces of evidence changed
that while the catalog was being built:

- `magpie claude advisor` is a real field on the installed CLI (`magpie claude
  --help` lists `advisor`), so Claude Code has the same native mechanism as
  MiniMax Code. Its row is therefore `native-advisor` and its executor is the
  `group/conductor` its wiring row already names, so enabling the pair changes
  no main model.
- OpenCode is not wired to the gateway (`magpie agents` reports its model as
  `—`), so a supervisor there would point at a route its sessions cannot reach.
  Its row stays disabled until a wiring row exists.

The executor column also became a constraint rather than intent: an enabled row
must name the wiring group, so the pair cannot drift from what the client
actually runs on. `opencode` and `codex` therefore carry the groups their rows
would use once they are wired, which is why `codex` shows
`group/openai-stack`.

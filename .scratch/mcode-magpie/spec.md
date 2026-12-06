# MiniMax Code on Magpie, with the advisor on by default

**Status:** ready-for-agent

## Problem Statement

MiniMax Code is installed by the deployment as the agent `minimax`, but it is
not managed by the Magpie gateway. It has no row in `wiring.tsv`,
`visible.tsv` or `picked.tsv`, so it keeps the device's own model
(`minimax/MiniMax-M4` on the M Plan) and cannot reach any provider Magpie
serves. Its advisor, the second model that reviews a session, is off by
default and has no route. The operator wants MiniMax Code to accept every
provider through Magpie, to start on the cheap workhorse group, and to have
the advisor on by default, running proactively on a strong route: MiniMax M4
first, then Kimi K3.1 Pro.

## Solution

Magpie already owns a native MiniMax Code integration: `magpie minimax-code
<model>` writes `custom_provider.magpie` into the client's `config.yaml`
with every model the agent may see and sets `defaultModel`. The deployment
adds the three catalog rows that put MiniMax Code under Magpie, a new
`advisor` routing group, and one apply step that writes the advisor keys the
client reads. Magpie's entry stays Magpie-owned, the rest of the file stays
device-owned, and the deployment owns exactly four scalars.

## User Stories

1. As the device owner, I want new MiniMax Code sessions to start on Magpie's `group/workhorse` (DeepSeek V4.1 Flash, then MiniMax M3.1 Flash), so that the cheap route is the default.
2. As the device owner, I want MiniMax Code to see every group, provider and gateway route Magpie offers, so that I can switch models inside a session.
3. As the device owner, I want the advisor enabled by default in proactive mode, so that every session is reviewed without my turning it on.
4. As the device owner, I want the advisor to run on MiniMax M4 first and Kimi K3.1 Pro second, so that a strong model reviews and a spent account falls back.
5. As the device owner, I want Claude Code's `group/conductor` untouched, so that wiring MiniMax Code does not change another agent's main model.
6. As the device owner, I want the advisor keys written only when Magpie's entry really lists the advisor route, so that a session never points at a model the client cannot resolve.
7. As the device owner, I want every other key, comment and order of `config.yaml` preserved, so that the deployment never rewrites a device-owned file.
8. As the device owner, I want the pre-change `config.yaml` in the Magpie backup, so that I can roll the advisor back.
9. As the device owner, I want an apply that changes nothing to write nothing, so that a current device keeps its modification times.
10. As the device owner, I want an explicit agent selection that leaves MiniMax Code out to leave its visibility, picked models, wiring and advisor alone, so that a narrowed run does not touch it.
11. As the device owner, I want `dotfiles-magpie status` to report the advisor state, so that drift is visible and fails the status.
12. As the device owner, I want a missing advisor route to rewire the agent on the next apply, so that the entry heals itself.
13. As the device owner, I want the deployment to refuse an aliased or oddly shaped configuration instead of guessing, so that it never writes through a link or drops a device key.

## Implementation Decisions

### Catalogs

- `groups.tsv` gains `advisor|conductor.minimax,conductor.kimi:max|drain|auto|yes|MiniMax Code advisor: MiniMax M4, then K3.1 Pro`. `conductor.minimax` stays optional, so a gateway that does not serve M4 writes the group with K3.1 Pro alone.
- `wiring.tsv` gains `minimax-code|group/workhorse|magpie|yes`. The agent name is Magpie's own id for the agent, which is what `magpie visible`, `magpie minimax-code` and Magpie's `pickedModels` key use. The agent provider catalog's name for the same agent is `minimax`; it is the name a bootstrap selection carries.
- `visible.tsv` gains a `minimax-code` row holding the other agents' thirteen names plus `advisor`.
- `picked.tsv` gains a `minimax-code` row holding the other agents' twenty-three entries plus `group/advisor`.
- No other catalog row changes. `group/conductor` and `group/workhorse` are untouched.

### Wiring command

- The wiring command for this agent is `magpie minimax-code magpie/<group>`. Magpie's field value for MiniMax Code carries the `magpie/` prefix; a bare group id is read as a model that is not Magpie's, and Magpie then deletes its entry and writes that bare id as `defaultModel`. The engine never passes a bare id.
- After the command the engine verifies the result: the getter `magpie minimax-code` must answer `magpie/<group>`, and the file's `defaultModel` must start with `custom_provider:magpie/`. Either failure fails the apply with the backup kept.

### Advisor step

- The advisor route is the fixed target `group/advisor`, like `MAGPIE_DSH_COMPACT_TARGET`. Catalog validation fails when the target is not a declared group.
- The step is gated by the enabled, Magpie-owned `minimax-code` wiring row and by the bootstrap selection. A selection that is set and does not contain `minimax` leaves the agent's visibility, picked list, wiring and advisor alone, and the state records `selection|minimax-code|excluded` while retaining the last recorded wiring.
- The step is planned before the backup and executed right after the wiring loop. It reads `<data dir>/config.yaml`, where the data dir is `MINIMAX_DATA_DIR` when set and otherwise the account home's `.minimax`.
- It requires a regular file. A symlinked or non-regular `config.yaml` is refused. The data directory itself may be a symlink, because the client and Magpie resolve the same directory.
- It verifies that `custom_provider.magpie.models` holds the advisor model's key: `group/advisor` with every slash replaced by `~`, which is `group~advisor`, as a mapping whose `enabled` is not `false`. The key must be exactly that spelling.
- It then sets four scalars:
  - `advisor.enabled: true`
  - `advisor.mode: proactive`
  - `defaultAdvisor.enabled: true`
  - `defaultAdvisor.model: custom_provider:magpie/group~advisor`
- The write is a standard-library-only, line-based, in-place edit. It replaces or inserts only those scalars inside their top-level blocks, keeps every other key, comment, blank line and order, appends a missing block at the end, and writes nothing when the result equals the current bytes. It writes through a temporary file in the same directory, keeps the file's mode, and renames atomically.
- The editor fails closed and leaves the file untouched when: the file is missing, not a regular file, or not UTF-8; a managed top-level key appears more than once; a managed block carries an inline value such as `advisor: {}` or `advisor: null`, or a block scalar; the advisor model key is absent or disabled.
- Keys the deployment does not own stay untouched: `advisor.reviewEverySteps` (the client's default of ten applies), `defaultAdvisor.thinking.effort`, `defaultAdvisor.contextWindow`, `defaultModelContextWindow`, `defaultModelThinking`, `beta.*`, the official `provider.minimax`, and everything Magpie writes.
- The wiring loop forces a rewire of `minimax-code` when the generated entry does not list the advisor model key, the way a missing Pi model file forces Pi's.

### Backup, state and status

- `magpie_snapshot_clients` and `magpie_backup_create` include the MiniMax Code configuration as `minimax/config.yaml` at 0600, so the pre-change bytes are kept whenever the step is planned to change the file.
- The state records `minimax-advisor|group/advisor` when the step is not gated.
- `status` prints `advisor|minimax-code|on|custom_provider:magpie/group~advisor` when the live file matches, `advisor|minimax-code|drift (<key paths>)` or `advisor|minimax-code|unreadable` otherwise, and no line at all when the row is gated. Drift and unreadable fail the status. It prints key paths only, never a value from the configuration, which holds the official provider's key.
- `magpie_apply_summary` prints the advisor line the way it prints the DSH compaction line.

### Documentation

- `docs/MAGPIE.md`: the ownership table, a MiniMax Code section (the generated entry, the flat model keys, the advisor keys, the selection gate, rollback), the apply order, the status line, and the group semantics.
- `AGENTS.md`: the Magpie invariant gains the MiniMax Code ownership sentence.
- `docs/adr/0020-minimax-code-on-magpie.md`: the decision record.
- `GLOSSARY.md`: the terms MiniMax Code advisor and flat model key.

## Testing Decisions

- The seam is the existing fake Magpie CLI and synthetic home in `tests/test_magpie.py`.
- The fake gains a `minimax-code` branch:
  - `magpie minimax-code magpie/<id>` writes a Magpie-shaped entry into the synthetic home's `.minimax/config.yaml`: provider `magpie` with `api: anthropic-messages`, `options.baseURL`, `options.apiKey: magpie`, and a `models` mapping keyed by the flat spellings of the groups the fake holds, and sets `defaultModel: custom_provider:magpie/<flat key>`. Other content of the file is preserved.
  - `magpie minimax-code magpie/<id>` without the `magpie/` prefix exits 2 and removes the entry, mirroring the real CLI, so a test proves the engine never takes that path.
  - `magpie minimax-code` (the getter) answers `magpie/<id>` after a wiring, and the device's own model otherwise.
- Tests assert external behaviour: the catalog rows and their validation; the commands the fake records and the `pickedModels["minimax-code"]` list; the four advisor keys in the rendered file; preservation of unrelated keys, comments and order; idempotence, with a second apply writing nothing and keeping the modification time; the backup holding `minimax/config.yaml`; every fail-closed case; the selection gate; the forced rewire; and the status lines.
- Prior art: the DSH compaction tests for a gated fixed target, the Codex profile tests for a refused alias, and the Pi model-file test for a forced rewire.

## Out of Scope

- Reordering or otherwise changing `group/conductor`, `group/workhorse`, or any other agent's rows.
- Owning `defaultModelContextWindow`, `defaultModelThinking`, `defaultModelVariant`, `advisor.reviewEverySteps`, `defaultAdvisor.thinking.effort`, `defaultAdvisor.contextWindow`, `beta.*`, or the official `provider.minimax` block.
- Native Windows, which does not wire a gateway.
- The permission-history aggregator and rule writer.

## Further Notes

- Proactive review sends the session's context to the advisor every ten steps. On a `drain` route that spends the same MiniMax M4 and Kimi accounts `group/conductor` falls back to, so a busy advisor can exhaust the account Claude Code would use next; the route then keeps the advisor on K3.1 Pro until the gateway's stay rule lets it return.
- The client reads `config.yaml` at start-up and does not watch it, so running sessions keep their model and advisor and new sessions pick up the new default. The desktop app keeps the model last picked in its window.
- Magpie's writer and this step both edit the file in place. The step runs after Magpie's wiring in the same apply and writes atomically, so a reader sees either the old or the new file.
- The gateway key Magpie writes is the fixed loopback token, not a device secret. The status still prints no value from the configuration.

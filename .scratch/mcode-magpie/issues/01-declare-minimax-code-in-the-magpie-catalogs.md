# 01: Declare MiniMax Code in the Magpie catalogs

**What to build:** The Magpie catalogs declare MiniMax Code as a Magpie-wired agent: a new `advisor` routing group, a wiring row that starts it on `group/workhorse`, a visibility row naming every group, provider and route plus the advisor group, and a picked row with the other agents' entries plus `group/advisor`. The shipped catalogs validate, and the engine wires the agent with Magpie's own command form.

**Blocked by:** none.

**Status:** ready-for-agent

- [ ] `groups.tsv` declares `advisor` with members `conductor.minimax,conductor.kimi:max`, routing `drain`, stays `auto`, listed `yes`, and a purpose sentence.
- [ ] `wiring.tsv` declares `minimax-code|group/workhorse|magpie|yes`; `visible.tsv` and `picked.tsv` declare `minimax-code` rows with the other agents' names and entries plus `advisor` and `group/advisor`.
- [ ] No other catalog row changes; `group/conductor` and `group/workhorse` are byte-identical.
- [ ] Catalog validation rejects a wiring row for `minimax-code` whose group is undeclared, and a picked `group/advisor` that is not visible to the agent.
- [ ] The apply records `minimax-code magpie/group/workhorse` in the fake CLI's log and `visible minimax-code <names>`, and writes `pickedModels["minimax-code"]` with the catalog's entries while preserving other agents' picks.
- [ ] A test proves the engine never passes a bare group id to `magpie minimax-code`: the fake exits 2 and removes its entry for a bare id, and the apply still succeeds with the prefixed form.
- [ ] After wiring, the engine verifies the getter answers `magpie/group/workhorse` and `defaultModel` starts with `custom_provider:magpie/`; a getter that answers anything else fails the apply.
- [ ] The existing catalog and apply tests still pass.

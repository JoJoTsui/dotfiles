# 04: Document the ownership and the decision

**What to build:** The documentation states who owns what in MiniMax Code's configuration, how the advisor is wired and rolled back, and the decision record for putting the agent on Magpie.

**Blocked by:** 03: Gate, heal, back up, record and report the advisor.

**Status:** ready-for-agent

- [ ] `docs/MAGPIE.md` updates the ownership table and adds a MiniMax Code section: the generated `custom_provider.magpie` entry, the flat model keys, the four advisor keys the deployment owns, the selection gate, the forced rewire, rollback through the backup or `magpie minimax-code default`, and the status line.
- [ ] `docs/MAGPIE.md` updates the apply order and the group semantics for the `advisor` group, including the shared accounts with `group/conductor`.
- [ ] `AGENTS.md` extends the Magpie invariant with the MiniMax Code ownership sentence.
- [ ] `GLOSSARY.md` defines MiniMax Code advisor and flat model key.
- [ ] `docs/adr/0020-minimax-code-on-magpie.md` records the decision, the alternatives, and the consequences.
- [ ] The existing documentation tests still pass.

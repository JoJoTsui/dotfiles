---
status: accepted
---

# Trigger Herdr integrations instead of owning their files

Herdr recognizes a coding agent and resumes its session through a per-agent
integration: a hook, plugin, or extension that Herdr writes into the client's
config directory. The integration schema changes with Herdr releases, and
`herdr integration status` reports the installed revision. The device already
shows the drift this causes: five managed agents were current, `qodercli` was
never installed, and four unrelated agents were outdated.

The deployment now runs `herdr integration install <kind>` for the selected
managed agents and verifies the result with `herdr integration status`. It never
writes the integration bytes itself, and it never repairs an agent the selection
does not own. Herdr owns its integration content; the repository owns the
trigger, the ordering, and the check. This is the same ownership split already
used for Worktrunk plugins.

The step runs during a full bootstrap and during `--agents-only` /
`dotfiles-agents install|update`, because both already install clients. It does
not run in `--apply-only`, which promises a pure file-and-merge step with no
agent or tool execution. When `herdr` is absent, the step succeeds with nothing
to do; when `herdr integration status` reports the selected agent as outdated,
the step reinstalls it.

Ordering matters because Herdr writes into files the deployment also merges:
Codex `hooks.json` and `config.toml`, Claude and Qoder `settings.json`, and Kimi
`config.toml`. Run the final merge after Herdr to preserve its entries. Herdr
can mark Codex current before its managed resume hook is registered. Reconcile
the hook in that integration's step so a later failure preserves it and a retry
can repair it. The [deployment tests](../../tests/test_herdr_integrations.py)
exercise both failures through the public installer.

Registration owns one complete invocation of this home's resume script.
Preserve neighboring device and Herdr commands and their metadata. Place the
managed command last so its resume arguments win. Shell quoting determines
which script an invocation reaches. The
[command ownership tests](../../tests/test_herdr_codex_restore.py) cover absolute
paths, shell expansion, wrappers, and literal spellings.

MiniMax Code has no Herdr kind and stays a pane command. `dotfiles-agents
status` reports each selected agent's Herdr state
(`current`/`outdated`/`missing`/`unsupported`), and `dotfiles-agent-health
--clients` reports the same drift informationally. Integration drift affects
restore and resume, not launch, so it does not gate startup.

Consequence: installation now depends on the Herdr binary when it is present.
The deployment cannot repair integrations on a host without Herdr, and a future
Herdr schema change is repaired by reapplying rather than by editing repo files.

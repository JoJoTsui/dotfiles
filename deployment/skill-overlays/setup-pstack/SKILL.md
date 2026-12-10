---
name: setup-pstack
description: "Report the model routes pstack roles use on this deployment. Executor roles run on the session route and review roles on the client's supervisor or advisor, all through the Magpie gateway. Use for /setup-pstack or pstack model questions."
disable-model-invocation: true
---

# pstack models on this deployment

pstack's upstream setup writes `~/.cursor/rules/pstack-models.mdc`, or
`~/.claude/rules/pstack-models.md` in Claude Code, with Cursor model slugs.
This deployment serves no Cursor slug and owns the role mapping in the Magpie
catalogs, so this skill reports the mapping and never writes a model rule.

## Report

Run `dotfiles-magpie status` and read the line that starts `supervision|`.
Its shape is `supervision|<agent>|<executor>|<supervisor>|<mechanism>|<state>`.
Then report:

- Executor roles (feature, refactoring, bug-fix, perf-issue, hillclimb,
  judgment and prose, swarm workers) run on `<executor>`.
- Review, judge, and verification roles use the client's supervisor mechanism
  on `<supervisor>`: the native advisor on Claude Code and MiniMax Code, the
  `supervisor` subagent on OpenCode, or the `supervisor` agent on Codex.
- Kimi Code, Qoder, Pi, and DSH have no enabled supervisor row; their review
  roles run on the parent model.
- Reasoning effort is the member suffix in `deployment/magpie/groups.tsv`,
  such as `conductor.kimi:max`, not a pstack budget label.

If the command is unavailable, or the row's state is not `on`, say the roles
follow the pstack section of the shared instructions and make no change.

## Do not write

- No `~/.cursor/rules/pstack-models.mdc` and no
  `~/.claude/rules/pstack-models.md`.
- No model slug in any client configuration, and no subagent `model` outside
  the client's own routes.
- To change the mapping, edit `deployment/magpie/supervision.tsv`,
  `wiring.tsv`, or `groups.tsv` and re-apply; the deployment owns those files.

## Offer proof (optional)

If the project has no scripted way to drive the app, offer once to generate a
project verification skill with `/create-verification-skill`. If it has no
formal verification skill and the code has a property worth proving, offer
`/create-formal-verification-skill`. On no, move on without pushing.

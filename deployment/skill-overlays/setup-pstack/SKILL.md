---
name: setup-pstack
description: "Report the configured pstack model routes. Use for /setup-pstack or pstack model questions."
disable-model-invocation: true
---

# pstack models on this deployment

Use `dotfiles-magpie routes <client>` for declared routes and
`dotfiles-magpie status` for live wiring. Check that the `supervision|`
row reports `on`. In Codex, the session provider must also serve the
second route (for example, `codex -p magpie`). Use the parent model when
the route is unavailable or unverified.

Use the workhorse for execution and a verified reviewer for substantive
checkpoints. In an advisor-main client, delegate bounded work to the
workhorse child. Reuse an advisor verdict on the same evidence. A gated
row has no automatic reviewer. For a separate, authorized consultation see
`~/.agents/COLLABORATION.md`. Preview with `dotfiles-magpie ask plan`.
Do not send a prompt as part of this setup check.

This skill never writes a model rule. No `~/.cursor/rules/pstack-models.mdc`,
`~/.claude/rules/pstack-models.md`, or client configuration edits.

---
name: setup-pstack
description: "Report the configured pstack model routes. Use for /setup-pstack or pstack model questions."
disable-model-invocation: true
---

# pstack models on this deployment

Use `dotfiles-magpie routes <client>` for declared routes and
`dotfiles-magpie status` for live wiring. Check that the `supervision|`
row reports `on`. In Codex, the session provider must also serve the
supervisor route (for example, `codex -p magpie`). Use the parent model
when the route is unavailable or unverified.

This skill never writes a model rule. No `~/.cursor/rules/pstack-models.mdc`,
`~/.claude/rules/pstack-models.md`, or client configuration edits.

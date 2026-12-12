---
name: worktrunk
description: Use the Worktrunk CLI to select, create, and manage Git worktrees, configure lifecycle hooks, or diagnose Worktrunk behavior.
compatibility: Requires the Worktrunk wt CLI.
---

# Worktrunk

Confirm `wt --version` identifies Worktrunk. Choose the worktree with the
command's branch or path argument when it has one. Use global `-C` to set
the working directory for repository lookup and commands that act on the
current worktree.

Read the installed version's full command reference for arguments, templates,
configuration, and hooks.

```bash
wt switch --help-page --plain
wt list --help-page --plain
wt merge --help-page --plain
wt remove --help-page --plain
wt config --help-page --plain
wt step --help-page --plain
wt hook --help-page --plain
```

Use `wt config show` to locate user and project configuration. Derive project
hook commands from the repository's existing checks. Ask the user to review
unapproved project commands interactively with `wt config approvals add`.

Commit preview with `wt step commit --dry-run` still runs the configured
model. Confirm the command and data scope before invoking it.

See [agent handoffs](reference/tips-patterns.md), [Claude Code integration](reference/claude-code.md),
[aliases and pipelines](reference/extending.md), [commit generation](reference/llm-commits.md),
and [troubleshooting](reference/troubleshooting.md) for workflows surrounding
the command reference. Use handoff recipes when the user asks to delegate
and the matching client or multiplexer is available.

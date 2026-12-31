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

## Finish a task

After the user authorizes the merge, run it from the target worktree.
Use `wt merge <target> --branch <task> --no-commit --no-rebase` for a committed
fast-forward. Keep the worktree if the history needs review.
Check `wt hook pre-remove --dry-run` for `user:dotfiles-archive` running
`dotfiles-wt-archive`. It verifies a local archive tag before removal.
If absent, add `--no-remove` to the merge.

For cleanup after a GitHub merge or a retry, verify that the local target
contains the task tip and check the hook preview again. If the archive
hook is absent, run `dotfiles-wt-archive <target>` in the source first.
Stop on any failure. From the target run `wt remove --foreground <task>`
only for a clean worktree this task created. Leave squash merges without
ancestry, ignored files, and other people's worktrees for review. Never
force removal, bypass a failed hook or prune the entire repository.

See [agent handoffs](reference/tips-patterns.md), [Claude Code integration](reference/claude-code.md),
[aliases and pipelines](reference/extending.md), [commit generation](reference/llm-commits.md),
and [troubleshooting](reference/troubleshooting.md) for workflows surrounding
the command reference. Use handoff recipes when the user asks to delegate
and the matching client or multiplexer is available.

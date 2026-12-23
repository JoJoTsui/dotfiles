# Worktrunk

[Worktrunk](https://worktrunk.dev) is a Git worktree manager built for parallel
AI agent workflows: one worktree per task or agent, `wt list` to see which
worktree is busy, and a `wt switch` that moves the shell into the worktree it
selects. The deployment installs it and teaches the managed agents to use it.

## What the deployment owns

| Part | Owner | Notes |
| --- | --- | --- |
| `wt` command | `deployment/common-tools.tsv` | conda-forge package `worktrunk`, exposed as `wt` |
| Agent guidance | `deployment/skills.tsv` | shared `worktrunk` skill and opt-in `wt-switch-create` |
| Bash/Zsh integration | `dot_bashrc`, `dot_zshrc` | the managed binary's `wt config shell init bash|zsh` |
| Nushell integration | `dot_local/bin/executable_dotfiles-shell-prepare` | generated `wt.nu` in the vendor autoload directory |
| Client plugins | `deployment/agents.sh` | `wt config plugins <client> install` for the installed clients |

Bash and Zsh use Worktrunk's detector-recognized `command wt config shell init`
form with a scoped managed-bin PATH. The executable guard keeps native Windows
Terminal's `wt` from winning while `wt config show` still reports both shells as
configured.

The CLI's exact Pixi pin lives with the other common tools. Its
`deployment/common-tools.tsv` row is marked `agent-tool=yes`, so a targeted
agent update reconciles `wt` (and the Homebrew formula when adopted) only while
the row's `enabled` switch is `yes`; a disabled tool leaves the binary, launcher,
and plugins untouched. macOS can adopt a
compatible command or Homebrew formula and exposes it through the common
launcher directory. The shared skill points to the installed command's
`wt <command> --help-page --plain` for command references. Its layout keeps the
authored upstream guides at the revision in `deployment/skills.lock.tsv`.
The CLI writes and owns the per-client plugin files. The Claude plugin ships its own
`wt-switch-create`, which uses Claude Code's worktree tools. Choose
`DOTFILES_SKILLS=wt-switch-create` for a standalone copy, for example when
applying the payload without installing client plugins.

Agent installation finishes through the existing client-settings merger.
This preserves plugin-added settings and gives the first deployment the same
serialization as later applies. Claude and Codex plugin installers write their
own settings format before that final merge.

## Native Windows

`wt` is not deployed on native Windows, where the name belongs to Windows
Terminal. WSL keeps the Unix deployment and the `wt` command. The shared
catalog carries the skill on every platform. Check `wt --version` before following
its Worktrunk commands on native Windows.

## Device-local state

The worktrunk user configuration (`~/.config/worktrunk/config.toml`), the
per-client plugin files, the Claude Code statusline, and the worktrees
themselves belong to the device. The deployment does not manage them and does
not remove them.

```bash
wt config show      # configuration, shell integration, and plugin state
wt list             # worktrees with the agent activity markers
```

The Claude Code statusline is installed separately, because it changes what the
user sees:

```bash
wt config plugins claude install-statusline
```

## Agent handoff

The shared skill links to the upstream handoff guide. The following command
runs an agent in its own worktree in a new Zellij pane.

```bash
zellij run -- wt switch --create fix-auth-bug -x claude -- 'Extend the session timeout.'
```

## Python environments across worktrees

For a repository with `pyproject.toml`, keep one uv-managed `.venv` in the
main worktree. Create or update it there with `uv sync --locked`. A task
worktree must reuse that environment instead of creating its own. Resolve the
main worktree with `git worktree list --porcelain`, export its absolute
`.venv` path as `UV_PROJECT_ENVIRONMENT`, and run checks with
`uv run --project "$main_worktree" --locked ...`.

When the repository also has `pixi.toml` or `[tool.pixi]` in `pyproject.toml`,
keep Pixi's `.pixi` environment in the main worktree too. Run non-Python tools
with `pixi run --manifest-path "$main_worktree/pixi.toml" --locked ...` or the
main `pyproject.toml` path. For a mixed command, invoke the uv interpreter by
absolute path through Pixi so the Python runtime remains the shared uv
environment. Pixi binaries become available through the Pixi process
environment and remain outside `.venv`. An interactive Bash shell can use
`eval "$(pixi shell-hook --manifest-path "$main_worktree/pixi.toml" --locked)"`
followed by `export PATH="$UV_PROJECT_ENVIRONMENT/bin:$PATH"`. Do not merge
Pixi `site-packages` into the uv interpreter. Do not create manager
environments inside task worktrees.

## Before changing this

Read [agent payloads](AGENT_PAYLOAD.md) before changing the skill rows or the
plugin step, and [the deployment boundary](DEPLOYMENT_BOUNDARY.md) before
changing what a step installs. The client plugin step runs inside the agent
step, so it inherits that step's proxy rule and its network expectations.

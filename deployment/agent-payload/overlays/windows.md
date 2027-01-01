## Native Windows specifics

- Use Nushell or Git Bash for daily work. Match the interpreter to each script.
- Git Bash maps POSIX paths, but do not assume Unix permissions or GNU `sed`/`timeout`.
- `wt` can launch Windows Terminal. Use Worktrunk inside WSL, or verify the
  native Worktrunk path before invoking it. Run the extensionless
  `dotfiles-dev-check` through Python when available.
- When the user requests Ego Lite, follow `~/.agents/skills/ego-lite/SKILL.md`
  if present. Run `& "$env:USERPROFILE\.local\bin\dotfiles-ego-lite.cmd" status` in PowerShell.

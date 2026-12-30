## Native Windows specifics

- Use Nushell or Git Bash for daily work. Match the interpreter to each script.
- Git Bash maps POSIX paths, but do not assume Unix permissions or GNU `sed`/`timeout`.
- When the user requests Ego Lite, follow `~/.agents/skills/ego-lite/SKILL.md`
  if present. Run `& "$env:USERPROFILE\.local\bin\dotfiles-ego-lite.cmd" status` in PowerShell.

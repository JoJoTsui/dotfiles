## macOS specifics

- Use `gtimeout` when `timeout` is absent.
- Read CPU and memory with `sysctl -n hw.ncpu` and `vm_stat`.
- In-place `sed` edits require an explicit empty suffix: `sed -i ''`.
- When the user requests Ego Lite, follow `~/.agents/skills/ego-lite/SKILL.md`
  if present. Run `"$HOME/.local/bin/dotfiles-ego-lite" status` to check setup.

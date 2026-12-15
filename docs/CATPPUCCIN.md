# Catppuccin Mocha

Keep Mocha fixed across terminals and editors so desktop appearance changes
don't switch palettes mid-session. Respect existing device choices when
[merging settings](AGENT_SETTINGS.md).

The [theme tests](../tests/test_catppuccin.py) contain the palette, client
selectors, bundle checks and device overrides. For Herdr's agent rows, see
[the layout tests](../tests/test_agent_herdr.py). Compare updates with the
[upstream palette](https://github.com/catppuccin/catppuccin/blob/main/docs/style-guide.md#palette)
and [port catalog](https://github.com/catppuccin/catppuccin/blob/main/resources/ports.porcelain.json).
Retain the [MIT notice](licenses/catppuccin-mit.txt) and individual port licenses
with vendored assets.

## Shared colors

Ghostty and the Zellij terminal read all 16 ANSI colors, foreground,
background and cursor from the [Windows Terminal Mocha scheme](../deployment/catppuccin/windows-terminal/mocha.json)
when Chezmoi renders them. The scheme comes from
[Catppuccin for Windows Terminal](https://github.com/catppuccin/windows-terminal).
Zellij's session theme controls its tabs and panes separately. Ghostty loads
`~/.config/ghostty/config.local.ghostty` last for device overrides.

Use mauve for focus and prompts, blue for functions and links, green for
success, yellow for warnings and red for errors. In Nushell, the completion,
history and help menus share the TUI and explore selection colors. Set local
overrides in `~/.config/dotfiles/nu.local.nu`. Both Yazi appearance modes
select Mocha by default. The settings merge keeps existing flavor choices.
Herdr and the configured coding agents use the same accent, text, success,
warning and error roles. Qoder's merge removes its two exact legacy Mocha UI
values while preserving customized values.

To check the rendered colors and the installed tools in temporary homes, run
`PYTHONPATH=tests python3 -m unittest -v test_catppuccin test_agent_herdr.AgentHerdrTests.test_herdr_config_is_valid`.

## Limits

- Command Code 1.96.2 supports only `dark`, `light` and `auto`, with no custom
  Catppuccin palette. The deployment selects `dark` in
  `~/.commandcode/config.json`, migrates `auto` to `dark`, and preserves an
  explicit `light` selection.
- VS Code Remote needs the
  [Catppuccin extension](https://github.com/catppuccin/vscode) on the local
  client. Check GUI extension installation by launching the application.
- Codex colors syntax and diffs. Pane applications can use their own colors.
  Tailspin uses ANSI names, so the terminal supplies its actual colors.
- Leave browser profiles, btop and bottom to the device owner.

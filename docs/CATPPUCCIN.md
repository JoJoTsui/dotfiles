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

## Limits

- VS Code Remote needs the
  [Catppuccin extension](https://github.com/catppuccin/vscode) on the local
  client. Check GUI extension installation by launching the application.
- Codex colors syntax and diffs. Pane applications can use their own colors.
  Tailspin uses ANSI names, so the terminal supplies its actual colors.
- Leave browser profiles, btop and bottom to the device owner.

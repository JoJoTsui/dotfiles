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

## Where the colors come from

The common profile includes the palettes for the tools it installs.
`developer-portable` is still accepted for older profiles. It is no longer
needed for lsd and lazygit. An optional bundle only adds settings where
the [bundle catalog](../deployment/bundles.tsv) supports it.

| Tools | Color source and scope |
| --- | --- |
| Bash, Zsh, Nushell, Git Bash | [Starship](../dot_config/starship.toml) prompt. Nu also loads its [syntax and menu palette](../dot_config/nushell/catppuccin_mocha.nu) beside `config.nu` in XDG, Windows and macOS discovery directories. |
| Windows PowerShell, PowerShell 7, CMD | [Managed launchers](WINDOWS_STARSHIP.md) load Starship and the shared terminal defaults. PSReadLine and Clink supply input highlighting. |
| Windows Terminal | Native Windows `desktop` adds the [shared appearance and copy defaults](WINDOWS_DEPLOYMENT.md#windows-terminal) and Mocha for new Starship profiles. |
| Orca | The `desktop` bundle manages [portable terminal preferences](ORCA.md#catppuccin-terminal-colors) on Windows, macOS and Linux workstations. WSL and server-only hosts skip them. |
| Ghostty | macOS receives the Mocha scheme. |
| Fish, tcsh | Linux and WSL `developer` install interactive Starship hooks. Fish uses its built-in Mocha variant. The tcsh startup file is created only if neither `.tcshrc` nor `.cshrc` already supplies it. |
| Yazi, bat, bat-extras, delta, Helix | [Yazi](YAZI.md) includes a flavor and syntax theme. Bat, delta and Helix select Mocha. Bat-based commands inherit the same syntax palette. |
| Git, lazygit, GitUI | Git colors branches, status, grep and diffs. `~/.config/git/local.conf` loads last. The [lazygit theme](../deployment/client-settings/lazygit-settings.yml) is a base on macOS and Windows so an XDG override still wins. Linux and WSL seed a missing GitUI `theme.ron`. |
| eza, lsd, fd, ls | Vivid supplies file-type colors through `LS_COLORS`. Eza also gets metadata colors and lsd gets a [custom palette](../deployment/client-settings/lsd-colors.yaml). |
| less | [Pager defaults](../dot_config/create_lesskey) use terminal colors for prompts, errors, line numbers and search results. The [lesskey file](https://man7.org/linux/man-pages/man1/lesskey.1.html) keeps the caller's `LESS` flags, including Git's `FRX`. Existing `.config/lesskey`, `.lesskey` and `_lesskey` files take precedence. |
| jq, ripgrep, ripgrep-all | [jq type colors](https://jqlang.org/manual/v1.8/#colors) distinguish keys, strings, numbers and booleans. The [ripgrep defaults](../dot_config/ripgrep/mocha) color paths, line numbers and matches. Neither forces ANSI output in pipes. |
| GitHub CLI, Glow | [Glamour](../dot_config/glamour/mocha.json) provides Markdown headings, links, tables and code. [GitHub CLI](https://cli.github.com/manual/gh_help_environment) reads `GLAMOUR_STYLE`. Glow reads `GLOW_STYLE` on Linux and WSL. |
| fzf, Skim, zoxide, Atuin, Tailspin | fzf and Skim share selection and prompt colors. Zoxide's interactive search inherits fzf. Atuin has a Mocha theme. Tailspin uses terminal ANSI colors. |
| bottom | The [monitor palette](../deployment/client-settings/bottom.toml) covers tables, widgets, graphs, battery and network activity. An existing named theme keeps control of the colors. |
| Herdr, Zellij | Unix installs get Herdr's theme. Linux and WSL get a Mocha Zellij config if the file is absent. The developer bundle also supplies the pane layouts and shell choices. |
| Fastfetch, Tealdeer, Navi, procs | The `developer` bundle uses RGB for Fastfetch and Tealdeer. Navi and procs use the terminal's ANSI palette. |
| Neovim, Zed, VS Code Remote | The developer bundle includes the Neovim theme. Desktop installs request the Zed extension. Remote profiles select the VS Code extension. |
| Claude, Codex, Kimi, MiniMax, Pi, OpenCode, Qoder, dsh-tui | [Client settings](AGENT_SETTINGS.md) select the supported built-in or custom themes for managed clients. Targeted agent updates leave unrelated terminal settings untouched. |

The [shared shell model](../.chezmoidata.toml) keeps explicit environment
values. For example, set `RIPGREP_CONFIG_PATH`, `BAT_THEME`, `EZA_COLORS`,
`GLAMOUR_STYLE`, `GLOW_STYLE`, `FZF_DEFAULT_OPTS` or `JQ_COLORS` before
startup. Use [device-local shell files](SHARED_SHELL_SETTINGS.md) for
persistent choices. Start a fresh shell after deployment.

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
- Programs using standard ANSI colors inherit the terminal palette. Tools
  with fixed colors or a short list of built-ins can still differ. For
  example, xh exposes auto, Solarized, Monokai and Fruity. Difftastic uses
  background brightness. CLI output stays under each program's own color
  controls. Plain output and binary formats have no palette to select.
- Browser profiles, btop, fonts and personal terminal profiles are device-owned.

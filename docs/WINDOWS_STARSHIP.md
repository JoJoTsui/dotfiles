# Starship on native Windows

[Starship supports PowerShell and CMD](https://starship.rs/guide/). CMD uses
[Clink](https://chrisant996.github.io/clink/clink.html) for its prompt hook.
The [Windows deployment](WINDOWS_DEPLOYMENT.md) provides three interactive
launchers under `%USERPROFILE%\.local\bin`.

| Windows Terminal profile | Launcher | Requirement |
| --- | --- | --- |
| Windows PowerShell (Starship) | `dotfiles-powershell.cmd` | Windows PowerShell 5.1 |
| PowerShell 7 (Starship) | `dotfiles-pwsh.cmd` | A device installation of `pwsh.exe` on PATH |
| Command Prompt (Starship) | `dotfiles-cmd.cmd` | Portable Clink on x64 Windows |

The Windows plan lists supported launchers under `settings.secondaryShells`.
With the `desktop` bundle, choose a profile from the Windows Terminal menu
or press **Ctrl+Shift+1** for Windows PowerShell with Starship and
**Ctrl+Shift+2** for Command Prompt with Starship. These shortcuts use the
profile GUIDs, so changing the profile order leaves the targets intact.
Existing custom shortcuts and explicit unbindings take precedence.

Windows Terminal 1.25 and 1.26 can still show the original profile numbers
in the new-tab menu. Press the shortcut and look for `PS` or `CMD` in the
Starship prompt, or choose the entry labeled `(Starship)` from the menu.

The PowerShell 7 profile appears when deployment detects `pwsh.exe`. Run the
launcher directly if you installed PowerShell 7 later. For example, to open
CMD from PowerShell without the desktop bundle, run
`& "$env:USERPROFILE\.local\bin\dotfiles-cmd.cmd"`.

The profiles leave the default shell and existing Terminal entries in place.
Plain `cmd.exe`, `powershell.exe` and `pwsh.exe` keep their usual startup
behavior. The launchers load the managed Windows environment in a child
process. They skip personal PowerShell profiles and CMD AutoRun. They leave
the registry, persistent execution policy and account PATH untouched.

## Appearance and local settings

All three shells use [the shared Mocha prompt](../dot_config/starship.toml).
The shell segment displays `PS`, `pwsh` or `CMD`. A Nerd Font with Powerline
glyphs is needed for the symbols and separators. If you see boxes, select
an installed Nerd Font in Windows Terminal's profile appearance settings.
PowerShell also uses Mocha syntax colors when PSReadLine supports them.
CMD uses Mocha input colors in a separate Clink profile.

An explicit `STARSHIP_CONFIG` or `STARSHIP_CACHE` wins. The defaults are
`~/.config/starship.toml` and `~/.cache/starship`. Clink stores settings and
history under `~/.local/state/dotfiles/clink`. Override its deployed
`default_settings` in that profile's `clink_settings` file. An existing
personal Clink profile remains separate.

## Installation and checks

A full deployment provides Starship from Pixi and installs the
[pinned portable Clink release](../deployment/windows-assets.json) under
`~/.local/share/dotfiles/clink/<version>`. The installer checks the ZIP digest,
its executable and DLL, and the reported version before reuse. It preserves
and reports conflicting files. The managed Clink profile disables automatic
updates by default. `-ApplyOnly` writes launchers and settings without
installing either runtime. If the portable copy is absent, the CMD launcher
can also use an existing `clink_x64.exe` on PATH (Clink 1.2.30 or newer).

To check an isolated full installation, start each launcher under its
target home. Verify the shell segment, run `git status` inside a repository
and check that a second prompt appears. In PowerShell,
`$env:STARSHIP_SHELL` should show `powershell` or `pwsh`. In CMD,
`echo %STARSHIP_SHELL%` should show `cmd`. Use `exit` to return.

Clink's DLL lookup can fail if the profile path contains characters outside
the Windows ANSI code page. The launcher uses a short executable path when
available. If short filenames are disabled and Clink reports a DLL mismatch,
use a profile path representable by the local code page. WSL uses its own
Unix shell setup.

If the destination path contains `%`, Chezmoi 2.73.3 also needs a usable
Windows short name for its cache directory. Deployment stops with a cache
path diagnostic when Windows cannot supply one. Use a destination without
`%` on those volumes.

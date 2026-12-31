# Ego Lite on Windows and macOS

Use Ego Lite on a Windows x64, Intel Mac or Apple silicon workstation.
Citro Labs lists Linux on its [roadmap](https://lite.ego.app/download).
The [publisher's installer guide](https://github.com/citrolabs/ego-lite/blob/main/skills/ego-browser/references/install.md)
has no headless Linux build. Linux, WSL and remote-compute hosts skip
these files.

## Prepare the launcher and skill

For the GUI and skills together, use the [single-app command](COLLABORATION_HOST.md#set-up-one-app).
Run `.\deployment\collaboration.ps1 -Action install -Only ego-lite` on Windows
or `bash deployment/collaboration.sh install --only ego-lite` on either Mac architecture.
The following alternatives prepare the support files first.

Choose one setup path. The launcher needs Python 3. The skill fetch needs
Git or a prepared [offline library](AGENT_PAYLOAD.md#choose-a-skill).

| Setup | Windows PowerShell | macOS |
| --- | --- | --- |
| Only Ego Lite support | `.\bootstrap.ps1 -Area ego-lite` | `bash bootstrap.sh --area ego-lite` |
| Full workstation | Include `desktop` in `-Bundles` | Include `desktop` in `--bundles` |
| [Collaboration](COLLABORATION_HOST.md) | `.\deployment\collaboration.ps1 -Action install` | `bash deployment/collaboration.sh install` on Apple silicon |

Each path supplies the launcher, create-only settings and the `ego-lite`
companion when shared skills are enabled. The standalone area works on a
fresh machine. Add `-Plan` or `--plan` to preview it. Rerun it to refresh
the files without changing your saved profile, other skills or client settings.

For collaboration with the GUI, append `-WithEgoLite` on Windows or
`--with-ego-lite` on Mac to the install command. Otherwise use the separate
installer below.

## Install or reuse the app

Run these commands in a new terminal after deployment. They work in
PowerShell, CMD and the macOS shell.

```console
dotfiles-ego-lite status
dotfiles-ego-lite install
dotfiles-ego-lite open
```

If the terminal cannot find the launcher, use its full path. Replace
`status` with the desired action.

| Shell | Command |
| --- | --- |
| PowerShell | `& "$env:USERPROFILE\.local\bin\dotfiles-ego-lite.cmd" status` |
| CMD | `"%USERPROFILE%\.local\bin\dotfiles-ego-lite.cmd" status` |
| macOS | `"$HOME/.local/bin/dotfiles-ego-lite" status` |

`status` reports the GUI version, bundled helper, command found on PATH,
and skill entries in the default folders of the shared library, Claude,
MiniMax, Codex, Cursor, and OpenCode. It checks entry paths without
opening or writing the skills. A missing app-managed entry calls for
onboarding. The bundled guide still works without that entry.
It returns an error if the app or bundled helper is missing. `install` keeps
an existing app, including a newer release. If an existing app lacks its
helper, repair it through Ego. Bootstrap and agent updates never install or
open the browser.

| System | What an explicit install does |
| --- | --- |
| Windows x64 | Runs the [publisher's installer](https://github.com/citrolabs/ego-lite/blob/v2.3.0/skills/ego-browser/scripts/install.ps1) after checking its x64 product name and Citro Labs Authenticode signature. Windows may ask for administrator approval. |
| macOS x64 and arm64 | Downloads the matching [publisher DMG](https://github.com/citrolabs/ego-lite/blob/v2.3.0/skills/ego-browser/scripts/install.sh), verifies the bundle identifier, developer team, Gatekeeper assessment and executable architectures, then publishes to `~/Applications/ego lite.app`. It also recognizes `/Applications/ego lite.app`. |

The [installer adapter](../dot_local/lib/dotfiles/ego_native.py) uses Ego's
current download channel. The browser manages its own updates. Its version
can differ from the [GitHub skill release](https://github.com/citrolabs/ego-lite/releases/tag/v2.3.0).

Complete [onboarding](https://github.com/citrolabs/ego-lite/blob/v2.3.0/skills/ego-browser/references/install.md)
in the app. Choose what to import, then restart the terminal and any running
agents so they can find `ego-browser`.

## Startup and shortcuts

`dotfiles-ego-lite open` keeps normal browser startup. Run
`dotfiles-ego-lite open settings` for Ego settings or
`dotfiles-ego-lite open profiles` for profile settings.

Chezmoi creates [the launcher settings](../dot_config/dotfiles/create_ego-lite.json)
at `~/.config/dotfiles/ego-lite.json` only when missing. On Windows, `~` is
`%USERPROFILE%`. Change `open` to a preferred HTTPS page, or add a named
shortcut such as `"help": "https://lite.ego.app/document/"` and run
`dotfiles-ego-lite open help`. Only `https://` and `ego://` pages are accepted.
Keep private links and credentials out of the file.

These settings affect launches through this command. The browser keeps its
own [preferences](https://lite.ego.app/changelog), profiles, sign-ins, history
and sync choices. The deployment leaves those files and the default browser
alone.

## Agent skills

Ask for `ego-lite` explicitly. The [companion](../deployment/skill-overlays/ego-lite/SKILL.md)
uses `dotfiles-ego-lite guide` to run the installed app's `ego-browser skill`.
The [catalog lock](../deployment/skills.lock.tsv) pins the companion's
upstream resources. The [browser's entry skill](https://github.com/citrolabs/ego-lite/blob/v2.3.0/docs/ego-browser-skill-command.md)
keeps its separate name, `ego-browser`. The deployment does not claim or
prune that copy, register an MCP server or grant site access.

The [shared skill library](AGENT_PAYLOAD.md#ownership-and-recovery) also
publishes the companion to the Claude and MiniMax skill folders. For a
development check, ask the agent on the computer running your app to
`Use Ego Lite to open http://localhost:3000 in a new task Space. Test the menu at narrow and wide widths and report what changed.`
Use the actual URL of your development server. Spaces can share logins.
The companion leaves your existing tabs alone.

## Keep or remove the companion

A full apply without `desktop` prunes copies supplied only by that bundle.
The standalone area and collaboration create
`~/.local/state/dotfiles/ego-lite.enabled` to keep their companion through
that apply. To return to bundle selection, remove just this marker and
run a full apply with shared skills enabled. The app, profiles and
launcher settings stay on the device.

# Ego Lite on Windows and macOS

Select the `desktop` bundle on a Windows x64, Intel Mac or Apple silicon
workstation. It adds the launcher, its startup file and the `ego-lite`
companion skill. Linux, WSL and remote-compute hosts skip them. Keep your
other bundle names when adding `desktop` to an existing deployment.

## Install or reuse the app

Run these commands in a new terminal after deployment. They work in
PowerShell, CMD and the macOS shell. The launcher uses the common Python
installation.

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

`status` reports the GUI version, bundled helper and command found on PATH.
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

A full apply without `desktop` prunes managed companion copies.
Existing browser data, startup choices and the installed app remain
on the device.

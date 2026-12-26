# Orca installation and handoff

Herdr remains the default until the operator switches a Run to Orca.
Select the `desktop` bundle on a workstation to deploy
[Orca terminal colors](#catppuccin-terminal-colors). The configuration step
does not install Orca, start a runtime, register hosts or change the CLI.
On Windows, [register SSH and WSL hosts](#ssh-and-wsl-hosts-in-the-windows-app)
in the desktop app.

| Target | Desktop preferences | Command checked by the installer |
| --- | --- | --- |
| Native Windows | `%USERPROFILE%\.orca\settings.json` | `resources\bin\orca.exe` inside the GUI installation |
| macOS | `~/.orca/settings.json` | `orca` bundled with the Apple silicon app |
| Linux workstation with a separate desktop app | `~/.orca/settings.json` | The Linux installer supplies only the x86_64 server |
| Linux server or remote-compute role | No GUI settings | `orca-ide` in the managed Linux server bundle |
| WSL | Windows owns the GUI settings | Orca's `orca-ide` bridge to Windows |

The standalone installers use the
[release catalog](../deployment/orca/releases.tsv) and the publisher's
[latest stable release](https://github.com/stablyai/orca/releases/latest).
Install reuses a healthy managed version. Update checks the stable channel.
Status checks the local installation. Missing asset evidence stops an update.

## Headless Linux x86_64 and Apple Silicon macOS

The standalone Linux server bundle is for a Linux host, not WSL. WSL uses the
Windows Orca desktop and its WSL CLI bridge; `deployment/orca.sh` refuses
standalone WSL installs and updates so it cannot replace that launcher.

Run from this repository as the account owner, with `~/.local/bin` on PATH.

```bash
bash deployment/orca.sh install
bash deployment/orca.sh status
bash deployment/orca.sh update
```

On a T9K account where `~/.local` links into a persistent home, set
`DEPLOY_HOME` to the verified physical account root that owns that directory.
The installer refuses symlinked destinations. It checks SHA-256, probes the
candidate and records the accepted release in
`~/.local/state/dotfiles/installations.tsv`.

- **Headless Linux** installs the [server-only bundle](https://orca.dev/docs/remote-servers)
  under `~/.local/share/dotfiles/orca/current`. The CLI is `orca-ide`.
  Keep the GNOME screen reader's `orca` command. Start a local test runtime
  with `orca-ide serve --bind 127.0.0.1 --no-pairing --port 6768`. In another
  terminal check `orca-ide status --json`. Stop the foreground process when done.
  The installer enables no service, pairing or remote access.
- **macOS arm64** installs the signed app under
  `~/.local/share/dotfiles/orca/current/Orca.app`. Launch it with `open`
  and use the bundled `orca` CLI through `~/.local/bin/orca`. Status checks
  the signature, the app's `CFBundleShortVersionString` and the recorded CLI
  digest before comparing the CLI version with the desktop release. A changed
  CLI digest needs verification before the adapter can run that executable.

For a [separately installed Linux desktop](https://orca.dev/docs/install),
`deployment/orca.sh status` checks only the managed server. With the desktop
open, compare [`orca-ide --version`](https://orca.dev/docs/cli/reference)
with the local runtime's `result.runtime.appVersion` from
`orca-ide status --environment local --json`. The server and desktop use the
same command name. Check `command -v orca-ide` before interpreting the result.

## Native Windows x86_64 GUI

```powershell
.\deployment\orca.ps1 -Action install
.\deployment\orca.ps1 -Action status
.\deployment\orca.ps1 -Action update
```

The adapter resolves the stable release, checks the matching release digest and
Authenticode signature, and runs silent setup into
`%LOCALAPPDATA%\Programs\Orca` by default. A dropped installer download is
retried up to three times. Pass `-InstallDir` to select another
absolute directory up to 79 characters long without a semicolon. It probes the
bundled CLI under `<InstallDir>\resources\bin\orca.exe` and records acceptance in
`%USERPROFILE%\.local\state\dotfiles\orca-installation.json`. It preserves an
existing unrecorded installation or directory and does not wire a Windows
Magpie gateway. Orca manages its own CLI registration and PATH entry.

Status checks for the desktop executable and matches the Windows app
registration to its path. The executable's product version can omit the
release patch number. Status compares the registered release with the
bundled CLI's `--version` and reports a mismatch. If registration is missing,
it labels the desktop version unverified and requires the recorded CLI version.
A matching newer pair stays in place even if the recorded version is older.
Use the bundled CLI's `status --environment local --json` to inspect the
running local app separately from an SSH or WSL environment.

## SSH and WSL hosts in the Windows app

Open the managed Windows app. From PowerShell run
`.\deployment\orca.ps1 -Action hosts` to check the bundled CLI, availability of
`ssh.exe` and `wsl.exe`, installed WSL 2 distros and Orca's host counts.
This check leaves the profile untouched. It does not start a distro, run
OpenSSH, inspect keys, contact remote servers or approve a connection.

For repeatable checks, keep a UTF-8 file on the Windows device, outside Git.
Use one pipe-delimited row per desired host. Replace these examples with
your own Windows OpenSSH alias, new SSH endpoint and distro name.

```text
ssh|existing-alias
ssh|lab|lab.example.invalid|alice|22
wsl|Ubuntu
```

```powershell
$targets = Join-Path $env:USERPROFILE '.config\dotfiles\orca-hosts.tsv'
.\deployment\orca.ps1 -Action hosts -HostsFile $targets
.\deployment\orca.ps1 -Action hosts -HostsFile $targets -Configure
```

Only `-Configure` with five-field SSH rows writes files. Those rows replace
the managed alias list in `%USERPROFILE%\.ssh\dotfiles-orca.conf`. Use unique
aliases and keep keys, passwords, jump hosts and other SSH options out of
the targets file. An existing alias needs only the two-field form. If
`%USERPROFILE%\.ssh\config` is missing, the adapter creates it with
`Include dotfiles-orca.conf`. For an existing config, add that line once
before the first `Host` or `Match` block. The adapter preserves the file.

1. For [SSH](https://orca.dev/docs/ssh), use **Settings → SSH → Sync
   ~/.ssh/config** or restart Orca. Use **Restore removed hosts** for an alias
   previously removed in Orca. Confirm the destination and verify its host
   key before connecting. Orca sets up its server on the first connection.
2. For [WSL](https://orca.dev/docs/wsl-hosts), open **Settings → Remote Orca
   servers → WSL hosts**. Enable **WSL distros as hosts** if needed. Choose
   **Add WSL distro** and select the local WSL 2 distribution. **Start and add**
   starts a stopped distro. This step authorizes Orca to install and start
   its Linux server. Choose that host when opening the Linux project.
3. While the app is running, check registrations again.

```powershell
.\deployment\orca.ps1 -Action hosts -HostsFile $targets -RequireRegistered
```

This returns a failure for a missing or ambiguous SSH label, a missing or
WSL 1 distro, or a distro absent from Orca. It checks the local
[`orca host list --json`](https://orca.dev/docs/cli/reference) by SSH label
and WSL distro ID. A saved host can be disconnected. Confirm endpoint changes
and test a terminal on each selected host in the app. The CLI cannot approve
these steps, and a stopped desktop may omit SSH labels from its inventory.

## Catppuccin terminal colors

The `desktop` bundle applies [two preferences](../deployment/client-settings/orca-settings.json)
on Windows, macOS and Linux workstations. New files select Catppuccin Mocha
and use it for both appearances. The managed Linux server payload disables
this desktop step. WSL and remote-compute profiles skip it too.

The deployer stores only its own defaults in
`~/.local/state/dotfiles/client-settings/orca-settings.json`. It can update
an unchanged deployment. A file you edited, including JSONC comments, stays
intact. Keybindings, SSH aliases, host registrations, credentials and
workspace state stay on the device.

Orca is rolling out [file-based settings](https://orca.dev/docs/settings#settings-file).
When **Settings → General** has no `settings.json` footer, choose
**Catppuccin Mocha** in **Settings → Terminal**. The installed release alone
does not establish whether the app reads the file.

## Windows GUI WSL CLI and integrated agents

After adding the WSL host, register the separate WSL CLI bridge under
Settings -> General -> Orca CLI -> WSL shell command. Orca writes
`~/.local/bin/orca-ide` and `~/.local/share/orca/orca-wsl-bridge.ps1` inside
WSL; this bridge invokes the Windows Orca CLI with the WSL working directory.
Run `bash deployment/orca.sh status` in WSL to check the Orca-managed pair
and see the CLI version. Compare it with the Windows desktop and bundled CLI
reported by `.\deployment\orca.ps1 -Action status`.
Do not install the standalone Linux server in WSL.

Keep the WSL dotfiles deployment current before opening Orca. Its full apply
installs the agent CLIs, wires them to Magpie, and keeps `~/.local/bin` on the
login PATH used by Orca detection. Orca may add its own hooks to
`~/.claude` and `~/.codex`; dotfiles preserves device-owned keys during client
settings merges. Check the runtime and then install the Orca skills from WSL:

```bash
orca-ide status --json
orca-ide orchestration run-list --json
orca-ide skills get orchestration --full >/dev/null
```

The WSL bridge forwards the Windows CLI, so `orca-ide skills install` refuses
there. Install bundled Orca skills from the Orca desktop UI on the host that
runs the agents; the guide query above reads the bundled guide without writing
one.

Use `deployment/orca/worker.sh` from the task worktree for explicit Worker
dispatch after those checks pass. Its start preflight requires the answering
gateway, listed `workhorse` group, and selected agent wiring, not unrelated
optional route findings. Keep the Windows local host out of the Magpie paths:
it has no Magpie gateway wiring.

## Using Magpie

Use [Magpie](MAGPIE.md) to configure the clients. Check
`dotfiles-magpie status` and `dotfiles-magpie routes CLIENT`.
Start the Conductor on the verified advisor route, for example OpenCode.
Plain Codex retains its subscription. Use `codex -p magpie` only when
explicitly selected by the operator for that session. Never copy
provider credentials into Orca settings or project state.

Verify the runtime and read `orca skills get orchestration --full` first
(`orca-ide` on Linux). Check [orchestration availability](https://orca.dev/docs/cli/orchestration)
on the actual host. Wait for `orca orchestration run-list --json` to succeed.
Status can return before the runtime is ready. Create the Run from your
own Orca terminal so the coordinator inbox belongs to the right session.
Use an existing task and its isolated worktree. From that worktree, preview
and then explicitly dispatch one bounded task, substituting the repository
path and task ID below.

```bash
bash "$DOTFILES/deployment/orca/worker.sh" "$task_id" pi
bash "$DOTFILES/deployment/orca/worker.sh" --start "$task_id" pi
```

| Last argument | Worker launch |
| --- | --- |
| `pi`, `opencode` | Orca launches the client with `magpie/group/workhorse` in the current isolated worktree. |
| `claude` | Orca launches Claude with `group/workhorse`. |
| `codex` | Native subscription, `gpt-6.1-terra` for this Worker only. |
| `mcode` | MiniMax Code (`minimax-code`) with `custom_provider:magpie/group~workhorse`. |
| `codex-magpie` | Manual opt-in for this Worker only, `codex -p magpie --model group/workhorse`. |

For mcode and the explicitly selected Codex profile, the launcher creates
a fresh terminal and selects the model in the client. It checks the returned
handle and waits for readiness before passing that handle to
`orchestration worker-start`. Orca disallows combining `--terminal` with
`--model`. These paths require jq. No launcher changes a client default.
Check the Run before retrying. If a Dispatch exists, follow it and do not
resend. If no Dispatch exists, confirm the same terminal is ready before
binding it. Never switch profiles on failure.

Orca 1.4.321 can label a generic `Enter confirm · Esc cancel` menu as
`agent-hooks-review-prompt`. Ask for human review only if the affected
pane shows a decision. Otherwise record the Dispatch ID and wait reason
as unresolved. Leave local mcode settings alone. A new shell cannot
approve a prompt from a closed test session.

```bash
# On Linux, inspect an existing Dispatch without reading the conversation.
orca-ide orchestration worker-show --dispatch "$dispatch_id" --full --json |
    jq '.result | {status: .dispatch.status, outcome: .projection.outcome, waiting: .observation.agentWait.reason}'
```

Check the effective launch and the assigned Task and Dispatch IDs.
The Worker writes its [handoff](../deployment/agent-payload/COLLABORATION.md)
and sends `worker_done` from the assigned session. Verify the Task is
completed and its Dispatch succeeded. For a recovery drill give a fresh
Conductor only the project state and referenced handoff, with no session
history. Confirm it identifies the same task, result and next action.
Check live Orca state before issuing another Dispatch. Keep Herdr settings intact.

For a low-quota CLI smoke test request a single `OK` without tools and
check both the process status and final reply. Test OpenCode and Pi with
`magpie/group/workhorse`, Claude and Codex's Magpie profile with
`group/workhorse`, and mcode with `custom_provider:magpie/group~workhorse`.
Check `group/advisor` once with a synthetic decision. If groups are absent,
verify the offered models before using `gpt-6.1-terra` for execution or
`gpt-6-luna` for review. These are test choices only.

Before switching, require one successful supervised Dispatch, a matching
completion receipt and a human-readable HANDOFF. Do not mirror live events
into the ignored project state.

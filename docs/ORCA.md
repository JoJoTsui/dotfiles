# Orca installation and handoff

Herdr remains the default until the operator switches a Run to Orca.
A normal dotfiles apply leaves Orca alone. The standalone adapters use the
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
  and use the bundled `orca` CLI through `~/.local/bin/orca`.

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
Magpie gateway; Orca manages its own CLI registration and PATH entry.

## Windows GUI WSL CLI and integrated agents

Use a WSL 2 distro as the Orca host so git, worktrees, terminals, and the
Magpie-wired agents run in Linux. In the Windows app, add `Ubuntu` under
Settings -> Remote Orca servers -> WSL hosts. Then register the WSL CLI under
Settings -> General -> Orca CLI -> WSL shell command. Orca writes
`~/.local/bin/orca-ide` and `~/.local/share/orca/orca-wsl-bridge.ps1` inside
WSL; this bridge invokes the Windows Orca CLI with the WSL working directory.
Run `bash deployment/orca.sh status` in WSL to check that Orca-managed pair.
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

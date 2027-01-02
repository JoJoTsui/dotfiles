# Desktop apps and collaboration

## Set up one app

Run one command from the checkout in your own account. Replace `plan` with
`install` to add the missing app or `status` to check the local installation.
The single-app paths skip Magpie, Orca, Feishu, OpenCode, and mail pairing.
They leave the saved bootstrap profile alone.

| App | Windows x64, PowerShell | macOS, Bash |
| --- | --- | --- |
| ChatGPT with Dot | `.\deployment\collaboration.ps1 -Action plan -Only dot` | `bash deployment/collaboration.sh plan --only dot` |
| Ego Lite with skills | `.\deployment\collaboration.ps1 -Action plan -Only ego-lite` | `bash deployment/collaboration.sh plan --only ego-lite` |
| Tailscale | `.\deployment\collaboration.ps1 -Action plan -Only tailscale` | `bash deployment/collaboration.sh plan --only tailscale` |

### Connect this computer to Dot

1. Install the new [ChatGPT desktop app](https://help.openai.com/en/articles/20001276-moving-to-the-new-chatgpt-desktop-app)
   with the Dot command above. It checks the Windows Store package or
   the signed Mac app. Missing apps require WinGet or Homebrew.
   OpenAI plans to end Intel Mac support on January 15, 2027.
2. Open ChatGPT, sign in, and open your Dot's profile. Under
   **Computers**, find **Your computer** and choose **Allow access**.
   Review what your Dot can do before you confirm. Repeat on each computer
   you want to connect. Keep ChatGPT open on each one.
3. Ask Dot for a read-only check on the selected computer, such as the name
   of the current Git branch in a specified project. Confirm the local task
   appears on that computer. The setup command cannot verify account access.
   To disconnect, choose **Revoke access** in the
   [Dot profile](https://help.openai.com/en/articles/20001530-getting-started-with-your-dot).

### Prepare Ego Lite

The single-app install prepares the [launcher, settings and companion
skill](EGO_LITE.md) before installing or reusing the GUI. Complete onboarding
in the app. Check `dotfiles-ego-lite status` after reopening the terminal.
The app owns `ego-browser`. Bootstrap owns the separate `ego-lite` companion.

### Connect Tailscale

Use `tailscale` separately. The full collaboration install never adds a VPN.
Installation can require administrator privileges. Existing clients keep
their accounts and preferences.

- On [Windows](https://tailscale.com/docs/install/windows), WinGet installs
  `Tailscale.Tailscale`. Use the system tray to sign in. The check verifies
  the publisher of the CLI in the standard Program Files folder.
- On [macOS](https://tailscale.com/docs/install/mac), the command reuses
  the signed standalone or App Store app. It installs the
  [standalone cask](https://formulae.brew.sh/cask/tailscale-app) if missing.
  Review any separate CLI installation before adding another variant.
  Open Tailscale, review the system extension and VPN prompts, then sign in.
  The Mac check uses the system Perl to stop its own CLI probe after five
  seconds. If approval is still pending or the probe stalls, the command
  returns 2 and leaves the desktop app running. Retry `status` after signing in.
- On native x86_64 or arm64 Linux, run
  `bash deployment/collaboration.sh install --only tailscale`.
  A missing client uses the configured apt, dnf, or pacman repositories.
  If the package is unavailable, follow the [distribution instructions](https://pkgs.tailscale.com/stable/)
  and retry. Check that `tailscaled` is running. On a new device, run
  `sudo tailscale up` in a private terminal and follow the login link.
  Status needs `jq` or Python 3. For WSL, use the Windows command on the host.

Repeat the command with `status`. A successful check means the local
client reports `Running`. Peer reachability and access rules need a separate
check. The command does not log sign-in links or peers, join a tailnet,
enable SSH, or set routes, DNS, or exit nodes.

### Prepare Lark CLI

Use this setup to [read Feishu documents and chat history from Orca](ORCA.md#start-from-an-orca-chat).
Sending a DM through Orca and emailing Dot work independently of Lark CLI.

1. On Windows x64, run the following commands from the trusted checkout.

   ```powershell
   .\deployment\collaboration.ps1 -Action plan -Only lark-cli
   .\deployment\collaboration.ps1 -Action install -Only lark-cli
   .\deployment\collaboration.ps1 -Action status -Only lark-cli
   $lark = Join-Path $HOME '.local\bin\lark-cli.exe'
   if (!(Test-Path -LiteralPath $lark)) {
       $lark = (Get-Command lark-cli.exe -CommandType Application -ErrorAction Stop).Source
   }
   ```

   The installer reuses a compatible native executable. Otherwise it
   verifies the [1.0.102 release](https://github.com/larksuite/cli/releases/tag/v1.0.102)
   archive and executable against the pinned SHA-256 digests before publishing
   `~/.local/bin/lark-cli.exe`. Status checks the binary offline. It does
   not prove that your account can read a document.
2. Keep an existing authorized user profile. On a fresh PC, run
   `& $lark config init --new --brand feishu --name orca` in your terminal and review
   the app setup in Feishu. Choose `--brand lark` for international Lark.
   Keep the CLI profile separate from Orca's bot credentials. Leave the
   event listener with Orca.
3. Authorize only the reads you want. The following grants cover
   [documents](https://github.com/larksuite/cli/blob/v1.0.102/shortcuts/doc/docs_fetch.go),
   [chat history](https://github.com/larksuite/cli/blob/v1.0.102/shortcuts/im/im_chat_messages_list.go)
   and [message search](https://github.com/larksuite/cli/blob/v1.0.102/shortcuts/im/im_messages_search.go).
   The history shortcut checks group and direct message permissions.
   Both chat shortcuts declare a reactions scope even when the command
   skips reaction lookups. For document access alone, use only the first scope.

   ```powershell
   & $lark auth login --scope "docx:document:readonly im:message.group_msg:get_as_user im:message.p2p_msg:get_as_user im:message.reactions:read search:message"
   ```

   Your organization may need to enable scopes for the app. Review them
   before consenting. Keep sign-in links, codes and profile files on your
   device. Use the [Lark CLI guide](https://github.com/larksuite/cli) for
   other platforms and existing profiles.
4. Check the active user and effective grants locally with
   `& $lark auth status --json --verify`. The granted set can exceed the
   scopes requested at sign-in. Review or revoke access in
   [Feishu's application authorization settings](https://www.feishu.cn/hc/zh-CN/articles/127420464016).
   The repository command only reads Lark data. The underlying CLI may
   have write access. Never publish its account diagnostics.

## Full collaboration setup

Use the Windows PC as the only Feishu receiver. Its local Orca bot sends
work to ChatGPT Dot by default. Dot can use the Windows PC or a Mac you
select. Worker status and direct prompts stay with the Windows bot.

Choose collaboration separately from bootstrap and the `desktop` bundle.
Run the commands from the checkout as the signed-in user. Neither command
changes the saved deployment profile or starts a second receiver.

Both installers prepare the [Ego Lite launcher, settings and agent skill](EGO_LITE.md)
after Feishu. Git fetches the pinned skill. The launcher needs Python 3.
Add the GUI option below to install a missing browser or reuse an existing
one. The option also works with `plan` and `status`. Only `install` can
change browser files. Complete onboarding and choose any imports in the app yourself.

## Windows x64

Use Windows PowerShell 5.1. Preview the order or install missing parts.

```powershell
.\deployment\collaboration.ps1 -Action plan
.\deployment\collaboration.ps1 -Action install
```

To include the browser, run the following command instead. Windows may
ask for administrator approval for the Citro Labs installer.

```powershell
.\deployment\collaboration.ps1 -Action install -WithEgoLite
```

On a configured PC, `install` checks the existing setup and fills gaps.
Keep the current Magpie gateway running. On a new PC, follow any `Pending`
message, finish the corresponding step below and run `install` again.

| Order | Application | What Windows checks |
| --- | --- | --- |
| 1 | [Magpie GUI](https://github.com/yetone/magpie-releases/releases/tag/v0.1.7905) | The x64 desktop executable under `%LOCALAPPDATA%\Programs\magpie` and a per-user Start Menu shortcut. The pinned SHA-256 comes from the publisher's signed manifest. This release has no Windows Authenticode signature. |
| 2 | [Orca](ORCA.md#native-windows-x86_64-gui) | The managed installation, matching desktop and bundled CLI. An existing installation without a receipt needs review. |
| 3 | [ChatGPT Desktop](https://apps.microsoft.com/detail/9plm9xgg6vks) | The [new desktop app](https://help.openai.com/en/articles/20001276-moving-to-the-new-chatgpt-desktop-app), Store ID `9PLM9XGG6VKS`, package `OpenAI.Codex`. |
| 4 | Feishu | The signed x64 application under `%LOCALAPPDATA%\Feishu`. WinGet package `ByteDance.Feishu` supplies a missing copy. |

Install Windows App Installer if WinGet is missing. Review any Store or
installer agreements on this computer. The command leaves Windows startup,
running apps, credentials and sessions under your control.

After the GUIs, setup reuses OpenCode, Node and the managed Codex app
server. On a new host it runs the [OpenCode starter](NEW_HOST_SETUP.md#start-with-one-client)
and the Windows `-Starter dot-mail` package step as needed. The latter
provides Gmail access through the Codex app server. It selects no Codex
agent, installs no public Codex launcher and makes no model request.
The setup and mail helper probe the shared Node executable first. If it
is missing or incompatible, they use the starter runtime. Only the selected
runtime receives the task.

## First Windows setup

1. **Magpie.** Use one gateway on `127.0.0.1:3425`. On a new PC open
   Magpie from Start, sign in to MiniMax China and enable `DeepSeek-Flash`.
   If the CLI already serves this port, leave it running. To switch later,
   finish active work and stop the CLI through its existing owner before
   opening the GUI. Run `install` again. The [OpenCode plugin](../deployment/orca/orca-minimax.js)
   selects **MiniMax via Magpie / DeepSeek V4.1 Flash 1214** at **Max**
   for new structured Orca chats. Standalone OpenCode keeps its defaults.
2. **Orca.** [Create or confirm Feishu Dispatch](ORCA.md#prepare-the-windows-bot)
   in local Orca. Set **Only you** and **Ask for approval**. Use the
   default `~/.orca/bots/feishu-dispatch` folder. Rerun `install` to add
   the [bot permissions](../deployment/orca/feishu-dispatch.opencode.jsonc),
   [routing instructions](../deployment/collaboration/dispatch.md) and
   [`/dot` draft command](ORCA.md#draft-a-message-for-chatgpt-dot).
   Refresh Orca's agent list if needed. If it cannot find OpenCode, set
   its custom command under **Settings → Agents** to the full path of
   `~/.local/bin/opencode.cmd`. Select OpenCode, the MiniMax model and
   Max in the bot and its chat before the first message.
3. **Feishu.** [Pair one app](ORCA.md#pair-one-existing-feishu-app)
   directly in Orca after confirming there is no other receiver. Keep it
   out of groups. **Only you** checks the sender, so even your own group
   mention could trigger work. Send one harmless private DM, then
   [identify its OpenCode session](ORCA.md#bind-the-owner-conversation).
   Use the `ses_` identifier for that DM. Never paste an app secret into a
   shell or commit one to the repo.
4. **ChatGPT.** [Connect the Windows computer to Dot](ORCA.md#send-a-task-to-dot-on-windows).
   Note its exact name and your Dot's email. Connect Gmail for the ChatGPT
   account in Codex. The first bind checks the Gmail profile without sending
   mail. Dot tasks travel through that mailbox.
5. **Bind once.** Have the Windows OpenSSH client and your reviewed
   loopback SSH route to Herdr ready. Return to the checkout and run the
   interactive command. Confirm the private pairing, then enter the DM
   session ID, `user@127.0.0.1`, forwarded port, Dot address and Windows
   computer name when asked. Leave the Mac name blank until it is connected.

```powershell
.\deployment\collaboration.ps1 -Action bind
.\deployment\collaboration.ps1 -Action status
```

First bind sets the model for **Feishu Dispatch**. It installs the
[owner tools](ORCA.md#bind-the-owner-conversation) and keeps the session
fingerprint, SSH route, mail binding and receipts on this PC. Keep those
files private. Preserve receipts across updates to prevent repeated sends.
For an existing bot, `install` leaves personal Soul content intact. If a
local configuration differs, review the indicated file before continuing.

An older `owner-dispatch.js` may only know the shared Pixi Node path.
Setup keeps that version while the shared Node works. If setup flags
the plugin after switching to the starter runtime, review the file and
back up the bot's `.opencode` directory locally. Run only the
[`bind-dot-mail.ps1` step](ORCA.md#send-a-task-to-dot-on-windows) with
the same Dot address and Windows computer name. It can upgrade a known
plugin while preserving existing receipts and Mac selection. A locally
modified plugin needs manual review. Run `-Action status` again.

## Apple silicon Mac

The Mac is a Dot target. Keep the Feishu listener and mail binding on
Windows. Use [Homebrew](https://brew.sh/) for missing casks and have `jq`
available for the gateway check.

```bash
bash deployment/collaboration.sh plan
bash deployment/collaboration.sh install
bash deployment/collaboration.sh status
```

To include the browser, use `bash deployment/collaboration.sh install --with-ego-lite`.
Intel Macs can use the [standalone Ego Lite area](EGO_LITE.md#prepare-the-launcher-and-skill).

The Mac command checks or installs [Magpie](https://formulae.brew.sh/cask/magpie),
[Orca](ORCA.md#headless-linux-x86_64-and-apple-silicon-macos),
[ChatGPT](https://formulae.brew.sh/cask/chatgpt) and
[Feishu](https://formulae.brew.sh/cask/feishu) in that order. It checks
app signatures, arm64 support and Orca's bundled CLI, then prepares OpenCode.
If Feishu is installed as `Lark.app`, setup checks its bundle ID, signature
and executable before reusing it. Keep the existing app name.
Open the apps yourself. Follow the printed launch path for a managed Orca
app. Use one Magpie gateway on `127.0.0.1:3425` with the same model.
Run `install` again once the gateway is up. The command checks the
[listening address](https://lsof.readthedocs.io/en/latest/manpage/) before
adding the Orca plugin.

Connect the Mac in Dot's **Computers**. On **Windows**, run `-Action bind`
again and enter the Mac's exact name. This keeps the existing Windows
target and owner. An unbound Mac request stops. It never moves to Windows.

## Check and use the route

`plan` works offline. `status` checks local prerequisites without installing,
binding, sending a message or contacting Herdr. Exit `0` means the requested
checks passed. Exit `2` means a step is pending. Exit `1` means the command
stopped on a missing or incompatible component or another error.

On Windows, `status` checks local Orca, the model catalog, one Feishu or
Lark link on the bot, OpenSSH Client and the installed bindings.
Check **Only you**, **Ask for approval**, the
chat's selected model and sign-ins in the apps. To verify delivery, follow
the [private DM check](ORCA.md#pair-one-existing-feishu-app) and compare a
read-only Dot result with the selected computer.

By default, `status` checks the Ego Lite support files. With the GUI
option it also checks the installed app and bundled `ego-browser`.
For a development task, name Ego Lite, the computer and the project URL.
For example, send `mac Use Ego Lite to check the navigation at http://localhost:3000`
only when the project runs on that Mac. The selected computer needs its
own browser and access. The Windows dispatcher keeps its current permissions.

| Private message | Result |
| --- | --- |
| `send dot windows Check local Orca status` | Ask Dot to use the Windows computer. Windows is also the default for ordinary work. |
| `mac Review the project README` | Use only the connected Mac. |
| `Which Orca workers are idle?` | List local workers without sending a task to Dot. |
| `Summarize running T9K agents` | Get a fresh Herdr session report through the Windows SSH route. |
| `prompt orca "Repo tests" Summarize the failing test` | Send one prompt to that named idle worker. |
| `send dot fallback orca my-branch Run the tests` | Allow only that idle worker after Dot confirms it took no action. |

For slow mail, use `dot status <receipt>`. Timeouts and pending approvals
never authorize a second dispatch. `/dot` only drafts. Windows approvals
still cover ordinary shell commands and file edits. See the
[dispatch examples](ORCA.md#dispatch-without-feishu-buttons) for worker
targets, safeguards and receipt handling.

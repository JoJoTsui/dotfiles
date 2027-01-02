# Private Dot Inbox reminders

The Mac reads `~/Dot/Inbox.md`. Windows delivers only signed notifications
to the paired **Feishu Dispatch** owner. The existing Dot Inbox task keeps
filing notes. Scheduling runs under the two signed-in operating system
accounts, independently of the chat model. This is optional and outside
the bootstrap. Enable it only with the owner's permission.

## What arrives

| China time (UTC+8) | Private Feishu message |
| --- | --- |
| 09:00 daily | Open to-dos by deadline, current and upcoming notices, then recent ideas. Each section shows its count and up to five short entries. |
| To-do due time | One alert per dated, unchecked to-do. |
| 24 hours before a notice | One heads-up. A notice added inside that window alerts on the next check before the event. |

Give each entry its own bullet under `## To-dos`, `## Notices` or
`## Ideas`. Use one date and time per entry. For example, send
“I need to return the books by 2027-03-05 14:30” or
“会议改到明天下午三点” to the paired bot. Date-only items use 09:00.
Relative dates use the first day the Mac sees the line. A missing year
means the next occurrence. Undated or unrecognized items stay in the
summary. Use explicit dates for important deadlines. Ideas never alert.
Mark a to-do `[x]` or move it to `## Completed` to stop future reminders.
Editing the wording creates a new entry for reminder purposes.

Keep both accounts signed in, Tailscale and Taildrop available, and Orca
running on Conundrum. The Mac checks every 30 seconds and Windows checks
every 10 seconds. Delivery can take longer if the machines sleep or lose
connectivity. The summary catches up until local midnight. A missed
to-do alert can catch up within 24 hours. Older overdue items appear
in the summary. A notice alert expires at the event time.

The Mac sends only the rendered message via same-owner Taildrop. The
temporary Windows file contains the notification as plain text. The
receiver verifies its signature and expiration, reserves its ID, and
pipes its text to the fixed `outbound.mjs feishu` command. It removes
the authenticated file after queuing or expiry. The receiver never
executes downloaded instructions. No port is opened. Keep confidential
content out of the inbox. The filters omit common private markers,
credential keywords, links, mentions and markup, but cannot recognize
every sensitive note. Do not resend an uncertain post. Check the
private chat and local receipt first.

## Installation and checks

1. Verify `node --test tests/test_inbox_*.mjs` in the trusted checkout.
   Confirm that Taildrop from the Mac reaches the Windows account's
   Downloads directory, and that the paired owner receives a manual Orca
   notice. Use this only for one Mac and one Windows receiver.
2. On the Mac create an empty private folder with mode 0700 under
   `~/Library/Application Support/Dot Inbox`. Copy the three
   `deployment/orca/inbox-*.mjs` modules into it. Run
   `node "$HOME/Library/Application Support/Dot Inbox/inbox-remind.mjs" --initialize conundrum`
   once. Keep `signing.pem` and `state.json` on the Mac. Never overwrite
   those files on an upgrade. The Mac uses `/usr/local/bin/tailscale`.
3. Install only the public `sender.pem`, `inbox-receive.mjs` and
   `outbound.mjs` under the Windows account's
   `%LOCALAPPDATA%\Dot Inbox Feishu`. Compare hashes out of band. Use
   the trusted source for both modules. Run the Windows receiver tests
   in an isolated staging directory. Preserve the receipts directory.
4. In Task Scheduler register **Dot Inbox Feishu** at this user's sign-in.
   Run the managed Node executable with the absolute quoted receiver
   path and `--watch`, with limited privileges, one instance, automatic
   restart on failure and no run duration limit. Start it once.
5. Register a per-user LaunchAgent `local.dot-inbox.feishu` with
   `RunAtLoad`, `StartInterval` of 30, and separate absolute arguments
   for the managed Node executable and installed `inbox-remind.mjs`.
   The first run after 09:00 sends the day's summary immediately.
6. Check `launchctl print gui/$(id -u)/local.dot-inbox.feishu` for exit
   code 0 and `Get-ScheduledTask -TaskName 'Dot Inbox Feishu'` for
   Running. The Mac records hashes and dates. Windows stores only status
   and time in `receipts`. A queued result needs an independent Feishu
   history check. An unknown or interrupted post is reserved against
   replay. A confirmed unavailable receiver can retry before expiry.

To pause delivery, unload the Mac job using
`launchctl bootout gui/$(id -u)/local.dot-inbox.feishu` and move its
plist outside `~/Library/LaunchAgents` before the next sign-in. Stop
and disable **Dot Inbox Feishu** in Windows Task Scheduler. Keep state
and receipts if you plan to resume. This leaves ordinary filing intact.

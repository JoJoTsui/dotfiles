# 07: Give Claude Code its advisor through Magpie

**What to build:** Claude Code runs the catalog's supervisor route as its own
advisor, written by the CLI that already owns the file, verified against the
client's settings, and reported by `status`.

**Blocked by:** 01: Declare the supervision catalog.

**Status:** done

- [x] The advisor is written only through `magpie claude advisor <group>`, which validates the route against the gateway before it writes and records `advisorModel` beside `CLAUDE_CODE_ENABLE_EXPERIMENTAL_ADVISOR_TOOL` in `~/.claude/settings.json`.
- [x] The deployment reads `advisorModel` back and fails the apply when the route did not take, so a CLI that accepts the command and writes nothing cannot pass silently.
- [x] Magpie's context suffix is not a change: the live value is compared after one trailing bracket group (`[1m]`, `[200k]`) is stripped, and a device already on the route writes nothing and keeps its modification time.
- [x] The step is gated by the catalog row, the enabled `claude` wiring row, and the bootstrap selection; a parked row or an excluded selection writes nothing, records `selection|claude|excluded`, and reports `gated`.
- [x] The pre-change `~/.claude/settings.json` reaches the Magpie backup, which already carries it at 0600.
- [x] `status` reports `supervision|claude|group/conductor|group/advisor|native-advisor|on`, `drift (<live route>)`, `unreadable`, or `gated`.
- [x] The repository still owns every other Claude Code value: the apply issues no other `claude` command, and the existing client-settings merge keeps its keys.
- [x] Rollback is `magpie claude advisor default`, recorded in `docs/MAGPIE.md`.

## Comments

The evidence for the mechanism, gathered on the installed CLI and a synthetic
home so no device file was touched:

```text
$ magpie claude --help          # fields: …, advisor, …
$ magpie claude advisor
Claude Code advisor model default
$ HOME=/tmp/sim magpie claude advisor group/advisor
magpie: magpie has no routing group group/advisor     # the group was not served yet
$ HOME=/tmp/sim magpie claude advisor group/workhorse
✓ Claude Code advisor model group/workhorse[1m]
```

Setting the field adds `advisorModel` and the advisor tool flag to
`~/.claude/settings.json`; `default` removes both. The route is validated
against the gateway's live model list, so the step must run after the groups
exist — the same ordering constraint MiniMax Code's advisor has.

---
status: accepted
---

# Record permission prompts on the device

MiniMax Code asks for approval constantly in Auto mode: its allow list holds
exact command strings, and a hook cannot override the Auto classifier's asks.
The decisions the operator makes on those prompts are not kept anywhere, so the
same command is asked again in the next session and nothing exists to learn
from.

A managed client hook records every permission prompt and its outcome into a
device-owned append-only history under the device state directory, matched by
`tool_use_id`. A `PostToolUse` with the same id records an approval at once;
at the end of a turn the remaining prompts are resolved against the client's own
tool-call record, which is the authority for whether a call ran, was denied, or
failed. The history keeps redacted subjects and the client's reason for asking;
a request that still looks like a credential is not recorded.

Hook-only correlation would have marked every call whose `PostToolUse` never
arrived as denied, including calls that ran and failed, and it would have needed
a `PreToolUse` hook on every tool call. Reading the client's database couples
the recorder to a private schema, so a schema change degrades the outcome to
unresolved instead of failing. The operator chose to keep the history without
rotation; it stays on the device with owner-only permissions and is never
synced.

Amended on 2026-12-06 by [ADR 0021](0021-match-permission-prompts-that-carry-no-tool-call-id.md):
the ordinary permission prompt carries no `tool_use_id`, so a prompt without
one is matched by session, turn, tool name and input digest.

The recorder never writes to standard output, never answers a prompt, and
always exits 0. A hook that exits 2 on `PreToolUse` denies the tool call, and a
recorder that could deny a call could stop every session on the device.

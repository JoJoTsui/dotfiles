---
status: accepted
---

# Match permission prompts that carry no tool-call id

ADR 0019 records that each permission prompt is matched to its outcome by the
client's own `tool_use_id`. The installed client does not send that id: its
ordinary `PermissionRequest` hook payload carries `tool_name` and
`tool_input` and nothing else about the call, so a recorder that requires the
id records no ordinary prompt at all. This decision amends 0019 for prompts
that carry no id.

A prompt without an id is keyed by its session, turn, tool name and the
canonical digest of its input. The client's database holds the same digest on
the tool call's recorded arguments and the same turn on the row, so the key
identifies the call whenever the turn holds exactly one call with it. An
approval is recorded as soon as `PostToolUse` arrives only when that
attribution is unambiguous; otherwise the prompt waits for the end of the turn,
where the database decides.

Identical parallel calls cannot be told apart from the prompt alone. When the
turn holds several calls with the same key and they disagree, the recorder
writes `unresolved` with `match` `ambiguous` instead of guessing, because a
denial recorded as an approval would teach a later rule generator the wrong
thing. When they agree, the shared outcome is recorded. A prompt that does
carry an id, which a plugin-hook permission request does, is matched only by
that id.

The client's own record stays the authority for whether a call ran, was
refused, or failed; the recorder reads it and never answers a prompt.

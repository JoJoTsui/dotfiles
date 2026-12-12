# MiniMax Code permission history

The managed MiniMax Code hook records permission requests and tool-call
outcomes for later review. It works outside Herdr. The recorder never answers
a prompt, emits a hook response, or runs on `PreToolUse`.

## Device state

History lives under `${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/mcode-permissions/`.
`history.jsonl` contains request and outcome records. `pending/` holds unresolved
requests by session. Keep both on the device, outside sync and version control.
The recorder creates its state with owner-only permissions and has no rotation.

## Interpreting records

A request needs a nonempty string `session_id`. Ordinary client requests can
omit `tool_use_id`. Exact tool-call IDs take precedence over input digests.
Where the available evidence cannot resolve an outcome, the recorder reports
`unresolved`. Use the client record to investigate tool failures.

The recorder reads the client SQLite state to resolve tool-call outcomes.
[The recorder](../dot_local/bin/executable_mcode-permission-record) defines the
record schema, attribution rules, and status mapping.
[The fixtures](../tests/test_mcode_permissions.py) exercise exact, ambiguous,
and unavailable client records.

## Secret policy

The recorder redacts recognized credentials in subjects, reasons, and offered
rules. It skips requests with subjects that still match its credential patterns.
Records also contain working directories and session metadata. Treat the
history as private when inspecting or exporting it.

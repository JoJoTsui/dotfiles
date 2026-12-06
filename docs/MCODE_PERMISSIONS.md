# MiniMax Code permission history

MiniMax Code asks for approval constantly in Auto mode, and its allow list
holds exact command strings. The managed `~/.local/bin/mcode-permission-record`
client hook records every permission prompt and the outcome of its tool call,
so an approval or a denial survives the session and a later rule generator has
labelled data to work from. It runs outside a Herdr pane too.

The recorder never answers a prompt. It writes nothing to standard output and
exits 0 on every path, including malformed input, an unwritable state directory,
and an internal error. A hook that exits 2 on `PreToolUse` denies the tool call,
so the recorder never subscribes to that event and its exit status can never
stop an agent.

## Registration and state

The managed hooks file `~/.minimax/hooks.json` registers the recorder beside the
Herdr reporter for `PermissionRequest`, `PostToolUse`, `Stop`, and `SessionEnd`,
with a five-second timeout. It is never registered for `PreToolUse`.

The client's ordinary `PermissionRequest` payload carries `hook_event_name`,
`session_id`, `turn_id`, `cwd`, `model`, `permission_mode`, `tool_name`, and
`tool_input`, with optional `agent_id` and `agent_type`. It carries no
`tool_use_id`, no `reason`, and no `permission_rule_contents`; only a
plugin-hook request adds `tool_use_id` and `reason`. Every one of those fields
is optional to the recorder.

The history is device state. It lives under
`$XDG_STATE_HOME/dotfiles/mcode-permissions/` (by default
`~/.local/state/dotfiles/mcode-permissions/`) with owner-only permissions, is
never synced, and is never rotated:

- `history.jsonl` is append-only JSON lines, one record per prompt and one per
  outcome.
- `pending/` holds one index per session with the prompts that have no outcome
  yet. The index is replaced atomically under a lock while the session is open
  and removed when it is empty, so a crash does not lose an unresolved prompt.
  It keeps each prompt time in milliseconds.

A prompt's pending entry is written before its history record, and a failed
history append removes that pending entry again, so a recorded request always
has a pending entry.

The recorder writes nothing outside that directory and never writes the
client's own state. It reads only its standard-input payload and, to resolve an
outcome, the client's `v2/sqlite/runtime-state.sqlite` read-only with a short
busy timeout. The client data directory is `MINIMAX_DATA_DIR` when set,
otherwise `~/.minimax`.

## Records

A `request` record carries `kind`, `at`, `session_id`, `turn_id`, `cwd`,
`model`, `permission_mode`, `tool_name`, `subject`, `subject_kind`, and
`input_sha256`, plus `agent_id`/`agent_type` for a subagent prompt, `reason`/
`rule_contents` when the client sends them, and `tool_use_id` when the client
sent one. An ordinary request has no `tool_use_id` field.

The subject is the string the client's rule matcher compares, in the client's
own order: `command`, then `path`, `filePath` or `file_path`, then `pattern`,
then a URL's host, then the bash `cmd` field, and finally the canonical JSON of
the tool input. `input_sha256` is the SHA-256 of that canonical JSON, so the
same input is recognizable even when the stored subject was redacted.

An `outcome` record carries `kind`, `at`, `session_id`, `tool_use_id`
(`null` when no id is known), `outcome` (`approved`, `denied`, `failed`, or
`unresolved`), `source` (`post_tool_use`, `runtime_db`, or `none`), and `match`
(`tool_use_id`, `input_digest`, or `ambiguous`), with `tool_call_status` when a
client row answered the question.

## Matching and the client record

A prompt that carries `tool_use_id` is matched only by that id; it is never a
candidate for digest matching. A prompt without one is keyed by its session,
turn, tool name, and `input_sha256`, and keeps its prompt time; repeated
prompts with the same key stay distinct.

A `PostToolUse` whose `tool_use_id` matches a pending prompt writes an
`approved` outcome at once with source `post_tool_use`, `match` `tool_use_id`,
and removes that pending entry.

A `PostToolUse` with no exact match binds only when the attribution is
unambiguous: exactly one id-less pending prompt has the key, the client
database holds exactly one candidate call for that prompt, and that call is
the one the event names. It then writes `approved` with source
`post_tool_use`, `match` `input_digest`, and the real `tool_use_id`, and removes
the entry. In every other case, including two identical pending prompts,
several database calls with the key, or a missing or unreadable database, it
binds nothing and writes nothing; the prompts stay pending for the turn-end
resolution.

At `Stop` and `SessionEnd` every remaining pending prompt of that session is
resolved against the client's own tool-call record, which is the authority for
whether the call ran or was refused.

The client keeps its message rows in `local_runtime_message_rows`: each row has
`session_id`, `turn_id`, `created_at_ms`, and a `data_json` string whose
`tool_calls` array holds objects with `tool_call_id`, `tool_call_status`,
`tool_call_args`, `tool_call_result_data`, and `tool_name`. The row is written
when the model emits the call, which is before the permission prompt, so the
recorder scans that session's rows in a bounded window around the prompt (ten
minutes before through one minute after), newest first and capped at 500 rows.

A pending prompt with a `tool_use_id` takes the first row whose tool call
carries it. For a pending prompt without one, the candidates are the tool calls
of that session in the window whose `tool_name` is the prompt's and whose
parsed `tool_call_args` has the prompt's canonical digest. When the prompt's
turn holds any candidate, only that turn's candidates are used; otherwise the
whole window is used.

No candidate writes `unresolved` with source `none` and `match`
`input_digest`. Exactly one candidate writes that call's status mapping with
source `runtime_db`, `match` `input_digest`, and the call's id. Several
candidates that agree on the outcome write that shared outcome with source
`runtime_db`, `match` `input_digest`, and a `null` id; when they also share a
status, that status is recorded. Several candidates that disagree write
`unresolved` with source `runtime_db` and `match` `ambiguous`. A prompt whose
input changed between the prompt and the call has no candidate and stays
`unresolved` rather than binding to another call. The denial text is read from
`tool_call_result_data`, which may be a JSON string with `content[].text`.

| Client tool call | Outcome | Source |
| --- | --- | --- |
| status 2 | `approved` | `runtime_db` |
| status 3, result reports a permission denial | `denied` | `runtime_db` |
| status 3, any other result | `failed` | `runtime_db` |
| status 1 or 4 (in flight) | `unresolved` | `runtime_db` |
| no matching call | `unresolved` | `none` |
| several candidates, different outcomes | `unresolved` (`ambiguous`) | `runtime_db` |

A missing database file, a locked database, a changed schema, a corrupt file,
or any query error degrades to `unresolved` with source `none`; a client update
cannot break the agents.

## Secret policy

The stored subject is redacted for credential-shaped values: assignments and
options whose name has a credential segment (`key`, `token`, `secret`,
`password`, `credential`, `auth`, and their common compound forms) and whose
value looks like a value rather than a code expression; URL userinfo;
`Authorization` and `Bearer` values; PEM blocks; known token prefixes; a long
hex token; and a long high-entropy token that is neither path-like (no `/`) nor
a filename (no extension shape) and mixes letters with digits. Ordinary long
paths, multi-line scripts, and JSON argument arrays are stored unchanged. The
client's reason and offered rule contents are redacted the same way.

A subject that still matches a credential pattern after redaction is not
recorded at all, and neither is its pending entry. A missing record is safer
than a leaked command.

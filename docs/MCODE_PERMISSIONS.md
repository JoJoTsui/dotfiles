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

The history is device state. It lives under
`$XDG_STATE_HOME/dotfiles/mcode-permissions/` (by default
`~/.local/state/dotfiles/mcode-permissions/`) with owner-only permissions, is
never synced, and is never rotated:

- `history.jsonl` is append-only JSON lines, one record per prompt and one per
  outcome.
- `pending/` holds one index per session with the prompts that have no outcome
  yet. The index is replaced atomically under a lock while the session is open
  and removed when it is empty, so a crash does not lose an unresolved prompt.

The recorder writes nothing outside that directory and never writes the
client's own state. It reads only its standard-input payload and, to resolve an
outcome, the client's `v2/sqlite/runtime-state.sqlite` read-only with a short
busy timeout. The client data directory is `MINIMAX_DATA_DIR` when set,
otherwise `~/.minimax`.

## Records

A `request` record carries `kind`, `at`, `session_id`, `turn_id`, `cwd`,
`model`, `permission_mode`, `tool_name`, `tool_use_id`, `subject`,
`subject_kind`, and `input_sha256`, plus `agent_id`/`agent_type` for a subagent
prompt and `reason`/`rule_contents` when the client sends them.

The subject is the string the client's rule matcher compares, in the client's
own order: `command`, then `path`, `filePath` or `file_path`, then `pattern`,
then a URL's host, then the bash `cmd` field, and finally the canonical JSON of
the tool input. `input_sha256` is the SHA-256 of that canonical JSON, so the
same input is recognizable even when the stored subject was redacted.

An `outcome` record carries `kind`, `at`, `session_id`, `tool_use_id`,
`outcome` (`approved`, `denied`, `failed`, or `unresolved`), and `source`
(`post_tool_use`, `runtime_db`, or `none`), with `tool_call_status` when a
client row answered the question.

## Matching and the client record

A `PostToolUse` whose `tool_use_id` is pending writes an `approved` outcome at
once with source `post_tool_use` and removes that pending entry. A
`PostToolUse` for an id that is not pending writes nothing.

At `Stop` and `SessionEnd` every remaining pending prompt of that session is
resolved against the client's own tool-call record, which is the authority for
whether the call ran or was refused:

| Client record | Outcome | Source |
| --- | --- | --- |
| status 2 | `approved` | `runtime_db` |
| status 3, result reports a permission denial | `denied` | `runtime_db` |
| status 3, any other result | `failed` | `runtime_db` |
| no row for the call | `unresolved` | `none` |

The lookup is bounded to that session's rows created at or after the prompt, so
a parallel or older call can never supply another prompt's outcome. A missing
database file, a locked database, a changed schema, a corrupt file, or any
query error degrades to `unresolved` with source `none`; a client update cannot
break the agents.

## Secret policy

The stored subject is redacted for credential-shaped values: assignments whose
name contains `key`, `token`, `secret`, `password`, `credential`, or `auth`;
option values for token- and password-style flags; URL userinfo; `Authorization`
and `Bearer` values; PEM blocks; and long high-entropy tokens. The client's
reason and offered rule contents are redacted the same way.

A subject that still matches a credential pattern after redaction is not
recorded at all, and neither is its pending entry. A missing record is safer
than a leaked command.

# MiniMax Code permission history

**Status:** ready-for-agent

## Problem Statement

MiniMax Code asks for approval constantly in Auto mode. Its allow list holds
exact command strings, so every variation of a command is asked again, and a
hook cannot override the Auto classifier's asks. The decisions the operator
makes on those prompts are not kept anywhere: a one-time approval or a denial
vanishes with the session, the next session asks the same thing, and nothing
exists to learn from. The operator wants agents to keep working while they
sleep, and a pending prompt stops them.

## Solution

A managed client hook records every permission prompt and its outcome into a
device-owned, append-only permission history. Each prompt is matched to its
outcome by the client's own `tool_use_id`, and the client's tool-call record
is the authority for the final status. The history is the labelled data a later
rule generator needs. The recorder never answers a prompt and can never deny a
tool call.

## User Stories

1. As the device owner, I want each permission prompt recorded with the tool and the subject it asked about, so that I can see what the agents asked for.
2. As the device owner, I want each prompt's outcome recorded as approved, denied, failed, or unresolved, so that approvals and denials are both preserved.
3. As the device owner, I want each prompt matched to the outcome of the tool call it asked about, so that parallel tool calls never receive each other's outcome.
4. As the device owner, I want an approval recorded as soon as the tool finishes, so that the history stays current during a long turn.
5. As the device owner, I want every still-pending prompt of a turn resolved against the client's own tool-call record when the turn ends, so that a denial or a failure is told apart from a tool that never ran.
6. As the device owner, I want a prompt whose tool call the client never recorded to stay unresolved, so that a missing record is never mistaken for a decision.
7. As the device owner, I want the subject redacted and a request that still looks like a credential not recorded at all, so that the history cannot leak secrets.
8. As the device owner, I want the client's reason for asking and the rule contents it offered recorded whenever the client sends them, so that I can tell an ordinary "no rule matched" prompt from a safety prompt.
9. As the device owner, I want subagent prompts recorded with their agent id and type, so that I can see which agent asked.
10. As the device owner, I want the permission mode, model, session, turn, and working directory recorded, so that I can tell an Auto prompt from an Ask prompt and group prompts by project.
11. As the device owner, I want the history to live in device state with owner-only permissions and never be synced, so that it stays on this device.
12. As the device owner, I want the history never rotated, so that no decision is lost.
13. As the device owner, I want the recorder to be incapable of denying a tool call, so that a bug in it can never stop an agent.
14. As the device owner, I want the recorder to work with the sanitized hook environment, so that it does not depend on variables the client does not pass.
15. As the device owner, I want the recorder to degrade to unresolved when the client database is missing, locked, or has changed shape, so that a client update cannot break my agents.
16. As the device owner, I want the recorder registered through the same managed hook file as the Herdr reporter, so that one apply keeps both in place.
17. As the device owner, I want the recorder to run outside a Herdr pane too, so that a session started anywhere is recorded.
18. As the device owner, I want the recorder's pending state to survive a crash, so that an unresolved prompt is not lost.
19. As the device owner, I want the history to be plain JSON lines, so that I can read it and later tools can join it without a database.
20. As the device owner, I want the recorder to finish quickly and write nothing to standard output, so that it adds no delay and no context to a turn.
21. As the device owner, I want a prompt recorded even when the client does not tell the hook the tool call's id, so that an ordinary permission prompt is never lost.

## Implementation Decisions

- One managed client hook script runs for `PermissionRequest`, `PostToolUse`, `Stop`, and `SessionEnd`. It is registered in the repository's MiniMax Code hook template beside the Herdr reporter's groups, and its command is the managed script of the home.
- The hook writes nothing to standard output and exits 0 on every path, including malformed input, an unwritable state directory, and any internal exception. This is an invariant with its own tests.
- State lives in the device state directory's `mcode-permissions` folder: an append-only `history.jsonl` and a per-session pending index under `pending/`, both with owner-only permissions. There is no rotation.
- History records are JSON lines with a `kind` of `request` or `outcome`:
  - `request`: `at`, `session_id`, `turn_id`, `cwd`, `model`, `permission_mode`, `tool_name`, optional `tool_use_id`, optional `agent_id` and `agent_type`, optional `reason` and `rule_contents`, `subject`, `subject_kind`, and `input_sha256`.
  - `outcome`: `at`, `session_id`, `tool_use_id` (the real id when one is known, otherwise `null`), `outcome` (`approved`, `denied`, `failed`, or `unresolved`), `source` (`post_tool_use`, `runtime_db`, or `none`), `match` (`tool_use_id` or `input_digest`), and an optional `tool_call_status`.
- The subject is the string the client's rule matcher compares: `command`, else `path`, `filePath`, `file_path`, `pattern`, else the URL host, else the bash `cmd` field, else the canonical JSON of the input. `input_sha256` is the SHA-256 of the canonical JSON of `tool_input`.
- Secret policy: the subject is redacted for credential patterns — assignments whose name contains key, token, secret, password, credential, or auth; option values for token- and password-style flags; URLs with embedded credentials; Authorization and Bearer values; PEM blocks; and long high-entropy tokens that are not path-like. A subject that still matches after redaction is not recorded at all. The client's `reason` and `rule_contents` go through the same redaction and are dropped when they still look like a credential, because the reason can embed the subject. Ordinary long paths, multi-line scripts, and JSON argument arrays must survive redaction unchanged.
- The client's ordinary `PermissionRequest` payload carries `hook_event_name`, `session_id`, `turn_id`, `cwd`, `model`, `permission_mode`, `tool_name`, `tool_input` and optional `agent_id` and `agent_type`. It carries no `tool_use_id`, no `reason` and no `permission_rule_contents`; a plugin-hook permission request does carry `tool_use_id` and `reason`. Every one of those fields is optional to the recorder.
- Matching: a prompt that carries `tool_use_id` is keyed by it. A prompt without one is keyed by its session, turn, tool name and `input_sha256`, and keeps its prompt time. A `PostToolUse` whose `tool_use_id` matches a pending prompt writes an `approved` outcome with source `post_tool_use` and removes the entry; a `PostToolUse` with no exact match binds the oldest pending prompt of the same session, tool name and input digest, records `approved` with the real `tool_use_id` and `match` `input_digest`, and removes the entry. A `PostToolUse` that matches nothing writes nothing. At `Stop` and `SessionEnd` every remaining pending entry of that session is resolved against the client database and removed.
- Client database resolution: the client's `v2/sqlite/runtime-state.sqlite` is opened read-only with a short busy timeout. The client's message rows are `local_runtime_message_rows`, whose `data_json` carries a `tool_calls` array with `tool_name`, `tool_call_id`, `tool_call_status`, `tool_call_args` and `tool_call_result_data`; the row also carries `turn_id`. The tool-call row is written when the model emits the call, which is before the permission prompt, so the lookup scans that session's rows in a bounded window around the prompt, newest first. A prompt with a `tool_use_id` takes the first row whose tool call carries it. A prompt without one takes the first row whose tool call has the prompt's `tool_name` and whose parsed `tool_call_args` canonical digest equals `input_sha256`, preferring a row whose `turn_id` equals the prompt's and accepting a match in the window when the turn does not. Status 2 maps to `approved`; status 3 whose `tool_call_result_data` text reports a permission denial maps to `denied`; status 3 otherwise maps to `failed`; an in-flight status or no row maps to `unresolved`. A missing file, a locked database, a changed schema, or any error yields `unresolved` with source `none`.
- The hook reads only its payload and the client database, and writes only inside its state directory. It never writes the client's own state and never answers a prompt.
- Ordering: a prompt's pending entry is written before its history record, and a failed history append removes the pending entry, so a recorded request always has a pending entry.
- Concurrency: history appends are single writes to an append-only descriptor; the pending index is updated under a lock and replaced atomically.
- The data directory is `MINIMAX_DATA_DIR` when set, otherwise the account home's `.minimax`.
- Python standard library only, with an absolute interpreter, like the Herdr reporter.

## Testing Decisions

- One seam: run the hook script as a subprocess with a JSON payload on standard input and an isolated state directory, then assert on the exit status, the empty standard output, and the history and pending files. This is the seam the Herdr reporter tests already use, extended to the new script; the hook template test gains the recorder's groups.
- A fixture client database with the client's table and tool-call rows covers every outcome mapping: approved, denied, failed, unresolved, a missing database, a changed schema, and a locked database.
- Tests assert external behaviour only: record contents, outcome matching across parallel calls, redaction and skipping, the never-deny invariant under malformed input and internal errors, and that nothing is written outside the state directory.
- The ordinary case in the tests is a `PermissionRequest` payload without `tool_use_id`, in the shape the client's own builder produces. The tests prove that such a prompt is recorded, that an approval is bound from `PostToolUse` by tool name and input digest, and that a denial, a failure and an unresolved prompt are resolved from the database by turn, tool name and argument digest. The exact-id case stays covered.
- Prior art: the Herdr reporter's hook tests for subprocess driving, and the Herdr agent tests for template assertions.

## Out of Scope

- The aggregator, the rule generator, and any writing to the client's permission rule store.
- Any answering of permission prompts.
- Rotation, pruning, export, or syncing of the history.
- Changes to the Herdr reporter or the Herdr theme.

## Further Notes

- The history is sensitive: redacted command strings, project paths, and model names. It stays on the device with owner-only permissions.
- Expected growth is roughly 0.4 KB per record; about 100 prompts a day is around 15 MB a year, and the operator chose no rotation.
- The client's permission matcher was verified separately: `cmd:*` is a token-boundary prefix with a veto on shell metacharacters, and a later rule generator must stay inside that contract.
- A hook that exits 2 on `PreToolUse` denies the tool call. The recorder never subscribes to `PreToolUse` and always exits 0.
- Verified against the installed client 0.8.3 and its live database: the ordinary `PermissionRequest` payload omits `tool_use_id`; the database row of the same call carries `turn_id`, `tool_name`, `tool_call_id`, `tool_call_status` and `tool_call_args` as a JSON string whose canonical digest equals the prompt's `input_sha256`.
- A prompt whose input changed between the prompt and the tool call, for example because a hook updated it, matches nothing and stays `unresolved`; it is never bound to another call.

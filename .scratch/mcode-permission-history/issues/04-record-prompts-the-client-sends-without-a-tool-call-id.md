# 04: Record prompts the client sends without a tool-call id

**What to build:** The recorder records an ordinary permission prompt, which the client sends without `tool_use_id`, and matches its outcome. An approval is bound from `PostToolUse` by session, tool name and input digest; a denial, a failure or an unresolved prompt is resolved from the client database by the same key, preferring the prompt's turn. A prompt that does carry `tool_use_id` keeps the exact-id path.

**Blocked by:** none; 02 and 03 are complete.

**Status:** ready-for-agent

- [ ] A `PermissionRequest` without `tool_use_id` writes a request record and a pending entry keyed by session, turn, tool name and input digest, and keeps the prompt time.
- [ ] A `PostToolUse` whose `tool_use_id` matches a pending prompt writes `approved` with source `post_tool_use` as before.
- [ ] A `PostToolUse` with no exact match binds the oldest pending prompt of the same session, tool name and input digest, records `approved` with source `post_tool_use`, `match` `input_digest` and the real `tool_use_id`, and removes the entry.
- [ ] A `PostToolUse` that matches no pending prompt writes nothing.
- [ ] At `Stop` and `SessionEnd` a pending prompt without an id is resolved from the database: rows of that session in the bounded window, newest first, whose tool call has the prompt's tool name and whose parsed `tool_call_args` canonical digest equals `input_sha256`, preferring a row whose `turn_id` equals the prompt's; status 2 is `approved`, status 3 with a denial text is `denied`, status 3 otherwise is `failed`, in-flight or no match is `unresolved`.
- [ ] Outcome records carry the tool-call id when one is known and `null` otherwise, and a `match` field of `tool_use_id` or `input_digest`.
- [ ] A prompt whose input changed between the prompt and the tool call stays `unresolved` and is never bound to another call.
- [ ] `reason` and `rule_contents` stay optional, and `docs/MCODE_PERMISSIONS.md` says the ordinary flow sends neither and no `tool_use_id`.
- [ ] Tests use the client's real payload shape, without `tool_use_id`, as the ordinary case, and keep the exact-id case, parallel calls and every outcome mapping.
- [ ] The never-deny invariant, the redaction policy and the existing tests still hold.

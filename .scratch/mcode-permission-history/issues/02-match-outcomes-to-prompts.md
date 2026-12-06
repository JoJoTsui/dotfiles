# 02: Match outcomes to prompts

**What to build:** Each recorded prompt receives its outcome, matched by `tool_use_id`. A `PostToolUse` with the same id records `approved` at once and clears the pending entry. When the turn ends, at `Stop` or `SessionEnd`, every remaining pending entry of that session is resolved against the client's own tool-call record: a completed call is `approved`, a failed call whose result reports a permission denial is `denied`, any other failed call is `failed`, and a call the client never recorded is `unresolved`. A missing, locked, or reshaped client database yields `unresolved` with source `none`. Parallel prompts never receive each other's outcome.

**Blocked by:** 01: Record permission prompts.

**Status:** ready-for-agent

- [ ] A `PostToolUse` with a pending `tool_use_id` appends one `outcome` record with `approved` and source `post_tool_use` and removes the pending entry; an id that is not pending appends nothing.
- [ ] `Stop` and `SessionEnd` resolve every remaining pending entry of that session and clear the pending index.
- [ ] The lookup reads the client's real message-row table and the tool calls inside its `data_json`, and maps a completed call to `approved`, a failed call whose `tool_call_result_data` reports a permission denial to `denied`, any other failed call to `failed`, and an in-flight or absent call to `unresolved`.
- [ ] A missing database file, a locked database, a changed schema, or any error yields `unresolved` with source `none`, and the hook still exits 0.
- [ ] Two prompts pending at once each receive only their own outcome.
- [ ] The database is opened read-only with a short busy timeout, and the lookup is bounded to a window of that session's rows around the prompt, newest first, because the tool-call row is written before the permission prompt.
- [ ] Tests use a fixture client database with the client's real table and row shape for every mapping and assert on the history and pending files.

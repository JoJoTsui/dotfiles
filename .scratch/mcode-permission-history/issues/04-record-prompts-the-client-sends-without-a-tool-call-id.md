# 04: Record prompts the client sends without a tool-call id

**What to build:** The recorder records an ordinary permission prompt, which the client sends without `tool_use_id`, and matches its outcome without ever attributing one call's outcome to another prompt. An approval is recorded as soon as `PostToolUse` arrives only when the attribution is unambiguous; otherwise the prompt waits for the end of the turn, where the client database decides. A prompt that does carry `tool_use_id` keeps the exact-id path.

**Blocked by:** none; 02 and 03 are complete.

**Status:** ready-for-agent

- [ ] A `PermissionRequest` without `tool_use_id` writes a request record and a pending entry keyed by session, turn, tool name and input digest, and keeps the prompt time.
- [ ] A `PostToolUse` whose `tool_use_id` matches a pending prompt writes `approved` with source `post_tool_use` and `match` `tool_use_id` as before.
- [ ] A `PostToolUse` with no exact match binds only when exactly one id-less pending prompt has the key, the database holds exactly one tool call with that key in the window, and that call is the one the event names; it then writes `approved` with source `post_tool_use`, `match` `input_digest` and the real `tool_use_id`, and removes the entry.
- [ ] A `PostToolUse` binds nothing and writes nothing in every other case, including two identical pending prompts, several database calls with the key, an id-carrying prompt, and an unreadable database.
- [ ] At `Stop` and `SessionEnd` an id-less pending prompt is resolved from the candidate calls of its session in the window whose tool name is the prompt's and whose parsed `tool_call_args` canonical digest equals `input_sha256`, taken from the prompt's turn when that turn holds any: no candidate is `unresolved` with source `none`; one candidate is that call's status mapping with source `runtime_db` and the call's id; several candidates that agree write the shared outcome with a `null` id; several that disagree write `unresolved` with source `runtime_db` and `match` `ambiguous`; an in-flight status is `unresolved`.
- [ ] Outcome records carry the tool-call id when one is known and `null` otherwise, and a `match` field of `tool_use_id`, `input_digest` or `ambiguous`.
- [ ] A prompt whose input changed between the prompt and the tool call stays `unresolved` and is never bound to another call.
- [ ] `reason` and `rule_contents` stay optional, and `docs/MCODE_PERMISSIONS.md` states the ordinary payload, the unambiguous binding, the candidate rule and the `ambiguous` outcome.
- [ ] Tests use the client's real payload shape, without `tool_use_id`, as the ordinary case, and cover the exact-id case, the ambiguous cases, identical calls that agree, and every outcome mapping.
- [ ] The never-deny invariant, the redaction policy and the existing tests still hold.

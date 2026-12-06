# 01: Record permission prompts

**What to build:** When MiniMax Code asks the operator to decide on a tool call, the permission recorder writes one `request` record into the permission history and remembers it as pending for that session. The record carries the time, session, turn, working directory, model, permission mode, tool name, `tool_use_id`, the subagent id and type when present, the client's reason and rule contents when present, the redacted subject, the subject kind, and the input hash. A subject that still looks like a credential after redaction is not recorded. The recorder writes nothing to standard output, exits 0 on every path, and writes only inside its own state directory.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] A `PermissionRequest` invocation appends exactly one `request` record with the fields the spec names, and the session's pending index holds the entry.
- [x] The subject is the string the client's rule matcher compares — command, path, file path, pattern, URL host, bash cmd, or canonical JSON — and the input hash is the SHA-256 of the canonical JSON of the tool input.
- [x] Credential patterns are redacted in the stored subject, and a subject that still matches after redaction produces no record and no pending entry.
- [x] Realistic subjects — long paths, multi-line scripts, JSON argument arrays, and the shapes of the device's own allow rules — are stored unchanged, while synthetic credentials are still redacted or skipped.
- [x] The pending entry is written before the history record, and a failed history append removes it.
- [x] Subagent prompts record their agent id and type, and the client's reason and rule contents are recorded when the payload carries them.
- [x] The hook writes nothing to standard output and exits 0 for a valid payload, a malformed payload, an unwritable state directory, and an internal error.
- [x] Nothing is written outside the recorder's state directory, and the client's own state is never written.
- [x] The history is append-only JSON lines with owner-only permissions, and the pending index is replaced atomically under a lock.
- [x] Tests drive the hook as a subprocess with an isolated state directory and assert on exit status, standard output, and the two files.

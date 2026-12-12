# 01: Record permission prompts

The first recorder stage captured MiniMax Code permission requests and kept the
pending entries needed to match their later outcomes. The hook observes prompts
passively and writes to its own device state. See the [recorder spec](../spec.md)
for the state and custody boundaries.

**Status:** done

The [subprocess tests](../../../tests/test_mcode_permissions.py) cover request
records, redaction, pending-state updates, and failure behavior in isolated
state directories.

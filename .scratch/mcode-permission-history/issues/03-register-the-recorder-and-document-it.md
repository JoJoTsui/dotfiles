# 03: Register the recorder and document it

**What to build:** The repository's managed MiniMax Code hook template registers the permission recorder for `PermissionRequest`, `PostToolUse`, `Stop`, and `SessionEnd` beside the Herdr reporter's groups, so one apply keeps both in place. The recorder's contract is documented with the other MiniMax Code material, and a simulated apply shows the recorder in the rendered hooks file.

**Blocked by:** 02: Match outcomes to prompts.

**Status:** done

- [x] The hook template registers the recorder for the four events with the managed script of the home and a five-second timeout, and keeps every existing group.
- [x] The hook template test asserts the recorder's groups and command.
- [x] An automated test renders the recorder into a simulated home's hooks file through the public bootstrap, and a second apply changes nothing.
- [x] The documentation describes the record kinds, the outcome mapping, the secret policy, the never-deny invariant, and where the history lives.
- [x] The existing Herdr reporter and hook tests still pass.

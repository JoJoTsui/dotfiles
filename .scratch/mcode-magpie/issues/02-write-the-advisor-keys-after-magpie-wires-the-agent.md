# 02: Write the advisor keys after Magpie wires the agent

**What to build:** A new apply step, planned before the backup and executed right after the wiring loop, writes the four advisor scalars into MiniMax Code's `config.yaml` with a standard-library-only in-place editor that preserves everything else and fails closed on every shape it cannot edit safely.

**Blocked by:** 01: Declare MiniMax Code in the Magpie catalogs.

**Status:** ready-for-agent

- [ ] The step resolves the data directory as `MINIMAX_DATA_DIR` when set, otherwise the account home's `.minimax`, and requires `config.yaml` to be a regular file; a symlink or non-regular file is refused and left untouched.
- [ ] The step verifies that `custom_provider.magpie.models` holds the key `group~advisor` as a mapping whose `enabled` is not `false`; an absent or disabled key fails the apply and names the key.
- [ ] The step sets `advisor.enabled: true`, `advisor.mode: proactive`, `defaultAdvisor.enabled: true` and `defaultAdvisor.model: custom_provider:magpie/group~advisor`.
- [ ] The editor keeps every other key, comment, blank line and order, keeps `advisor.reviewEverySteps`, `defaultAdvisor.thinking.effort` and `defaultAdvisor.contextWindow`, appends a missing block at the end, and writes nothing when the result equals the current bytes.
- [ ] The write goes through a temporary file in the same directory, keeps the file's mode, and renames atomically.
- [ ] The editor fails closed, leaving the file byte-identical, when the file is missing or not UTF-8, when a managed top-level key appears twice, when a managed block carries an inline value or a block scalar, and when the advisor key is absent or disabled.
- [ ] A second apply writes nothing and keeps the file's modification time.
- [ ] Tests cover the rendered keys, preservation, idempotence, and every fail-closed case.

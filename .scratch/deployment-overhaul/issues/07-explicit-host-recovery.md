# 07. Recover saved sessions on explicit request

**Status:** ready-for-agent

**Blocked by:** 02, 03, 04, 06.

## What to build

After interruption, an operator runs one explicit command to prepare the selected required route and recover eligible Herdr sessions.

- [ ] Reuse host recovery, readiness checks, proxy endpoint policy, and provider-neutral Codex resume. Keep live preparation independent of install and optional legacy-home setup.
- [ ] Use supported Herdr controls for explicit opt-in. Preserve owned snapshots, session identity, and device settings. Only repeat the recovery work that remains necessary.
- [ ] Reuse qualifying external dependencies, start only authorized managed ones, and leave required routes pending when unavailable. Allow direct fallback only under the saved policy. Report readiness, attach and confirmed session separately.
- [ ] Use a disposable Herdr session with a real PTY after abrupt process loss. Verify identity, saved cwd and route with delayed, failed and externally owned proxy scenarios. Test actual disposable host restart where supported.

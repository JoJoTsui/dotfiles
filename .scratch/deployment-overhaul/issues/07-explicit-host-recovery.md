# 07. Recover saved sessions on explicit request

**Status:** ready-for-agent

**Blocked by:** 02, 03, 04, 06.

## What to build

After interruption, an operator runs one explicit command to prepare the selected required route and recover eligible Herdr sessions.

- [ ] Reuse host recovery, readiness checks, proxy endpoint policy, and provider-neutral Codex resume. Keep live preparation independent of install and optional legacy-home setup.
- [ ] Use supported Herdr controls for explicit opt-in. Preserve owned snapshots, session identity, and device settings. Only repeat the recovery work that remains necessary.
- [ ] Reuse qualifying external dependencies, start only authorized managed ones, and leave required routes pending when unavailable. Allow direct fallback only under the saved policy. Report readiness, attach and confirmed session separately.
- [ ] Use a disposable Herdr session with a real PTY after abrupt process loss. Verify identity, saved cwd and route with delayed, failed and externally owned proxy scenarios. Test actual disposable host restart where supported.

## Comments

Baseline evidence on Linux with Herdr 0.9.5 and integration revision `238c1b8`:

- A disposable named session reported a synthetic resume command and persisted its identity. After a SIGKILL of the isolated server, an attach with restoration disabled started no agent. A workspace rename reached the saved snapshot and the synthetic identity remained present.
- Switching the isolated running server's config to enabled, reloading, and attaching another client produced no observed resumption within five seconds. A successful reload or socket check cannot establish that an already running server resumed its saved agents.
- A separate config file selected via `HERDR_CONFIG_PATH` enabled restoration on a cold start of the same disposable named session. Herdr used its original snapshot. The helper ran after an actual PTY attach and recorded the same session identity, pane ID, working directory, and readiness marker inherited from that server.
- All 30 current `test_host_up.py` fixtures passed. The real-server probe exercised process interruption with a synthetic resume command. Native Codex/Pi sessions, delayed or failed network dependencies, and actual reboot remain separate scenarios.

Use this evidence to evaluate an explicit startup config that preserves the user's original file. Report an already running server separately. Preserve its panes and keep the recovery pending if the requested attach cannot safely resume them. [Herdr restore documentation](https://herdr.dev/tui/docs/session-state/#native-agent-session-restore), [Herdr resume command interface](https://herdr.dev/tui/docs/add-herdr-support/#report-the-resume-command)

## Required proxy readiness check

A loopback fixture accepted a TCP connection and refused its HTTPS
`CONNECT` request with status 503. The existing endpoint selector still
reported the explicitly configured endpoint, even after the listener
closed. The deployment HTTPS route probe refused the endpoint. This
distinction matters at explicit recovery time. Use the saved endpoint
selector to locate the route, test actual readiness before starting the
session, and keep a required-proxy session pending when that test fails.
This fixture did not start Herdr or contact an external service.

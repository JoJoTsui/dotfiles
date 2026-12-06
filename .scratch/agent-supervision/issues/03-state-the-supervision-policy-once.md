# 03: State the supervision policy once

**What to build:** The shared instruction block every client receives carries the supervision policy: what the executor route is for, when the supervisor is consulted, and what a supervisor answer obliges the executor to do.

**Blocked by:** 01: Declare the supervision catalog.

**Status:** ready-for-agent

- [ ] `deployment/agent-payload/AGENTS.md` states the policy once: work on the executor route, consult the supervisor at named checkpoints (before committing to a plan that touches more than one file, before declaring a change verified, and when a gate fails twice), and treat a supervisor answer as review to act on rather than a command.
- [ ] The policy names no client, and names no model: the routes come from the client's own wiring, so a client without supervision reads a sentence that is still true.
- [ ] The policy forbids a supervisor loop: an executor does not consult the supervisor about a supervisor answer.
- [ ] The deployed instruction block reaches every managed client exactly once, and the existing merge tests still pass.
- [ ] A test asserts the three checkpoint sentences are in the payload and that the block names no client and no model id.


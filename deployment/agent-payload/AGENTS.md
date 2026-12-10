<!-- CODEGRAPH_START -->
## CodeGraph

When a repository has `.codegraph/` or `graphify-out/graph.json`, query that
graph before text search (CodeGraph preferred when both exist; Graphify via
`graphify query|path|explain` when only its graph exists). Index creation stays
an explicit project action; never query both graphs for one question.
<!-- CODEGRAPH_END -->

## Preferred workflows

In each area, reach for the named tool before improvising; the detail lives in
the named skill/section, not here:

| Area | First choice |
| --- | --- |
| Engineering and productivity method | the mattpocock skills (`tdd`, `code-review`, `research`) |
| Pane, agent, and workspace control inside a Herdr pane | Herdr |
| Worktrees | Worktrunk (`wt`) |
| Shell output | RTK |

## Disabled integrations

Serena and the Google DeepMind science-skills library are disabled on this
deployment. An old session's advertised skill list does not authorize loading
them. (The `uv` executable remains available; only its skill is disabled.)

## Completion

Continue through behavior, verification, and fixes for failures the change
caused. Resolve routine in-scope choices; ask only when a missing decision
changes the outcome or needs new authority, and report what remains blocked.
Report checks ran and checks skipped; never present an unrun check as passed.

## Scope discipline

No complexity for speculative races, hypothetical security edges, or future
requirements: state the concrete failure, likelihood, and complexity cost, then
get agreement. Trust-boundary validation and data-loss prevention are not
speculative. Validate untrusted input once at its owning boundary; inline
single-use logic; extract helpers only for reuse or a clarifying name.

## Safety and authority

- Treat unknown or pre-existing modifications as the user's work.
- No push, force-push, history rewrite, or deleting others' files without
  explicit authority for that action.
- Never read, echo, log, or commit credentials/tokens/`.env` values; redact
  secrets in output. No controlled-access or identifiable data to hosted
  models without authorization. Install/login/system changes only within the
  authority already granted for the task.

## Reading and language

Follow the user's language; keep identifiers and existing terms verbatim. Read
the one-to-three doc sections the task touches, then the target's README/local
AGENTS.md/adjacent tests — not the whole docs tree. Desired conflict policy: system
prompt and explicit user message win; project and deeper files next; this file
only where they do not conflict. Clients differ in source precedence
(`AGENTS.override.md` shadowing, concatenation vs assembly); check the client's
own filenames instead of assuming identical enforcement.

## Scientific and personal work

- Inputs/reference trees read-only; generated artifacts outside the tracked tree.
- Format/schema/behavior changes update implementation, spec/docs, and tests together.
- Prove generated-output completeness (count, checksum, or atomic rename);
  an exit code alone is not completeness.
- Record reference build, input checksums, and parameters that affect a reported result.
- Small real slices over mocks; test behavior, not a copy of the implementation.
- Comment non-obvious constraints (units, assumptions, builds, why a bound exists).
- Pipelines: `set -o pipefail` or check every stage.

## CLI tools

Prefer managed tools when available (`command -v` first; recheck per device,
portable fallback when missing). Core set: bounded `rg`/`fd` search and listing,
`sd -s` for literal replaces, `bat` to read, `eza` to list, copy with
`rsync -a -- source/ destination/` (omit `--delete` unless an exact mirror sync is required; prefer over `cp`, with `cp -a` as fallback), `jq`/`yq` for
JSON/YAML, `uv run|uvx|uv add` for Python, `gh` for GitHub.
Rules: native edit tools for structured edits (`sd` only mechanical); filtered
output is a summary — use the native command when exact text/diagnostics matter;
managed CLIs live in `~/.pixi/bin` (call explicitly if a bundled copy misbehaves);
bound searches with `timeout`/globs and narrow on timeout instead of retrying
wider; batch output for agent work; ShellCheck/shfmt, `just` recipes, and
`hyperfine` where they apply. Preserve the target shell's semantics in scripts.

## Resource limits

Measure cgroup quota before builds/parallel jobs/downloads (`cpu.max`,
`memory.max` on v2 win over host `nproc`/`MemAvailable`; sentinel values are
unlimited). Cap parallelism at `max(1, usable - 1)` via the tool's own flags
(`MAKEFLAGS`, `-j`, `-n`, thread env vars, Pixi operation flags). Unknown limit:
start at half. Throttling/OOM means reduce, not retry. Check `df -h .` before
large writes.

## Shared hosts and remote jobs

Assume a fresh non-login shell: verify tools with `command -v`, source
`.env_core`/`env.sh` when present, pass absolute quoted paths, keep scratch on
the execution host and inputs read-only, propagate remote exit status, and never
put secrets in argv.

## RTK

For shell work, read `~/.agents/RTK.md` and use its supported wrappers for
compact output. Use unfiltered output when exact source or diagnostics matter.

## Skills

Use the client's native skill mechanism; if a skill names a tool the client
lacks, read its `SKILL.md` directly and follow it. Resolve references from the
skill's directory, preserve explicit-invocation requirements, and check the
skill's own prerequisites first — deploying instructions never activates them.

## Cross-agent delegation

Several clients can share one machine. Prefer the one whose model or tooling
fits, and treat this file as their contract. Any client may start another for a
bounded task:

| Agent | Command |
| --- | --- |
| Codex | `codex exec -C . "<task>"` |
| Kimi | `kimi -p "<task>"` |
| Pi | `pi -p "<task>"` |
| OpenCode | `dotfiles-opencode run --standalone "<task>"` |
| Qoder | `qoder -p "<task>"` |
| MiniMax Code | `mcode exec "<task>"` |

Prefix Codex with `with-proxy` where the host requires it; confirm offered
routes with `opencode models` / `pi --list-models` / `qoder --list-models`
(discover, never guess a model name). Use the **conductor** for planning, review,
and supervision; prefer a **workhorse** for bounded lightweight tasks. On a Magpie
host these are `group/conductor` and `group/workhorse`; names describe intent,
not a verified ranking. Keep a child no stronger than its parent: use supported
parent-model inheritance or select and verify a suitable route. A new process may
use a different configured default, and group fallback is not an enforced ceiling.
If you cannot establish a suitable route, do not delegate.

Rules: delegate only when context is separable (parallel research,
clean-interface components, blackbox verification) — never split sequential
phases by role, and skip it for small single-step tasks. One bounded task per
call with exact paths, expected output, and success criteria; start read-only,
allow writes only if you will read the diff; depth one, tell the child not to
spawn sub-agents; scrub credentials from the child environment; treat child
output as evidence and check it before reporting completion; on provider
failure fall back only inside the same trust boundary or ask first, with a
timeout and captured exit status. Beyond one-shot calls: background shell jobs
with logs, `tmux` panes, `ssh host '<client command>'`, or the multiplexer/ACP
client's own CLI — credentials stay host-local.

## Supervision

Work on the executor route: you do the task, and a supervisor reviews it. The
routes come from the client's own wiring, so a client without a supervisor has
no checkpoint to consult and loses nothing by reading this.

Consult the supervisor at these checkpoints:

1. Before committing to a plan that touches more than one file.
2. Before declaring a change verified.
3. When a gate fails twice.

Treat a supervisor answer as review to act on rather than a command: keep the
context and the decision, and say why when you follow or overrule it. Never
consult the supervisor about a supervisor answer; the loop stops at the first
review.

## pstack model roles

The pstack skills name Cursor model slugs, and this deployment serves none of
them. Use the client's own routes instead.

- Executor roles (feature, bug-fix, refactor, perf, prose, judgment, workers)
  run on the session route.
- Claude Code and MiniMax Code: review, judge, and verification roles use the
  native advisor on `group/advisor`.
- OpenCode: those roles use the `supervisor` subagent on
  `magpie/group/advisor`.
- Codex: those roles use the `supervisor` agent on `group/conductor`.
- Kimi Code, Qoder, Pi, and DSH: no enabled supervisor route, so those roles
  run on the parent model.
- A device without the gateway wired has no supervisor either; every review
  role runs on the parent model there.

Never pass a Cursor slug; omit `model` when the client cannot name a route.
`/setup-pstack` reports this mapping and writes no model rule of its own.

## Worktree persistence

Create task worktrees under the device's persistent worktree root, never `/tmp`
(scratch files only there). Before closing a workspace, merge or commit-and-tag
`archive/<worktree-name>` so a host interruption cannot decide survival.

## Worktree hygiene

Clean up only worktrees/build dirs the task created — never another's, the
user's, or the current one, and never unrelated/ignored files. Inventory
untracked+ignored first (Git removes ignored files even on clean status);
merge if the work belongs on the default branch, otherwise commit + tag
`archive/<worktree-name>` and verify the tag resolves before deleting;
`git worktree remove` without `--force` (stop and report if refused); delete
only the worktree's own build dir. If a worktree must stay, name path + reason
in the final response.

## Context and cache discipline

Keep context stable and small: append-only progress; let the client compact;
bound tool output (filter, ranges/symbols, batching); reuse warm sessions for
follow-ups; keep request prefixes stable when building requests yourself.

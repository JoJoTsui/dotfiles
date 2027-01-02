<!-- CODEGRAPH_START -->
## CodeGraph

When a repository has `.codegraph/` or `graphify-out/graph.json`, query that
graph with an available tool before text search. Prefer CodeGraph when both
are available. Use `graphify query|path|explain` for an existing Graphify
graph. Index creation stays
an explicit project action; never query both graphs for one question.
<!-- CODEGRAPH_END -->

## Preferred workflows

Use the named tool first. Read its skill or section for detail.

| Area | First choice |
| --- | --- |
| Engineering and productivity method | the mattpocock skills (`tdd`, `code-review`, `research`) |
| Pane, agent, and workspace control inside a Herdr pane | Herdr |
| BIOxAI research, model design, plots and language checks | Read `~/.agents/BIOXAI.md` before choosing tools |
| Reports, CSV, Parquet and interactive pivots | Read **Tables and documents** in `~/.agents/ENGINEERING.md` for Xberg, Polars, DuckDB and Perspective |
| Python, Rust, jobs and memory | Read `~/.agents/ENGINEERING.md`, including the combined uv/Pixi procedure |
| Cross-client, Herdr and Orca handoffs | Read `~/.agents/COLLABORATION.md` before delegation |
| Orca to Feishu or Dot | `~/.agents/COLLABORATION.md`, `lark-doc`, `lark-im` |
| Worktrees | Worktrunk (`wt`) on Unix and WSL. On native Windows verify the executable first |
| GitHub | `gh` skill. `jojotsui` is the user's GitHub.com account. Verify login and owner, then handle requested routine work. Keep approval rules. |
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
Use native edit tools for structured edits. Keep `sd` for mechanical changes.
Check the resolved command and version before bypassing PATH. Common commands
use `~/.local/bin` on macOS and `~/.pixi/bin` on Linux and WSL.
Bound searches with timeouts and globs. Narrow on timeout instead of retrying
wider. Use `ast-grep` for syntax patterns after the graph check, `rg` for text.
Keep machine-readable output unfiltered. Use ShellCheck/shfmt, `just` recipes
and `hyperfine` where they apply. Preserve the target shell's semantics.

## Resource limits

Before builds, large reads or parallel jobs, run `python3 ~/.local/lib/dotfiles/resource_budget.py`
on the execution host. Pass scheduler
grants and use its worker count. Read `~/.agents/ENGINEERING.md` before long
jobs. Reduce load after throttling or OOM. Check `df -h .` before large writes.

## Shared hosts and remote jobs

Fresh non-login shells need explicit tools, env files and absolute quoted paths.
Keep scratch on the execution host and inputs read-only. Propagate remote status.
Never put secrets in argv.

## RTK

For shell work, read `~/.agents/RTK.md` and use its supported wrappers for
compact output. Use unfiltered output when exact source or diagnostics matter.

## Skills

Use the client's native skill mechanism. If discovery differs, check
`~/.agents/CLIENTS.md` and the installed `SKILL.md`. Resolve resources relative
to that skill. Respect explicit invocation and verify each required CLI or
runtime on the execution host. A skill cannot grant access, install tools,
authorize external actions or override the project's instructions. Report
missing prerequisites when a fallback would change the result.

## Cross-agent delegation

Choose a client suited to the task. Check its noninteractive CLI help.

Prefix Codex with `with-proxy` where the host requires it. For installed clients, confirm offered
routes with `opencode models` / `pi --list-models` / `qoder --list-models`
and never guess a model name. Use the **workhorse** for daily execution and
ordinary children. Use the **advisor** for routine supervision, review
checkpoints, planning and hard failures.
Keep a worker no stronger than its parent through model inheritance or a
verified route. A new process can have a different configured default.
If uncertain, do not delegate. Only read-only supervision may use a stronger
route. Review reports and evidence. Never read Worker transcripts.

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

Stay on the executor route for implementation and tests; an advisor main
session delegates bounded work to its child. Handle small routine
tasks locally. For substantive changes, consult the verified advisor once
per checkpoint. Reuse a native advisor's verdict on the same evidence.
Do not enable automatic per-step review.

1. Before committing to a plan that touches more than one file.
2. Before declaring a change verified.
3. When a gate fails twice.

Share only approved material with an authorized provider. Limit the brief to
the goal, constraints, relevant diff and test evidence. Treat the
verdict as review to act on rather than a command. Explain your decision. Never
consult the supervisor about a supervisor answer.

## pstack model roles

Use the session route for executor roles. On supported Unix hosts,
`dotfiles-magpie routes <client>` shows declared routes and
`dotfiles-magpie status` verifies live wiring. For review checkpoints,
planning and repeated failures use the pair's verified route: its native
advisor or reviewer child, or the `workhorse` child of an advisor main
session. Use the parent model when the supervisor is unavailable or unverified.
Never pass a Cursor slug. Omit `model` when the client cannot name a route.

## Worktree persistence

Create worktrees under the device's persistent root, never `/tmp`. Before
closing, merge or commit and verify a local `archive/<worktree-name>` tag.

## Worktree hygiene

Follow the `worktrunk` skill after merges. Clean up only worktrees and builds
this task created. Keep the current checkout and user files. In the source run
`git status --porcelain --untracked-files=normal --ignored --ignore-submodules=none`.
Stop on output or failure. Before removal verify the target contains the tip
and the archive tag matches. Use Worktrunk to preserve device hooks. Never
force removal. Report any retained path and reason.

## Context and cache discipline

Keep context stable and small: append-only progress; let the client compact;
bound tool output (filter, ranges/symbols, batching); reuse warm sessions for
follow-ups; keep request prefixes stable when building requests yourself.

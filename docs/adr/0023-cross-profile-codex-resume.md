# Resume across profiles by forking under the target profile

A Codex thread records its provider, and resuming it under any other
provider is refused outright. That is correct for preservation (ADR
0015) and a dead end in the frequent quota case: a subscription thread
at zero allowance cannot continue until the reset, and the Magpie route
that could continue it is unreachable in place. The interactive fork
command creates the right shape of thread but does not carry the thread
goal, which the quota-reached threads are usually pursuing. We chose to
fork through the app-server, where the fork request can name the target
provider, model, effort, catalog, and directory and can carry the goal,
and to resume the fork through the existing managed resume path. We
rejected reselecting the thread in place, which Codex refuses;
rewriting the saved provider in the rollout or the thread state, which
destroys the record the resume exists to restore; and driving the
interactive fork in a terminal and typing the goal afterwards, which
binds the method to a terminal multiplexer and races fork bootstrap.

## Considered Options

- **Retry resume variants** (`-p magpie resume`, picker resume, exec
  resume): every variant shares the premise that the thread can change
  provider on resume. The refusal is measured on the device and in the
  synthetic harness, so no variant is retried.
- **Interactive CLI fork plus a typed `/goal`**: works in a terminal
  pane, as measured on this host, but the goal step depends on fork
  bootstrap timing (a goal typed during loading ran as a plain prompt
  once) and on a human or multiplexer to type it. A managed command
  cannot own that sequence.
- **Summary handoff into a fresh thread**: always available and always
  lossy. The conversation context, tool state, and goal lifecycle of
  the fork are retained by construction instead.
- **App-server fork with goal carry and verification**: the fork
  request carries `deferGoalContinuation`, the response is verified
  against the requested provider and directory before anything is
  resumed, and the goal is read back on the fork and restored from the
  server's source record when the carry did not happen.

## The decision

`dotfiles-codex-resume --to magpie|plain <session-id> [prompt]` is the
cross-profile form of the managed resume command:

- An explicit session id is required. `--last`, the picker, unknown
  targets, and a repeated `--to` are refused. The existing refusal set
  for model, provider, effort, profile, and owned provider-table
  overrides is unchanged and applies before any fork.
- The source rollout supplies the provider, the recorded directory, and
  the last model settings. The source goal is read with
  `thread/goal/get` in the same app-server session; the rollout goal
  stream is only a last resort, because a cleared goal must not be
  resurrected from an old rollout record.
- A thread already on the target provider delegates to the neutral
  resume unchanged: same thread id, same saved model and effort, no
  fork.
- Otherwise a short-lived `codex app-server` creates the fork with the
  target provider, model, effort, and directory pinned, and
  `deferGoalContinuation` set. The response provider, the response
  directory, a differing thread id, and the fork rollout's recorded
  provider are all verified before the resume; a mismatch deletes the
  unverified fork and reports its id.
- The fork config carries the Magpie profile's `model_catalog_json` by
  absolute path. This is a scoped exception to ADR 0015: the catalog is
  carried only into the one forked thread's config. The neutral path
  carries it only for an explicit resume of a thread that saved the
  Magpie provider, under the ADR 0015 exception, and never for the
  picker, `--last`, or a thread of another provider.
- Goal status mapping on restore is `usageLimited` to `active` only.
  Paused, blocked, budget-limited (with its token budget), and complete
  goals keep their recorded state. A fallback `thread/goal/set` always
  carries `origin: "user"`: the operator invoked the continuation.
- The final exec resumes the fork under the target profile with the
  source directory pinned explicitly, so no directory picker can wait
  for an answer. In a Herdr pane the session report names the fork id,
  so a later restore continues the fork through the neutral route.
- The source thread's runtime workspace roots are carried into the fork
  request and verified on the fork before it is resumed, so the fork
  continues in the source worktree. Creating a fresh worktree remains
  the interactive fork command's `--worktree` choice, not this path's.
- A legacy Codex home that is itself a symlink into the install tree is
  read through its resolved target for this command's own steps only,
  when the command's physical location proves that alias and the home
  resolves exactly to the install tree's own `.codex`. The resolution
  is read-only and does not extend to writes: `CODEX_HOME` handed to the
  app-server child and to the resumed session stays the caller's
  original value, because device hook trust is keyed by the symlinked
  path. Inner profile, configuration, and state files keep their alias
  refusals. On such a home the neutral path also reads the Magpie
  definition it previously skipped, exporting the profile credential
  environment variable to the resumed agent exactly as ADR 0015
  documents for profiled devices.
- The Magpie credential reaches the fork server and the final resume
  through the environment only, exactly as on the neutral path. The
  command prints the source and fork ids; no credential reaches argv, a
  log line, or this repository.
- To plain, the model mapping strips the first provider prefix segment
  (`openai/gpt-6.3-astra` becomes `gpt-6.3-astra`) and refuses routing
  group ids, which only the gateway serves. To Magpie, the profile's
  model and effort win. Explicit `--model` and `--effort` with `--to`
  override the derived target values in either direction and are
  resolved before the source model is read for mapping, so a group or
  gateway source model never blocks a concrete named target. Without
  `--to` they keep the neutral refusal, and a same-provider thread with
  an explicit override forks instead of delegating, because the saved
  settings are the thing being changed.

## Verification boundary

The deterministic tests cover delegation without an app-server spawn,
both fork directions, the refusal set, provider-mismatch abort with
fork deletion, goal fallback including paused and budget-limited
states, and credential confinement. The opt-in runtime scenarios prove
both directions on Codex 0.177.4 against fake loopback providers: the
fork turn reaches the target provider carrying the source conversation
items, model and effort are the target's, the goal reads back with the
source objective at the mapped status, a group model runs from the
carried catalog with no unknown-model warning, and the source rollout
stays byte-identical. The evidence was produced against a synthetic
home with ephemeral ports; the live gateway was never part of the run.

## Known limitations

- A forked thread's stored response-item references may not resolve on
  another provider (items created with `store=false` on the source
  gateway are unknown to the target backend), and its compaction model
  lineage may name a source-provider model the target backend rejects.
  Observed live in both directions of the subscription-to-Magpie
  continuation: the first turn fails with item-not-found reconnects and
  a compact-task model error. For a Magpie-to-plain conversion the
  command compacts a temporary Magpie fork first and forks the compacted
  thread onward, so the source rollout stays byte-identical and the
  subscription fork's parent is the temporary fork, whose parent is the
  source. Other cross-provider pairs keep the manual sequence of
  compacting the source thread under its own provider before forking.
  Either way the rollout files retain the full history, while the
  active context becomes the compact summary.
- The fork retains conversation context, not prompt cache: the first
  turn on the new provider re-reads the whole history. Every conversion
  therefore adds one near-duplicate thread to the picker; the command
  prints the source-to-fork mapping so the chain stays readable.
- `deferGoalContinuation` is carried-goal support in the server, not in
  the interactive fork command. Where a server ignores it, the goal
  fallback restores the objective from the server's source record; the
  runtime scenarios assert the outcome either way.
- `--to` has no version floor of its own beyond the neutral path's
  0.169.0. A server without `thread/fork` or `thread/goal` support fails
  the fork before any resume, and a server that ignores
  `deferGoalContinuation` takes the goal fallback path. The abort advice
  to delete an orphan fork names `codex delete`, which older servers
  may not have.
- A goal set through the fallback stores the source objective verbatim.
  A goal restored by typing `/goal` by hand in a terminal may instead
  be distilled by the model that receives it as a prompt, which is one
  reason the managed path does not type into the fork.

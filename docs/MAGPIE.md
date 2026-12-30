# Magpie model gateway

Magpie serves the OpenAI, Anthropic, and Gemini compatible APIs. Use
`dotfiles-magpie status` to see the gateway address and available routes.

The repository owns the *intent*: which providers exist, which models each
routing group holds, and which agent uses which group. Magpie owns the
*credentials and the generated state*: the provider keys, the accounts, the
usage store, Pi's `models.json`, DSH's Magpie route, and Codex's separate
Magpie profile and model catalog. Codex's base configuration and authentication
remain device-owned; the deployment guards both files against changes.

## Ownership

| Owner | Owns | Never owns |
| --- | --- | --- |
| The repository | [catalogs](../deployment/magpie/), Claude Code's settings, Pi's default provider and model, OpenCode's `workhorse` agent record, the bootstrap switch, the Codex content guard, Codex's `workhorse` agent definition, MiniMax Code's advisor settings and the supervision pairs | any credential, any generated agent entry, any configuration key it does not name |
| Magpie | provider keys and accounts, the usage store, Pi's `~/.pi/agent/models.json`, DSH's Magpie route, OpenCode's Magpie model and `providers.magpie` block, Codex's `~/.codex/magpie.config.toml` and `magpie-models.json`, MiniMax Code's `custom_provider.magpie` entry and default model, Claude Code's `advisorModel` and its advisor tool flag | the intent: which models a group holds, Codex's base config and authentication, MiniMax Code's and Claude Code's other configuration |
| Neither | `~/.codex/config.toml` and `~/.codex/auth.json`, the rest of the official OpenCode and Kimi Code configurations, and the rest of MiniMax Code's configuration | — |

## Install and adopt

The optional [collaboration command](COLLABORATION_HOST.md) installs
Magpie GUI first on Windows x64 and Apple silicon. It leaves an existing
gateway and startup preferences alone.

Ordinary macOS bootstrap adopts an existing Homebrew app. To install the
GUI separately before bootstrap, run the cask command.

```bash
brew install --cask magpie
```

When the application binary is absent, the deployment installs the pinned
native CLI. The macOS app-absent release still needs a native execution check.

The repository owns two managed commands:

- `~/.local/bin/magpie` runs the application binary when it is present, or the
  installed native CLI when it is absent. It never replaces either binary.
- `~/.local/bin/dotfiles-magpie` manages and inspects the deployment's gateway.
  Run `dotfiles-magpie help` for the current commands.

The app owns its gateway and login item. The deployment never installs
`magpie daemon`; it verifies `magpie status --json` and, on the real account
home, opens the app once when nothing answers. Without the app it uses the
native CLI lifecycle below. The step does not newly wire Claude Code or Pi
before a gateway answers; existing wiring is preserved. If the app is installed
later, stop any deployment-owned gateway with `dotfiles-magpie stop` before
starting the application so the two do not compete for the same port.

## The native CLI on Linux, WSL, and app-absent macOS

Linux and WSL use the native Magpie CLI; macOS uses it when the app is absent.
The release catalog
`deployment/magpie/releases.tsv` owns the version every target shares and the
SHA-256 digest that verifies each asset:

```text
name|version|target|url|sha256
```

The catalog carries Linux, macOS, and Windows targets, so the version and
digests of one release live in one place. The deployment never resolves a
release at run time: the URL and the digest are the pin. Downloaded bytes are
verified before installation, and a failed download never touches a working
CLI.

The CLI lives at `~/.local/share/dotfiles/magpie/bin/magpie`, beside the
engine, so the managed command and the deployment step run one binary. The
engine and the catalogs reach the Linux and WSL homes through the source
application; the native Windows home keeps them out, because the PowerShell
adapter owns that side.

### The headless lifecycle

The lifecycle is explicit, and it never assumes a desktop or a working
systemd:

- `dotfiles-magpie start` starts `magpie serve` in the background, writes the
  pid and the log under `~/.local/state/dotfiles/magpie/gateway/`, and waits
  until the gateway answers.
- `dotfiles-magpie stop` stops the gateway the deployment started.
- `dotfiles-magpie install` installs the pinned native release.

The deployment writes no systemd unit, no login item, and no registry key.
`magpie daemon install` exists upstream and is the operator's own choice; the
deployment never runs it. A gateway that does not answer fails the step with
the command that starts it; the step does not newly wire clients before the
gateway answers. The lifecycle uses only `gateway.pid` to identify its
process. An unrecognized record is preserved and blocks a new start; inspect
and reconcile that file before starting again. A record this deployment
wrote whose process is gone — a reboot or a kill leaves one behind — is
retired aside by `start` to `gateway.pid.stale-<stamp>` with its bytes
preserved, so bring-up recovers without a manual step. Existing gateway logs
are preserved and a new log is used when the usual log already exists.

The direct command requires the native account home for gateway operations:
`apply`, `status`, `providers`, `test`, `start`, and `stop`. It also rejects a
platform selector that does not match the native OS. `install` remains available
in a synthetic home; gateway commands refuse that home rather than probing the
shared loopback port. This boundary does not isolate an independently invoked
Magpie CLI. After the guard, a legacy account home whose `.local` symlink
resolves exactly to the command's physical install root uses that canonical
root for engine state and client files. An unrelated or missing `.local` link
does not change `HOME`.

The gateway the deployment starts does not inherit the deployment's proxy
environment: that instance is temporary, and a gateway that kept it would
reach the vendors through a port that stops with the deployment. For the same
reason the deployment never writes a temporary proxy endpoint into the
gateway's own settings.

## The switch

The gateway wiring step is on by default on macOS, Linux, and WSL. The native
Windows adapter installs the CLI by default but does not wire a gateway.

```bash
bash bootstrap.sh --no-magpie          # turn the step off for one run
DOTFILES_MAGPIE=false bash bootstrap.sh   # turn the step off for one run
bash bootstrap.sh --plan | grep magpie    # what the run would do
```

`--plan` reports `"magpie": true|false` and lists the `magpie-apply` action.
Every run prints why the step was skipped: the platform has no Magpie, the
step is disabled, or the mode applies files and installs agents without the
gateway (`--apply-only`, `--agents-only`).

A disabled or skipped step never wires the clients. The Claude Code and Pi
templates carry the gateway settings only for the migration merge inside
`magpie-apply`, after the gateway answers and the originals are backed up;
every ordinary client-settings merge renders without them. A device that was
wired by an earlier deployment keeps its working settings when a later run
disables or skips the step.

The legacy incremental path is explicit: `dotfiles-host-up up` sources the
current checkout's Magpie engine and catalogs after Mihomo and the global
integration adapter, before the Codex daemon and Herdr restore. The engine runs
in a child shell with `HOME` set to the canonical live root; direct
`dotfiles-magpie` commands retain their stricter account-home guard. Apply also
loads the deployment's client-settings merger with Chezmoi and XDG roots under
that home, so Claude Code and Pi migrate in the same backed-up apply.
`dotfiles-host-up status` reports the same gateway and wiring contract without
applying it.

## The catalogs

Use the [catalog headers](../deployment/magpie/) for field definitions and
the [catalog and apply tests](../tests/test_magpie.py) for constraints across
files. Review executor changes in [wiring.tsv](../deployment/magpie/wiring.tsv)
separately from [supervision.tsv](../deployment/magpie/supervision.tsv).
Check live wiring with `dotfiles-magpie status` before relying on a configured pair.

### Provider switches

The `enabled` column in [providers.tsv](../deployment/magpie/providers.tsv) is
the quick switch for a provider and every model that names it. Set the row to
`no` and apply. The apply turns the Magpie provider off with `magpie provider
off` (the same switch the GUI shows), removes direct picks and provider
visibility from Magpie's settings, drops the provider's model roles from every
routing group, and skips its context specs and test roles. Set it back to `yes`
and apply to turn the provider on and restore all of those catalog rows without
another edit. The rows stay in the catalogs while the provider is off, so
`status` reports `provider|<role>|disabled|switched off`, `providers` reports
`disabled`, and `test` skips the disabled roles.

The repository ships `kimi-code-cn` and `zed` with `enabled=no`: the ended Kimi
subscription's provider and its `k3.1-pro` and `kimi-for-coding` models are off
in the Magpie app and hidden from the routing groups, picks, visibility and
contexts until that one field changes to `yes`, and Zed is off by default for
the same switch. Every provider row uses this same switch; the other providers
ship `enabled=yes` and can be turned off by changing only that field.

Hiding `group/chatgpt` also hid its models from `/v1/models`,
which the next apply needs to resolve group members. Use
[families.tsv](../deployment/magpie/families.tsv) for routes whose membership
the gateway owns.

The app's **Agents** page edits the same [picks](../deployment/magpie/picked.tsv).
The [visibility](../deployment/magpie/visible.tsv) policy leaves room for
models starred later. The December 10, 2026 GUI audit found that Zed had delisted
`zed/gpt-6.1-sol`.

The OpenCode template blocks `opencode-go/qwen4-max` because a scripted
`-m` invocation spent subscription quota in December 2026 despite the model
being absent from the picker. Preserve manual selection for other native
models and review automatic routes separately.

### pstack model roles

Check the [shared fallback](../deployment/agent-payload/AGENTS.md#pstack-model-roles)
when changing a client's supervision mechanism. The upstream workflows assume
Cursor model names and a `poteto-agent` type unavailable here. Review client
adaptations in the [skill layouts](../deployment/skill-layouts.tsv).

## The apply order

Check the [stage catalog](../deployment/stages.tsv) and
[apply engine](../deployment/magpie.sh) for ordering. Standalone
`dotfiles-magpie apply` covers enabled agents, so use a targeted bootstrap
when you need to leave other agents alone.

- A connected ordinary Codex integration can prevent profile selection.
  Review the existing integration before deciding whether to disconnect it.
- If model resolution fails after account registration, check the backup and
  registered provider before retrying. See [rollback](#rollback).
- Sign in to Zed yourself with `magpie plugin login zed` or the app's
  **Plugins** page.
- Check the ChatGPT account's remaining allowance when a healthy group
  unexpectedly serves a different member.

## Codex: separate Magpie sessions

The separate profile leaves plain `codex` on the device's existing subscription
configuration; Magpie writes no gateway, workhorse, or advisor model settings
into it. Only the Magpie profile carries that wiring, its `group/advisor` main
session route and the `workhorse` child on `group/workhorse`. Start a **new**
gateway session with:

```bash
codex -p magpie
```

The selected default is `group/advisor`, the strong main session its
supervision pair names, while delegated work uses the `workhorse` child; this
is a separate invocation, not a combined subscription/Magpie model picker. Magpie generates
`~/.codex/magpie.config.toml` and `~/.codex/magpie-models.json`. The profile
contains a gateway bearer credential and stays mode 0600. Keep its contents
out of terminal output, tickets, and Git. The deployment creates a private
placeholder because the pinned Magpie writer otherwise creates new files
with mode 0644.

Before its first write, apply refuses an existing unrecorded profile/catalog
or a symlink target. A successful apply records ownership; subsequent applies
validate the live provider, model, catalog reference, gateway URL, JSON
readability, and private profile mode rather than trusting recorded intent.
Excluding Codex leaves its files and gateway lists alone and retains its
last recorded ownership, so selecting it on a later apply does not make the
generated profile look like an unrecorded device file.

The preflight refuses a Codex home that is a symlink or not a directory, a
profile or catalog path that is a symlink or not a regular file, and a
generated file with another name. The pinned writer follows a symlink and
writes a file with other names in place, so both would change a file the
deployment does not own through an alias; the refusal keeps every alias's
bytes as they are. A profile path whose link count cannot be read is refused
as well: an unreadable count is not one link, so the run stops before it
changes anything rather than guessing. A device without a Codex home gets one
of its own: the deployment creates `~/.codex` privately (0700) and writes the
profile placeholder privately (0600), and never widens the permissions of a
home it finds. A recorded profile the pinned writer cannot parse is
preserved, and the run says so instead of overwriting it.

The scope is read with the read-only getter `magpie codex scope` and selected
with `magpie codex scope profile` before the gateway changes, the backup, and
the provider registration. The getter answers `Codex applies to default` or
`Codex applies to profile`; an answer the deployment cannot read stops the
run, so the installed Magpie CLI has to report the scope. The getter has to
succeed: an answer printed by a command that failed is not a scope, and the
run stops before the gateway changes. The pinned CLI refuses the selection
while the ordinary Codex integration is connected (`magpie: disconnect Codex
from magpie first, then change what it applies to`), so the run stops there
and leaves the ordinary integration as it is: nothing is disconnected,
retagged, or rewritten. The base configuration and authentication content
digests are compared after the selection whether the command succeeded or
failed, so a failed selection that still changed a file is reported as a
change, and the run only says the configuration and authentication are
unchanged when the comparison shows it. The deployment never writes the
ordinary configuration itself.

An interrupted write leaves `codex-profile.pending` under the Magpie state
root. Its fingerprints permit retry only while the generated files match
exactly and both targets still pass the ownership checks. Status shows
`wiring|codex|recoverable` with an instruction to rerun apply, even when
the interrupted run left a valid profile on disk. An unexplained edit or
deletion, an unrecorded collision, or an aliased target is reported as
`wiring|codex|blocked`. Inspect the protected backup and the reported
paths before resolving a block. Both states make status nonzero because
the apply has not established current ownership and wiring.

### Resume without switching a thread's provider

Resume a thread with the managed command:

```bash
dotfiles-codex-resume
```

It runs `codex resume --all --include-non-interactive`, so the picker lists
every working directory and the resumable Exec/AppServer threads. The
positionals are passed through and Codex reads them: without `--last` the
first positional is the session id and the second is the prompt; with
`--last` the thread is the most recent one and the first positional is the
prompt of that thread, exactly as `codex resume` reads it. A session id
together with `--last` is refused with a message that names the fix — drop
`--last` to resume that thread — because Codex would otherwise type the id
as the prompt. `--cd`, `--no-alt-screen`, and `--no-daemon` are passed
through as well; they change where the session runs, not which provider the
thread uses. Without `--cd` the thread resumes in the directory it recorded:
Codex asks which directory a resumed thread should use when that directory
differs from the current one, and its picker waits for an answer that a
headless restore cannot give. The directory is read from Codex's own thread
state, read-only, and only the directory comes from it. Archived threads are
not resumable and are not
offered. `codex exec resume` always sends resolved settings and is not a
substitute for this command.

The command adds a **provider-definitions-only** layer. It never sets
`model`, `model_provider`, or `model_reasoning_effort`, so Codex restores the
thread's own saved provider, model, and reasoning effort. The definitions come
from Magpie's own `~/.codex/magpie.config.toml` at run time: the deployment
never owns, copies, or persists the gateway credential. The provider table
reaches Codex as command-line configuration overrides, and the credential
reaches it through the environment with the provider's `env_key` mechanism, so
it never enters argv, a deployment-owned file, a log, a report, or this
repository. A base configuration that already defines `model_providers.magpie`
wins: the device's own definition is left alone. Without a Magpie profile the
command degrades to a plain resume and says so on stderr.

The two files it reads are refused when they are aliased, the same way the
deployment's Codex boundary refuses an aliased path: a symlink, a path that is
not a regular file, and a file with another name are never read through the
link. The command degrades to a plain resume with a message on stderr instead,
and it applies the same rule to a linked Codex home.

Plain `codex` keeps the subscription defaults for a new session, and
`codex -p magpie` keeps the gateway defaults for a new session. Neither is
changed by the resume command.

The Herdr-scoped launcher uses this command for a restore, because a thread
that saved another provider cannot be resumed by the plain route: `codex-herdr
resume <id>` runs `dotfiles-codex-resume --no-daemon <id>`, and a fresh
launch keeps the plain `codex --no-daemon` route. See
[Herdr](HERDR.md).

The command refuses the overrides that would defeat the preservation, with a
message that names it: `--model`, `--model-provider`, `-c model=…`,
`-c model_provider=…`, `-c model_reasoning_effort=…`, and `--profile`. They
are refused, not ignored. The key of a configuration override is compared the
way Codex compares it: Codex trims the key before it applies the override, so
`-c ' model = "gpt-6.1-sol"'` selects the very same setting and is refused as
well.

An override of the provider table the command owns, `model_providers.magpie.*`,
is refused as well. That table is derived from Magpie's own profile and the
gateway credential is attached to it, so an override of it would reroute the
thread away from its saved provider and would hand the credential to another
endpoint; the command appends its own definitions after the user's overrides,
so such an override would be overwritten in silence. A provider the command
does not generate is the user's own business: `-c model_providers.other.…`
still reaches Codex.

The command needs Codex 0.169.0 or newer and refuses an older one with a
message that names both versions. Below 0.169.0 the app server required the
saved provider of a thread to equal the provider of the current configuration,
so a neutral layer alone was not enough to resume a thread of another
provider. A newer Codex has to be checked again before it is claimed.

The command needs a `python3` with the standard-library `tomllib` module
(Python 3.11 or newer), because it reads Magpie's provider definition with
it. It resolves the interpreter the way the deployment resolves one
(`$MAGPIE_PYTHON`, `$DOTFILES_COMMON_BIN/python3`, `$PIXI_HOME/bin/python3`,
then `python3` on `PATH`) and refuses to start when no candidate has the
module: a guessed provider definition would reroute the thread through a
provider nobody verified.

**Verification boundary:** restoring a saved provider also requires its
definition in the effective configuration, and a selection layer would replace
the saved settings instead of restoring them. The synthetic runtime check
establishes both facts for Codex 0.172.0, the version audited on 2026-11-27.
The provider catalog owns the current pin. Existing session metadata stays
unchanged: the command neither retags a session nor writes into the Codex home.
Codex 0.169.0 remains the minimum supported version; a later behavior-changing
release needs its own check.

The synthetic run used a fresh Codex home, two fake loopback providers with
the Responses API over SSE, and threads with a different saved provider,
model, and reasoning effort each. The resumed turn reached the thread's own
endpoint with the thread's saved model and effort, while the two failures the
same run has to avoid were observed first: a saved-versus-requested provider
mismatch through the Magpie profile, and a Magpie thread without the provider
definition. The live gateway on `127.0.0.1:3425` was not part of the run: the
fake providers bound ephemeral loopback ports, and the real Codex home, its
sessions, and its authentication were never read. See
[the neutral resume layer ADR](adr/0015-neutral-codex-resume-layer.md).

The interactive picker path is proven on a pty-capable host: the driver waits
for the picker to render, waits for the session list to load, accepts the row
the picker highlights, waits for the thread view, writes the prompt, and
submits it, each in a write of its own, because text and Return in one write
are read as a paste. The wait for the list is a step of its own, because the
picker renders in two stages: its header and its footer are on the screen
while the list is still loading ("Loading sessions…", the counter
"0 / 0… · 0%"), and a Return sent in that state accepts no row. The list has
rows when the picker shows its counter with a non-zero total ("1 / 4"). The
driver sends no arrow key: the picker orders the list and picks the
highlighted row itself, so no row of its own can be named, and no row is
claimed. The acceptance is a property: whichever row the picker highlights,
the resumed turn carries that thread's own saved provider, model, and
reasoning effort.
The synthetic home turns the startup update check off, so the update prompt of
a fresh Codex home cannot be accepted by the driver.

A turn produces more than one request at the provider: Codex sends a request
of its own for the thread title, and that request carries the configuration's
own reasoning effort. It is not the resumed turn. The check therefore asserts
on the request whose `prompt_cache_key` matches the thread's creation
request, and the auxiliary request is recorded separately. Every fake
provider is searched for that request: the picker may highlight a row of any
provider, and the turn of a thread of another provider reaches that
provider's endpoint, not the Magpie one.

The runtime class of `tests/test_codex_resume.py` is opt-in, because it needs
the real Codex CLI and a pseudo terminal. It runs with:

```bash
DOTFILES_TEST_CODEX_RESUME=1 python3 -m unittest tests.test_codex_resume -v
```

The deterministic part of the suite (the fake-Codex unit tests) always runs,
and `tests/verify_portable.py` never starts the real CLI or a pty.

**Known limitation:** the credential reaches Codex through the environment, so
the shell commands the resumed agent runs inherit it, the same way the other
`env_key` providers of this device already do. The command does not override
`shell_environment_policy`: a merge would replace the device's own list
instead of extending it.

**Known limitation (model metadata):** the layer carries provider definitions
only, so a thread whose model the active catalog does not know — every Magpie
group id — runs with Codex's fallback model metadata, and Codex says so
(`warning: Model metadata for `magpie-only/group-chatgpt` not found.
Defaulting to fallback metadata; this can degrade performance and cause
issues.`). The fallback changes what Codex assumes about the model: the
context window it assumes, the model-specific tool modes, and the web search
tool. The routing still holds: the thread's own saved provider, its saved
model, and its saved reasoning effort are used as they were saved. The
catalog is not carried: `model_catalog_json` resolves a model by its exact
slug alone and replaces the active catalog for the whole process, so carrying
it would take the model metadata away from the other threads resumed in the
same run. An explicit resume of a thread that saved the Magpie provider is
the exception: the command carries the catalog by absolute path for that
one process, so its picker lists the Magpie models while its saved model
and effort stay untouched (see the ADR 0015 exception).

The profile adapter has synthetic tests, and the approved Magpie payload
pinned at the time of that run (0.1.4404) macOS ARM64 download matched the
release-catalog digest then in force. That payload was
executed in an isolated synthetic home, with fabricated configuration and a
fake gateway address, never against the device home, the live gateway, or a
real credential. The run checked the payload digest before executing any of
its bytes and asserted every outcome it claimed: the scope getter's answer
(`Codex applies to default`, `Codex applies to profile`), the pinned CLI's
refusal while the ordinary integration is connected (`magpie: disconnect
Codex from magpie first, then change what it applies to`) with the base
configuration unchanged, the preserved mode of a private placeholder, the
writer's in-place write over a file with another name, the refusal over a
profile it cannot parse, the unchanged content of the base configuration and
authentication around the profile write, the address the profile
names, and the number of requests the fake gateway received. The live port
appeared in no output and in no generated file. It did not establish live
gateway resume, and it is not application acceptance.

Primary sources: [Magpie's pinned profile adapter](https://github.com/yetone/magpie/blob/69233d6bcfda248a17b613a199e0f2735b0a3e08/internal/agent/codex_profile.go),
[Codex resume configuration](https://github.com/openai/codex/blob/d32063f96c2dff1dc96af839b3952abb6acfeda4/codex-rs/app-server/src/config_manager.rs#L521-L594),
and the Codex 0.172.0 runtime harness recorded by this audit.

### Resume across profiles by forking

A thread keeps the provider it saved, and quota exhaustion makes that a
dead end: the subscription thread cannot continue until its allowance
resets, and a plain resume under the Magpie profile is refused. The
managed command therefore has an explicit cross-profile form. It never
reselects a thread in place; it forks the thread under the target
profile and resumes the fork, leaving the original thread and rollout
untouched:

```bash
dotfiles-codex-resume --to magpie <session-id> [prompt]
dotfiles-codex-resume --to plain <session-id> [prompt]
```

`--to magpie` continues the work on the Magpie profile route. `--to
plain` forks a Magpie thread back to the base configuration's provider.
An explicit session id is required; `--last` and the picker are refused
here because the fork is built from that thread's own record. A thread
already on the target provider delegates to the neutral resume above and
keeps its own thread id, model, and effort.

The fork is created through a short-lived app-server on the target
configuration, with the source directory pinned on both the fork and the
final resume, so no directory picker can wait headless. The source
thread's runtime workspace roots are carried into the fork and verified
on it, so the fork stays in the same worktree instead of opening a new
one. On a legacy home whose `.codex` links into the install tree, the
command reads the resolved home for its own steps and leaves
`CODEX_HOME` for resumed sessions unchanged, so hook trust keyed by the
symlinked path keeps matching. The fork retains
the full conversation history and the conversation context built from
it; the first turn on the new provider re-reads that history, because no
prompt cache crosses providers. The command prints the source and fork
ids, verifies the fork response and the fork rollout against the
requested provider and directory, and deletes an unverified fork instead
of resuming it.

A thread goal is carried into the fork (`deferGoalContinuation`) and
verified with `thread/goal/get` on both threads; when the server does
not carry it, the command restores it with `thread/goal/set` from the
server's own source goal record. A usage-limited goal becomes active on
the fresh route; paused, blocked, budget-limited (with its token
budget), and complete goals keep their recorded state. The Magpie fork
config also carries the profile's model catalog by absolute path: that
carrying is scoped to the one forked thread, unlike the neutral resume,
where the catalog is deliberately not carried and group models run on
fallback metadata (see [ADR 0023](adr/0023-cross-profile-codex-resume.md)).

Model mapping is explicit. To Magpie, the fork takes the profile's
model and effort. To plain, the source thread's last model loses its
provider prefix (`openai/gpt-6.3-astra` becomes `gpt-6.3-astra` on the
plain provider) and keeps its last effort; a Magpie routing group has
no plain equivalent and is refused. With `--to`, `--model` and
`--effort` override the derived target values in either direction (for
example `--to plain --model gpt-6.3-astra --effort medium` continues a
Magpie fork on the subscription model); without `--to` they keep the
neutral refusal, and a same-provider thread with an explicit override
forks instead of delegating. Cross-provider forks can carry stored-item references the target backend
never persisted, and a compaction model inherited from the source thread;
the first turn then fails with an item-not-found error or a compact-task
model error. For a Magpie-to-plain conversion the command handles this
itself: it forks a temporary Magpie thread, compacts that fork under
Magpie, and forks the compacted thread onward, so the source rollout is
never rewritten and the full history chain stays on disk. Other
cross-provider pairs keep the manual sequence: compact the source thread
under its own provider first (the full rollout history stays on disk; the
model context becomes the compact summary), then fork and resume under
the target profile. Herdr automatic restore stays on
the neutral route; the fork form is an explicit operator action, after
which the pane record points at the fork.

**Verification boundary:** the deterministic tests in
`tests/test_codex_resume.py` cover delegation, both fork directions,
the refusal set, goal fallback and status mapping, abort cleanup, and
that no credential reaches argv. The opt-in runtime scenarios in
`tests/codex_resume_runtime.py` prove both directions on the installed
Codex against fake loopback providers: the fork turn reaches the target
provider carrying the source conversation items, the goal reads back
active on the fork, a group model runs from the carried catalog without
the unknown-model warning, and the source rollout stays byte-identical.
That evidence was produced on Codex 0.177.4; the command's floor remains
0.169.0 for the neutral path, and the goal fallback covers a server that
ignores `deferGoalContinuation`.

## MiniMax Code: Magpie's entry and the advisor

MiniMax Code is installed as the agent `minimax` and is Magpie's agent
`minimax-code`. The apply wires it to `group/workhorse` with:

```bash
magpie minimax-code magpie/group/workhorse
```

The value always carries the `magpie/` prefix. A bare group id is read as a
model that is not Magpie's: the pinned CLI deletes its own
`custom_provider.magpie` entry and writes the bare id as `defaultModel`. The
engine therefore never passes one, and after the command it verifies the
result. The getter `magpie minimax-code` must answer `magpie/group/workhorse`,
and the file's `defaultModel` must start with `custom_provider:magpie/`. Either
failure fails the apply and keeps the backup.

Magpie writes one `custom_provider.magpie` entry into the client's
`<data dir>/config.yaml`. Its API is `anthropic-messages`, `options.baseURL` is
the gateway, `options.apiKey` is the fixed loopback token, and `models` is a
mapping of the models the client may pick, keyed by the id's **flat model
key**: every slash becomes a tilde, so `group/workhorse` is `group~workhorse`
and `group/advisor` is `group~advisor`. The client names a Magpie model as
`custom_provider:<id>`, so the default model is
`custom_provider:magpie/group~workhorse`. The step resolves the data directory
from `MINIMAX_DATA_DIR` when the deployment set it, otherwise from the account
home's `.minimax`.

Magpie owns that entry. The deployment owns exactly four scalars beside it:

| Key | Value |
| --- | --- |
| `advisor.enabled` | `true` |
| `advisor.mode` | `tool` |
| `defaultAdvisor.enabled` | `true` |
| `defaultAdvisor.model` | `custom_provider:magpie/group~advisor` |

The advisor route is the fixed `group/advisor`: MiniMax M4 at max, then
subscription GPT-6.3 Astra at medium, API GPT-6.3 Astra at medium and
subscription Sol at medium, with Kimi K3.1 Pro last while its provider switch
is on. The step
is planned before the backup and runs right after the wiring
loop. A standard-library-only, line-based editor keeps every other key,
comment, blank line and order, appends a missing block at the end, writes
through a temporary file beside the target at the file's own mode, and writes
nothing when the bytes already match. It fails closed and leaves the file
untouched when the file is missing, not a regular file, or not UTF-8; when a
block it owns appears twice or carries an inline value or a block scalar; and
when `custom_provider.magpie.models` does not hold `group~advisor` or holds it
with `enabled: false`. An entry that does not list the route forces a rewire
before the advisor runs, so a device that lost the entry — or the whole file —
heals on the next apply.

The gates are the enabled, Magpie-owned `wiring.tsv` row and the bootstrap
selection, which carries the agent provider catalog's name `minimax`. A parked
or repo-owned row, and a selection that does not contain `minimax`, leave the
client's visibility, picked models, wiring and advisor alone; the state
records `selection|minimax-code|excluded` and keeps the last recorded wiring.

The deployment does not own `advisor.reviewEverySteps` (the client's default of
ten steps applies only if the device switches `advisor.mode` back to
`proactive`), `defaultAdvisor.thinking.effort`,
`defaultAdvisor.contextWindow`, `defaultModelContextWindow`,
`defaultModelThinking`, `defaultModelVariant`, `beta.*`, or the official
`provider.minimax` block. To roll the advisor back, restore
`minimax/config.yaml` from the backup, or remove Magpie's entry with
`magpie minimax-code default` and turn `advisor.enabled` off. The client reads
the file at start-up and does not watch it, so running sessions keep their
model and advisor; new sessions pick up the new default.

Tool-mode review makes the advisor tool available to the executor, which
consults it at the shared checkpoints instead of paying for automatic reviews
every ten steps and before every final reply. The unified strong accounts `group/advisor` uses are shared by review,
planning and hard-failure diagnosis, so a busy review can still spend the
accounts planning would use next. The route drains MiniMax M4 first, then
subscription Astra, API Astra and Sol, and reaches K3.1 Pro only while Kimi is
enabled and later members are exhausted,
until the gateway's stay rule lets it return. `status` prints
`advisor|minimax-code|on|custom_provider:magpie/group~advisor` when the live
file matches, `advisor|minimax-code|drift (<key paths>)` or
`advisor|minimax-code|unreadable` otherwise (both fail the status), and no line
when the row or the selection is gated. It prints key paths only, never a value
from the configuration, which holds the official provider's key.

## Supervision: paired strong and cheap routes

| Route | Members in drain order | Intended work |
| --- | --- | --- |
| `group/workhorse` | DeepSeek Flash via MiniMax (`minimax-cn/DeepSeek-Flash`), [DeepSeek V4.1 Flash via OpenCode Go](https://opencode.ai/docs/console/go) | Daily implementation, tests, worker subagents and helper tasks. Both members request max effort. MiniMax M3.1 Flash stays manually selectable in the picked lists but is no longer a workhorse member. |
| `group/advisor` | MiniMax M4 at max when served, ChatGPT subscription GPT-6.3 Astra at medium, OpenAI API GPT-6.3 Astra at medium, subscription Sol at medium, Kimi K3.1 Pro at max when its provider switch is on | Unified planning, native advice, routine review checkpoints, repeated hard failures, independent verification and the OpenCode and Codex Magpie main sessions |
| `group/chatgpt` | OpenAI API GPT-6.3 Astra at medium, API Sol at medium, API Terra at high, ChatGPT subscription GPT-6.3 Astra at medium, subscription Sol at medium, subscription Terra at high, Kimi K3.1 Pro at max when its provider switch is on | Unified OpenAI API then ChatGPT subscription stack with Astra, Sol and Terra |

The managed groups omit Zed. The shipped `kimi-code-cn` and `zed` switches are
`no`, so the effective groups also omit Kimi K3.1 Pro and Zed until those
provider rows are enabled again. The advisor route drains MiniMax then the
subscription and API strong members; `group/chatgpt` puts the OpenAI API
provider before the ChatGPT subscription provider. A user can still select
other routes, including `group/auto-gpt-6-astra`, explicitly. These choices
limit the default provider set. Provider policies determine actual charges.
The catalog does not enforce a spending cap.

Both DeepSeek routes use versionless provider ids
(`opencode-go/deepseek-v4.1-flash` and `minimax-cn/DeepSeek-Flash`).
Neither provider currently exposes a distinct 1017 id: both ids displayed
version 1017 before the provider-side upgrades and display 1214 now, so
the workhorse group already contains only the 1214-serving ids and there
is no separate 1017 entry to keep selectable. If a provider later exposes
a working 1017 id, restore it as a picker-only entry outside the groups.

Subscription Astra and Sol draw on the same weekly ChatGPT account, so
Astra and Sol in `group/advisor` and `group/chatgpt` are model preferences,
not separate quota pools, and the two fail together when that account is
exhausted. MiniMax M4 leads `group/advisor`; API Astra and API Sol/Terra are
later fallbacks. Drain does not return to an earlier member until the stay
rule allows it, so after a provider reset a drained route can keep serving
from its later member for a while. For native advisor pairs the advisor runs
only at the shared checkpoints and handles planning on the same route, so
keep routine review brief and deliberate. OpenCode and Codex Magpie instead
run their main session on that route and delegate bounded work to the
workhorse child.

Keep small routine changes on the executor route. For substantive work, send a
short brief per checkpoint. Reuse a native review of the same evidence. In
OpenCode and Codex Magpie, keep the main session on the advisor route for
planning and integration and delegate bounded edits and tests to the workhorse
child. See the [client guide](../deployment/agent-payload/COLLABORATION.md#choose-the-worker-and-reviewer)
for session selection and fallback.

Each client has one route its own sessions run on and a second route its
supervision pair names. `supervision.tsv` decides the direction from the
mechanism. Native advisors and reviewer children keep the workhorse executor
and send checkpoints to `group/advisor`. Orchestrators (OpenCode and the Codex
Magpie profile) run the main session on `group/advisor` and delegate work to
`workhorse` children on `group/workhorse`. Planning, review, verification and
repeated hard failures stay on the advisor route. The advisor route is visible
and picked for every Magpie-wired agent, including the route-only clients, so
every agent can reach the strong tier deliberately.
Two clients have a native mechanism and this deployment writes both.

**MiniMax Code** runs its own advisor on the live session: the four scalars
described above, on `group/advisor`. The advisor mode is `tool`, so the
executor consults it at the shared checkpoints rather than paying for an
automatic review every ten steps and before every final reply. The client owns
the `reviewEverySteps` interval, which the merger preserves for a device that
opts back into proactive mode.

**Claude Code** exposes the same idea as one field. Magpie owns the write:

```bash
magpie claude advisor group/advisor   # what the apply runs
magpie claude advisor default         # the rollback
```

The CLI validates the route against the gateway before it writes anything —
`magpie: magpie has no routing group group/advisor` is the refusal a device
without the group gets — and it records `advisorModel` in
`~/.claude/settings.json` beside the advisor tool flag, which it removes again
on `default`. The deployment reads the file back and fails the apply if the
route did not take. Magpie appends its context suffix to a model value
(`group/advisor[1m]`, `[200k]`), so the comparison strips one trailing bracket
group: the same route under another suffix is not a change, and it writes
nothing when the route already matches.

Four clients use a separate [one-shot consultation](#one-shot-consultation). Kimi Code
and Qoder could carry a reviewer child agent, but neither is wired to
the gateway today, so enabling a pair for them would point at a route their
sessions cannot reach. Pi and DSH hold one model per session. Their rows stay
`enabled=no`, and the catalog does not pretend otherwise: an enabled row whose
mechanism has no adapter stops the apply by name before anything is written,
and `status` reports it as `unimplemented`.

OpenCode runs as an orchestrator. Its main session is wired to `group/advisor`,
and the `workhorse` subagent record in `~/.config/opencode/opencode.jsonc`
pins delegated work to `magpie/group/workhorse`. Title, summary, compaction,
explore and general stay on `magpie/group/workhorse`; Build and Plan stay
unpinned and follow the session's manual choice. The record is written by the
client-settings merge only when the gateway migration runs. The merge retires
the older managed `supervisor` reviewer record while preserving customized
device records, and its own providers and model choices stay beside Magpie's.
The managed worker denies further delegation (`task: deny`) and keeps edits and
commands inside the assigned scope. The [CLI check](../tests/test_magpie.py)
inspects the effective permissions with `opencode debug agents --standalone`.

Codex has no native advisor: a synthetic run against Codex 0.175.0 in a fresh
`CODEX_HOME` found no advisor setting or command, and the guardian reviews
approval requests rather than the session's work. What Codex has is the
workhorse child definition: `~/.codex/agents/workhorse.toml` registers a
`workhorse` role whose `model` the spawn pins (`group/workhorse`), and the
advisor main session delegates bounded work to it. The payload copier writes
that one file, under the agent-definition ownership rules, only while the
codex row is enabled; it recovers a previously managed retired definition such
as the old `supervisor.toml` into its recovery batch. The deployment writes
nothing into `~/.codex/config.toml`, so its content guard still passes. Two
limits are the client's, verified in the same run. A spawned child inherits its
parent session's provider, and a `model_provider` key in the definition is
ignored, so the workhorse route resolves only in a session whose provider
serves it — a `codex -p magpie` session. In a plain subscription session the
spawn would carry `group/workhorse` to that provider and fail upstream. The
pair's main session is the wiring row's `group/advisor`: the magpie profile's
main loop is the strong route, and bounded work runs as the spawned workhorse
child. The profile pair stays unbuilt for the reason ticket 06 recorded: a
second `-p` profile would need a second copy of the gateway credential Magpie
owns, and the deployment does not invent one.

Each enabled pair needs more than a client setting. Both routes must be in the
agent's `visible.tsv` row and its `picked.tsv` list, or the client cannot
resolve them. OpenCode's advisor failed live with `Model unavailable:
magpie/group/advisor` while the record pointed at the route, because the
advisor group was in neither list; after all agent catalogs gained it (and the
same picked entry for Claude Code, whose server-side advisor had answered
with visible coverage alone), OpenCode's child resolved its route under the
`magpie` provider, Claude Code's advisor tool returned its check, and Codex's
spawned child resolves the workhorse route in a `codex -p magpie` session.

`status` prints one line per catalog row:

```text
supervision|claude|group/workhorse|group/advisor|native-advisor|on
supervision|minimax|group/workhorse|group/advisor|native-advisor|on
supervision|opencode|group/advisor|group/workhorse|orchestrator|on
supervision|codex|group/advisor|group/workhorse|orchestrator|on
supervision|pi|group/workhorse|-|route-only|gated
```

`on` means the live client holds its second route: the native advisor, the
reviewer child, or the orchestrator's worker child. The two route columns are
the main session route and that second route. `gated` means the catalog row,
the wiring row, or the selection leaves the pair alone, and `drift (<live>)`,
`unreadable`, and `unimplemented` fail the status. The line never prints a
value read from a client configuration. The separate `wiring|` lines check the
main routes of Magpie-wired clients, so OpenCode and Codex Magpie report both
directions.

Two costs are worth stating. A native advisor draws from the same
subscription-first strong route as planning, so a busy review can spend the
accounts planning would use next; keeping the MiniMax advisor in tool mode and
using the shared checkpoints rather than automatic per-step review is what
keeps that balance. Orchestrator pairs invert the trade for daily turns: every
OpenCode and Codex Magpie main-session turn spends the strong `group/advisor`
route, while delegated work and automatic helpers spend the cheap workhorse
route. Native advisor pairs remain cheaper for routine turns because they keep
the main loop on the workhorse. The pair is declared per agent, so turning one
off is a catalog edit.

## Provider credentials

Magpie owns provider accounts and keys. The apply uses an existing provider
as it is and never passes a key to a command. The provider catalog's source
fields describe the device stores; the `providers` status command can check
whether those sources resolve without reporting their values. A provider with
`enabled=no` needs no credential: its key stays stored but unused while the
provider is switched off, and turning the switch back on restores its models.

### Switching a provider off

Edit only the `enabled` cell of one row in
[providers.tsv](../deployment/magpie/providers.tsv), from `yes` to `no` or
back, then apply (`dotfiles-magpie apply`, or the bootstrap's `magpie-apply`
step). For example, the Kimi subscription's row is:

```text
kimi-code-cn|kimi-code-cn|env:KIMI_CODE_CN_API_KEY|yes|no
```

The apply reads Magpie's own provider switch state and invokes `magpie
provider off <preset>` or `magpie provider on <preset>` only when it differs,
so repeating an apply writes nothing. It switches the provider off in the app,
removes the provider's direct picks and visibility names from Magpie's
`settings.json`, removes its model roles from the groups, and skips its
context specs. `status` fails when a disabled provider is still on or an
enabled provider is switched off; both say so on the provider line. A provider
that has never been provisioned is reported `disabled` without requiring its
key.

For an unprovisioned provider, `providers` and `status` report `unsafe` when
the source is a symlink, is unreadable, belongs to another user or allows
group or public access. They check the open file before parsing it. Use an
owner-only regular file (mode 0600). The probe returns only a status word.
An already provisioned provider stays under Magpie's control.

| Source | Store | Notes |
| --- | --- | --- |
| `codex-account` | a ChatGPT account Magpie reads | `magpie accounts codex --json`; the apply never runs `accounts add` or `accounts import` |
| `env:NAME` | `~/.config/dotfiles/magpie.env` | mode 0600, parsed and never sourced by a shell profile |
| `json:PATH:KEY` | a JSON store on the device | read only, by a dotted key path |
| `plugin-account` | a provider a pinned plugin serves | signed in with `magpie plugin login <provider>` or the app's Plugins page; optional, as `zed` is |

### Provisioning a missing provider

On macOS, Linux, and WSL, the pinned `magpie provider add` accepts a key as a
command-line argument, which other processes may see. The apply does not use
that interface for key-based providers. For a missing required provider used by
an enabled group, it stops before changing gateway settings, plugins, or
providers and names each preset to provision; a missing optional provider is
reported without stopping the apply.
Add the named presets using the TUI's masked key entry, then apply again:

```bash
magpie tui
```

For example, the Kimi Code China preset uses the plan key from
<https://www.kimi.com/code/console>. Do not put the key in a shell command or
argument. An existing provider remains untouched, and the credential-free
`codex-account` provider can still be added by the apply.

## Proxy behaviour

The gateway can use a device proxy for provider traffic; loopback traffic to
the gateway stays direct.

Use a bare HTTP, HTTPS, SOCKS5 or SOCKS5H endpoint. Apply rejects embedded
credentials, paths, queries and fragments before passing a proxy setting
to the CLI. Reports hide existing private proxy details without changing
the stored setting.

`MAGPIE_PROXY_URL` takes precedence, followed by an explicitly supplied
`HTTP_PROXY_URL`. Otherwise, a custom template `proxyUrl` is used as supplied.
The template's default `http://127.0.0.1:7890` is a placeholder: the apply
asks `with-proxy --print-url-if-available` for an explicit `PROXY_HTTP` or an
observed local listener, probing 7897 then 7890. A listening port does not
prove that it belongs to a proxy or can reach a provider. If no endpoint is
available, the apply preserves the existing gateway setting and reports that it
is unchanged.
The ordinary `with-proxy --print-url` retains its fallback for shell callers.
The gateway setting is written only when the selected endpoint differs.
During recovery, `dotfiles-host-up up` checks that the saved endpoint
matches the selected persistent proxy before reusing a healthy gateway.
A temporary deployment listener leaves the saved endpoint alone.

For a proxy on another port, set `HTTP_PROXY_URL` before deployment, or set the
proxy once by hand:

```bash
magpie settings set proxy http://127.0.0.1:7897
```

The deployment's own proxy instance is temporary: it starts with the
deployment and stops with it. A gateway that keeps that endpoint would reach
the vendors through a dead port, so the deployment writes it nowhere. Only the
exact URL the deployment started, while its `DEPLOY_PROXY_PID` is still
recorded, counts as that temporary instance. A proxy the device already runs
is preserved even on the deployment's usual ports (7890-7894): when the
deployment reuses one, `DEPLOY_PROXY_URL` names it but no PID is recorded, so
the apply writes it into the gateway like any other device proxy.

## Context windows and thinking effort

[The model-spec catalog](../deployment/magpie/specs.tsv) gives sized provider
models an explicit context and, optionally, the reasoning levels the gateway
offers. A row may name any model of a declared provider preset, whether or not
an agent picked it. Apply writes these before groups, so group windows are
calculated from the new member limits:

| Context | Models |
| --- | --- |
| 272,000 | GPT-6.3 Astra through ChatGPT and the OpenAI API |
| 500,000 | GPT-6.2 Sol, GPT-6.1 Sol and GPT-6.1 Terra through ChatGPT and the OpenAI API |
| 1,000,000 | DeepSeek V4.1 Flash, `-fast` and `-free` through OpenCode Go, DeepSeek Flash, MiniMax M3.1 Flash and MiniMax M4 through MiniMax |
| 400,000 | Zed GPT-6 Luna |
| 1,048,576 | Kimi K3.1 Pro and Kimi for Coding |

The catalog rows are `model|context|reasoning`. The third field is optional: a
comma list of levels from `none`, `minimal`, `low`, `medium`, `high`, `xhigh`
and `max`, or empty for the vendor's list. The four DeepSeek Flash rows
(`opencode-go/deepseek-v4.1-flash`, its `-fast` and `-free` siblings, and
`minimax-cn/DeepSeek-Flash`) set 1,000,000 tokens and `max`. Apply passes
`--reasoning <levels>` when the row names levels; an empty field clears any
narrowed device selection with `--reasoning auto`. Narrowing changes only the
reasoning levels agents are offered for that model; it does not otherwise
change what the provider serves.

The OpenAI API Astra price rises from $8/$40 to $16/$60 per million
input/output tokens above 272K. The explicit cap keeps that model in its
lower-price context band. API Sol and Terra use the same 500K context as
their ChatGPT-managed counterparts, reducing their previous 922K windows to
align capacity across providers. DeepSeek, MiniMax M3.1 Flash and M4 use
1,000,000 tokens. Magpie treats an explicitly set window as a full-window
choice: for a 1M model, Codex's catalog omits the lower
`auto_compact_token_limit` that would otherwise force compaction at 272K.
A separate provider or model compaction threshold still takes precedence.

The managed groups declare `context=smallest`. Its advertised and compaction
window is the smallest effective member window, including nested groups, so a
mixed route cannot promise capacity that a capped member cannot serve.
Advisor and chatgpt therefore have a 272K window, while auto-Astra has 272K and
workhorse has 1M.

A group member's `:effort` overrides the agent-wide effort for that member.
Astra is medium, Sol medium, Terra high, and DeepSeek, M4 and Kimi max in
their managed groups. `group/chatgpt` uses the OpenAI API provider before the
ChatGPT subscription provider: API Astra at medium, API Sol at medium and API
Terra at high, then subscription Astra at medium, Sol at medium and Terra at
high, then Kimi at max. `group/advisor` uses MiniMax M4 at max, subscription
Astra at medium, API Astra at medium, Sol at medium and Kimi at max. Workhorse
uses MiniMax DeepSeek at max before OpenCode Go DeepSeek at max. A member with
no suffix follows the agent default.

The fifth field of [wiring.tsv](../deployment/magpie/wiring.tsv) sets the
agent default for direct model picks. Claude Code, Codex, OpenCode, Pi and
DSH use `max`; Magpie writes Codex, OpenCode and DSH through their `effort`
fields, while the client-settings merge writes Claude's
`CLAUDE_CODE_EFFORT_LEVEL` and Pi's `defaultThinkingLevel`. The workhorse
entry in Pi's `modelThinkingLevels` also pins that route to max. DSH TUI inherits
DSH. Group member overrides take precedence over this default.

Magpie has no per-model default-effort setting for an arbitrary provider.
Consequently, direct Astra picks follow the agent default, rather than the
medium default of the managed Astra groups; select `group/advisor` or
`group/auto-gpt-6-astra` for a guaranteed medium Astra
request. MiniMax Code exposes only its `model` field to Magpie, not `effort`,
so managed M4 and other group routes guarantee max while direct picks retain
the client default.

`status` prints `spec|<model>|<tokens>`, `reasoning|<model>|<levels>`,
`group-context|<group>|<policy>` and `effort|<agent>|<level>`. A missing
model-owned context, a reasoning selection that differs from the catalog (or a
narrowed selection where the catalog row leaves the vendor list), a changed
group window policy, or an effort mismatch fails the check. Level lists
compare without regard to order. A standalone apply updates Magpie-owned
fields; the full deployment additionally merges Claude and Pi's repo-owned
settings.

## Group semantics

The [group catalog](../deployment/magpie/groups.tsv) gives the candidate order,
and [the model catalog](../deployment/magpie/models.tsv) gives available
fallback model IDs. Use `dotfiles-magpie status` to inspect the deployed routes.

The permission classifier uses a group so it can fall back when a provider
account is exhausted. An isolated auto-mode check on this Mac reached that
route through Magpie. Verify the route on each device before applying because
classifier outages deny checked actions. Advisor and the other managed strong routes share
some provider accounts, so concurrent review can consume their shared quota.

The four GPT routes are each named once. Three belong to the gateway and the
deployment only offers them; the fourth is a group the deployment owns. The
gateway's routes keep the ids it publishes, and the deployment names them in
the pickers under those ids, so a picker entry is always an id the gateway
serves:

- `auto/gpt-6.1-sol`: codex → openai → zed, all medium
- `auto/gpt-6.1-terra`: codex → openai, both high (the Zed Student plan refuses Terra)
- `auto/gpt-6-luna`: codex → openai → zed → opencode go, agent effort
- `group/auto-gpt-6-astra`: Codex 6.3 Astra → OpenAI 6.3 Astra, both medium; each
  provider falls back to its older GPT-6 Astra when it is available

`deployment/magpie/families.tsv` declares the three gateway routes: the name
`magpie visible` reports for each, the model id the gateway publishes for it,
the provider presets that currently expose a model on it, and what the route
is. The deployment offers them in the pickers and never writes their routing,
because the gateway owns it. The Sol, Terra and Luna routes are the gateway's
own, and the ids the deployment used for them (`group/auto-gpt-6-1-sol` and its
two siblings) are not model ids the gateway serves: the gateway resolves those
names to its routes and publishes them under the ids above.

The Luna route holds members Codex, OpenAI and OpenCode Go do not currently
expose; Zed is the provider whose switch currently keeps it published. Its
catalog provider column therefore names Zed, and turning Zed off hides the
`auto/gpt-6-luna` route from picks and visibility, reports
`route|auto-gpt-6-luna|disabled` in status, and does not fail the apply.
Turning Zed on restores the route without another catalog edit. The deployment
does not own that route, so it neither repairs nor reports its membership; the
status reports an active route itself, and reports a group that holds an
unserved member when the deployment owns that group. The remaining groups are
available to the catalog's five agents; only the default differs. The picked
list puts the preferred provider-prefixed models beside the
groups, so a failed route can be replaced by an exact provider/model on
the spot. A group member's `:effort` fixes the reasoning for that route; a
directly picked model uses the agent default described in
[context windows and thinking effort](#context-windows-and-thinking-effort).

The template sets `model: opus` and maps every tier — Fable, Opus, Sonnet,
Haiku, the legacy small-model alias, and the auto-mode classifier — to
`group/workhorse`, the cheap executor; the strong model reviews through the
native advisor on `group/advisor`. Subagents inherit their parent model
unless the device sets its own override. Claude Code accepts the `opus` alias
and resolves it through `ANTHROPIC_DEFAULT_OPUS_MODEL`, so the gateway receives
the group.
Do not pick a bare `group/<id>` in `/model`: Claude Code rewrites an
unrecognized main model to a bare alias. A bare alias without the tier
mapping names an Anthropic model the gateway does not serve. Claude Code may
save its own alias (`sonnet[1m]`) after a run and append `[1m]` to a tier; the
sonnet tier still maps to `group/workhorse`, and Magpie strips the marker.

A model role contributes the first candidate the gateway serves. `group/<id>`
stays a reference: the apply validates the referenced group's members but
passes `group/<id>` to Magpie, so that group keeps its own routing and listed
setting. A group with an unresolved member is left alone rather than created
with a missing member.

### DSH compaction

Magpie's CLI owns DSH's compaction model field. The deployment reads and sets
it only through `magpie dsh compact_model` and never edits
`~/.dsh/profiles/*/cordis.patch.yml`, so the field stays Magpie's and the DSH
profile keeps its operator-owned content. The apply backs up the previous
value before writing a new one and leaves it byte-for-byte when the choice is
already correct.

DSH compaction uses a fixed lightweight route, `group/workhorse` (the
`MAGPIE_DSH_COMPACT_TARGET` in `deployment/magpie.sh`), independently of the
group the enabled `dsh` wiring row starts its sessions on. Moving the DSH
session to a different tier must not drag background summarisation up with it,
so the wiring row is a gate, never the value. The field is set only when the
`dsh` row in `deployment/magpie/wiring.tsv` is both enabled and Magpie-owned;
a parked, inherited, or repo-owned row leaves it alone. A bootstrap agent
selection that leaves `dsh` out also leaves its visibility, picked models,
wiring, and compaction field alone. The recorded wiring omits DSH in that case,
so a later selection including `dsh` wires it normally. Status reports DSH as
excluded using the last applied selection instead of treating its unchanged
settings as drift. A standalone apply,
such as `dotfiles-magpie apply`, declares no agent selection and keeps the
wiring row as its gate.

A read the deployment cannot parse is not an unset field: the getter fails
closed unless the CLI reports `default` or a `magpie/<provider-or-group>/<model>`
choice, so an unreadable answer never turns into a guessed setting.
`dotfiles-magpie status` reports the live field, not the recorded
`dsh-compact` intent: it prints `dsh-compact|group/workhorse` when the field
matches the fixed target, `dsh-compact|drift (<value>)` when it holds a
different value (including `default` when unset), and
`dsh-compact|unreadable` when the getter answer cannot be parsed. Drift or
unreadability fails the status; a gated field prints no compaction line. The
gateway applies the override only to requests it classifies as DSH compaction;
a rejected or unavailable route falls back to the original request, and the
setting alone does not prove that any request used a cheaper model. Runtime
routing is not verified here: the fixture drives a fake CLI and a loopback
gateway, so these checks prove the field and its preservation, not how a real
compaction turn is served.

## Rollback

When gateway migration needs a backup, a full bootstrap saves the client files
as they were before deployment changed them. The temporary snapshot is removed
when bootstrap exits. The backup is stored at
`~/.local/state/dotfiles/magpie/backups/<UTC>/` at 0600; the newest ten are
retained:

- `~/.claude/settings.json`
- `~/.pi/agent/settings.json`
- `~/.pi/agent/models.json`
- `~/.codex/config.toml`
- `~/.codex/auth.json`
- `~/.codex/magpie.config.toml` and `~/.codex/magpie-models.json`, when present
- every `~/.dsh/profiles/*/cordis.patch.yml`
- `minimax/config.yaml`, MiniMax Code's configuration
- `dsh-compact-model.txt`, the previous compaction model (0600)
- `optimization.tsv`, the previous served-model contexts, reasoning selections,
  existing-group window policies and agent efforts changed by the model
  optimization (0600)

`optimization.tsv` contains model IDs and settings, never provider credentials
or a copy of Magpie's `providers.json`. Its model row is
`model|<provider/model>|<tokens>|<yes|no>|<levels>|<yes|no>`: restore the
context with `--context <tokens>` when its own field is `yes` and
`--context auto` otherwise, and the reasoning with `--reasoning <levels>` when
its own field is `yes` and `--reasoning auto` otherwise, in one `magpie model
spec <provider/model>` command. A group row is `group|<id>|<policy>`; restore
it with `magpie group set <id> context=<policy>`. An effort row is
`effort|<agent>|<level>`; restore Codex, OpenCode or DSH with `magpie <agent>
effort <level>`, using `default` when the field was previously unset. Restore
Claude and Pi from their settings backups instead. The record covers only the
optimization fields, not a general group or provider rollback.

To roll back a compaction choice, read `dsh-compact-model.txt` first. The
record may be blank, which means the previous field was unset: the pinned
CLI's `internal/cli/main.go` maps `default` to an empty field and the DSH field
setter clears it. For a blank record run `magpie dsh compact_model default`
to clear the override; for a non-blank record pass the recorded
`<provider-or-group>/<model>` ID to `magpie dsh compact_model
<provider-or-group>/<model>`. The DSH profile itself is never rewritten.
To roll the advisor back, restore `minimax/config.yaml` from the backup. For a
device that had no configuration before the apply, remove Magpie's entry with
`magpie minimax-code default` and turn `advisor.enabled` off. Magpie's entry is
its own: the deployment never rewrites it and the rollback never edits it.
To roll back other files, restore the affected file from its protected backup,
retaining private permissions. A newly created Magpie Codex profile has no prior
file to restore: reconcile only the deployment-created profile/catalog and its
recorded ownership, preserving the base config, authentication, and all session
files. The separate profile's scope is Magpie's own preference: `magpie codex
scope` reads it, and `magpie codex scope default` puts the ordinary Codex
integration back in charge of what Magpie writes. The pinned CLI refuses that
change while the profile is wired, so the profile is disconnected first:
`magpie codex default` removes the generated profile and catalog, and `magpie
codex scope default` then returns the ordinary integration. Removing the
Magpie provider definition makes its threads unavailable until that definition
returns; it does not convert them to subscription threads.
The deployment never intentionally writes the base Codex configuration or
authentication. Every apply compares the parsed content of both before and
after the changes, so a configuration the device rewrote into another layout
is the same configuration and is not reported as a change; a real change
aborts the run and keeps the backup. The comparison needs a `python3` with
the standard library's `tomllib` module; without one the run falls back to
the byte digest, which is stricter, and says so once.
The parsed value keeps its types: a TOML date, a TOML time and a TOML
datetime are not the strings that spell them, at any path in the
configuration, so a changed type is a changed configuration. The
comparison stays insensitive to the layout, so the key order and the
formatting of an unchanged configuration never read as a change.
`~/.local/state/dotfiles/magpie/state.tsv` records what the last apply did:
the providers, the groups with their model order, the
wiring, the proxy, the DSH compaction group, and the Codex guard verdict.

A refused collision is not a rollback: the deployment leaves the file it found
as it is, so a profile or catalog with another name, a linked path, or a home
that is not a directory is still the device's own file after the refusal.

## Other platforms

Windows bootstrap plans and installs the pinned Magpie CLI by default,
but does not start or wire a gateway, configure providers, or migrate clients.
The Unix engine and catalogs stay out of the Windows home, and
`dotfiles-magpie` is unavailable there. Claude Code and Pi retain their
device-owned endpoints and models. The Windows CLI changes have not yet passed
PowerShell or native Windows verification; see `docs/WINDOWS_DEPLOYMENT.md`.

The separate [Windows collaboration command](COLLABORATION_HOST.md#windows-x64)
adds the desktop app and checks a local gateway for Orca. It leaves an
existing CLI process and Windows startup settings alone.

## The command

```bash
dotfiles-magpie apply       # apply the catalogs to the local gateway
dotfiles-magpie status      # gateway, proxy, plugins, providers, groups, visibility, guard
dotfiles-magpie routes codex  # installed catalog intent without a gateway request
dotfiles-magpie ask verify    # preview one consultation without reading stdin
dotfiles-magpie providers   # the provider catalog and its credential sources
dotfiles-magpie test        # one tiny completion per model role
dotfiles-magpie test conductor.deepseek   # one role
dotfiles-magpie start       # start the native gateway and wait until it answers
dotfiles-magpie stop        # stop the gateway this deployment started
dotfiles-magpie install     # install the pinned native CLI release
```

`status` is read-only and exits non-zero when a required piece is missing.
It reports the ChatGPT allowance as `allowance|chatgpt|<share> left|resets
<time>`, the live MiniMax Code advisor as
`advisor|minimax-code|on|custom_provider:magpie/group~advisor` (or a drift
with the key paths that differ, or `unreadable`; both fail), and reports a
routing defect as a finding: a group the gateway does
not publish as `group/<id>`, a group that holds a member the gateway does not
serve, and a gateway route the deployment offers under an id the gateway does
not publish. Each finding fails the status, because a picker that offers a
route the gateway cannot serve is a silent failure.
`providers` prints the catalog with the state of each credential source and
never a value; a switched-off provider's credential cell is `disabled`.

`apply` runs the same engine as the deployment step and wires the
Magpie-owned agents. The repo-owned Claude Code and Pi settings migrate
through the deployment's client-settings merger, which the standalone
command does not carry; it reports that it leaves them to the deployment.

### One-shot consultation

`dotfiles-magpie ask work|plan|blocked|verify` previews the route and
purpose locally. Use the installed command from an account on a supported
Unix host. Confirm the route and the content approval before using
`--send`. For example, a client that needs an independent review can run
the following with a short, manually prepared, sanitized text file.

```bash
dotfiles-magpie routes dsh-tui
dotfiles-magpie status
dotfiles-magpie ask verify
dotfiles-magpie ask verify --send < approved-brief.txt
```

`work` selects the workhorse. `plan`, `blocked` and `verify` select the
unified advisor route. Aliases `mcode` and `minimax-code` resolve to
`minimax` for route inspection. `dsh-tui` resolves to `dsh`. Asking works
independently of the caller's session. It does not move the session, change
settings or grant repository tools.

The sender accepts up to 32 KiB of UTF-8 on stdin to bound the input.
It asks the local gateway once with an output budget of 2,048 tokens.
The gateway forwards the brief to a provider, which can consume quota.
There is no automatic retry by the command. A remote failure or incomplete
answer exits nonzero. Inspect status before considering another request.

`status` checks the membership, order, effort and routing settings of
the three automatic groups against the installed catalogs. `ask --send`
refuses an unpublished or drifted route, including an old API fallback.
Refresh the deployed catalogs and gateway through the authorized deployment
path before relying on the new policy.

### `dotfiles-magpie test`

`test [role…]` sends one completion to each requested model role, or to every
role in `models.tsv` when none is named. A role whose candidates all belong to
a switched-off provider is skipped by the default run; naming it explicitly
reports `provider is switched off`. A role is tested through the **first
candidate the gateway serves**, resolved from `GET /v1/models`, so OpenCode Go
is tested through `opencode-go/deepseek-v4.1-flash` and never through its
Gemini API. Each role gets one short turn against
`/v1/chat/completions` with `Authorization: Bearer magpie`.

The report is one line per role:

```
role|model|state|detail
conductor.deepseek|opencode-go/deepseek-v4.1-flash|ok|412
```

`detail` gives the round-trip in milliseconds on success and the HTTP status
on request failure. A transport failure can return `http 000` or `http none`.
Provider error bodies can echo credentials, so the report omits them.
The command exits non-zero when any role fails, and an
unknown role fails by name before anything is sent. It never runs
`magpie provider test`: a provider-level probe reports the provider's own
endpoints, and the routers hold specific models of it.

The check costs one short turn per role — a handful of tokens against each
provider in the chain, no streaming, no tools.

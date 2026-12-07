# Herdr

Herdr is a terminal workspace manager for coding agents: persistent sessions,
workspaces, panes, and recognized agent state over a socket API. It is one
transport among several; the one-shot CLI is the default, and tmux or zellij
cover most interactive needs without a socket API. Herdr is optional; when the
deployment installs it, the binary is managed as a common tool.

## Install and update

Herdr is a managed common tool: `deployment/common-tools.tsv` pins `herdr` and
the deployment installs it through Pixi with the other common tools. An
ordinary apply repairs the accepted installation; an explicit deployment
update advances the pin. Do not run `herdr update` on a managed host: it would
replace the Pixi-owned binary behind the deployment's back.

```bash
herdr --version
herdr status            # the running server is observed separately
```

The running server is not restarted by an ordinary apply or update. Its panes
and sessions stay alive; `herdr server stop` is an explicit operator action.

## Theme and agent rows

Herdr uses fixed Catppuccin Mocha. The custom surface tokens are crust
`#11111b` for the sidebar, surface2 `#585b70` for `active_row_bg`, overlay0
`#6c7086` for `selection_bg`, rosewater `#f5e0dc` for the focused text, and
mauve `#cba6f7` for the accent.
`active_row_bg` highlights the focused agent/workspace row; `selection_bg`
highlights the Navigate-mode cursor. Each therefore sits one step lighter than
the row it replaces, so the selected row reads at a glance instead of blending
into the list. Agent status uses distinct symbols, and the
sidebar shows agent kind plus state on the first row and workspace/tab on the
second. This styling belongs to Herdr's chrome; pane applications keep their own
colors.

Client integrations are installed by Herdr:

```bash
herdr integration status
herdr integration install codex
```

## The deployment installs the integrations

Herdr owns the integration bytes; the deployment owns the trigger, the
ordering, and the check. After the agent step and before the final
client-settings merge, the deployment maps every selected managed agent to its
Herdr kind, reads `herdr integration status`, and runs
`herdr integration install <kind>` for the kinds that are missing or outdated.
A current integration is left alone, an agent outside the selection is never
passed to Herdr, and the deployment never writes an integration file itself.
The step runs in a full deployment and in `--agents-only`, never in
`--apply-only`. A host without Herdr completes the deployment with nothing to
do.

The kind of each agent is a column of the provider catalog
(`deployment/agents/providers.tsv`), and `deployment/agents/herdr-kinds.tsv`
lists the kinds a record may name. `qoder` uses the kind `qodercli`; MiniMax
Code and CodeGraph have no kind and are never passed to Herdr.

How each managed agent reaches Herdr:

| Agent | Herdr kind | State source |
| --- | --- | --- |
| kimi | `kimi` | its integration reports `working`, `blocked`, and `idle` |
| pi | `pi` | its extension reports state and the session path |
| opencode | `opencode` | its plugin reports state and the session id |
| claude | `claude` | Herdr reads the screen; the hook reports the session |
| codex | `codex` | Herdr reads the screen; the hook reports the session |
| qoder | `qodercli` | Herdr reads the screen; the hook reports the session |
| minimax | none | the managed `mcode-herdr-report` hook |
| dsh, dsh-tui, codegraph | none | no Herdr support; the pane stays a plain terminal |

DSH can import Claude Code or Codex hook configurations through experimental
plugins, so a reporter for `dsh-tui` would build on those; the deployment does
not enable them today.

`~/.local/bin/dotfiles-herdr-status` owns Herdr's status vocabulary. It reads
`herdr integration status` once and prints one `<kind>|<state>` line per
requested kind, where the state is `current`, `outdated`, `missing`,
`unsupported` (Herdr does not know the kind), or `unavailable` (Herdr is not
installed). The deployment, `dotfiles-agents status`, and
`dotfiles-agent-health --clients` all read that vocabulary, so the three
reports agree.

`dotfiles-agents status` reports the state of every selected agent in a
`HERDR` column, and `dotfiles-agent-health --clients` reports the same drift
as a warning without failing the check: integration drift affects restore and
resume, not launch.

The deployment records the observed state in
`~/.local/state/dotfiles/herdr.tsv` as `agent|kind|state` rows.

## MiniMax Code under Herdr

Herdr has no integration kind for MiniMax Code, so the managed
`~/.local/bin/mcode-herdr-report` hook reports it as a custom agent, following
Herdr's own guide for agents that support Herdr themselves:

- It holds the pane under the source `mcode`, which is not one of Herdr's own
  `herdr:` sources, so the reported agent is `mcode` in the sidebar and in
  `herdr agent list`.
- It reports `working`, `blocked`, and `idle` only when the state changes.
- `idle` is reported only after the session settles. A queued message, a
  resumed turn, or a running subagent keeps the session working, so a turn that
  continues does not raise a finished notification.
- A permission request reports `blocked` with the tool that needs the
  decision, and the next tool or prompt returns it to `working`.
- Every state report carries `mcode --session <id>`, so a Herdr server restart
  reopens the same MiniMax Code session in the same pane.
- Logging out releases the pane; a cleared or resumed session is replaced in
  place.

The hook environment is sanitized, so the reporter reads `HERDR_PANE_ID` and
`HERDR_SOCKET_PATH` from the session process that spawned it and reads nothing
else from that environment. Each invocation appends one line to
`~/.minimax/v2/hook-data/user/mcode-herdr-report.log`. Background shell tasks
are invisible to the lifecycle hooks: a turn that ends while one is still
running reports `idle`, and the session reports `working` again when the task
notification resumes it.

The permission recorder runs beside this reporter in the same managed hooks
file, outside a Herdr pane as well, and keeps the device's permission history.
See [MiniMax Code permission history](MCODE_PERMISSIONS.md) for its records,
outcome mapping, secret policy, and the never-deny invariant.

## The generated Herdr skill

Herdr ships its own skill for the agents it drives. When Herdr is present, the
deployment generates it from `herdr --skill` into the shared tree at
`~/.agents/skills/herdr/SKILL.md` and refreshes it when the installed binary
changed; unchanged bytes are never rewritten. The skill is generated, not a
catalog pin, so it is recorded in
`~/.local/state/dotfiles/generated-skills.tsv` as `name|root|generator`. The
skill pruning step reads that record and leaves the generated skill alone.

The generated skill belongs to the managed tree, so the step refuses a symlink
at `~/.agents/skills/herdr` or at `SKILL.md` and names the path it refused
instead of writing through the link. A failed directory creation or write
fails the deployment step, so a tree without the generated skill is never
reported as a successful deployment. A host without Herdr, or a Herdr that
produced no skill bytes, still skips the step and succeeds.

The same generated bytes reach every other managed copy root, so Claude and
MiniMax discover the skill as well. The copy never writes through a device
entry: a symlink or a file at the skill path is preserved and reported. Each
root is recorded in `~/.local/state/dotfiles/generated-skills.tsv` with its
own `name|root|generator` row, so the pruning step leaves the generated
skill alone in every root.

## Collaboration use

Only use Herdr from inside a Herdr pane. The check is:

```bash
test "${HERDR_ENV:-}" = 1
```

Outside that, do not inspect or control a session; use the one-shot client
commands from the shared instructions.

Typical flow, with one agent per worktree:

```bash
herdr worktree create --cwd . --branch task/review-a
herdr pane split --current --direction right
herdr agent start reviewer --kind pi --pane <pane-id>
herdr agent prompt reviewer "Review the diff; report findings only."
herdr agent wait reviewer --until idle --timeout 600000
herdr agent read reviewer
```

Rules that follow from the CLI:

- `agent start` requires an existing idle shell pane; it never creates layout.
- Supported kinds include `pi`, `claude`, `codex`, `kimi`, `opencode`, `qodercli`,
  and others. MiniMax Code is not a kind: run `mcode` as a pane command.
- Wait on `idle`, `done`, `blocked`, or `unknown` with `agent wait`; do not poll
  with sleeps. `unknown` is not proof of completion.
- Use `agent read` for output. Titles and badges are hints.
- Give each concurrent agent its own worktree; two agents in one checkout
  collide.
- Keep delegation at depth one: a Herdr-started agent must not start further
  agents unless the task asks for it.

## Codex under Herdr

Codex can run hooks in its shared app-server daemon, which
retains the environment of the pane that first started it. Under Herdr that
pane identity is wrong, so every Codex session is reported to another pane and
cannot be resumed with the right command. Inside interactive Herdr shells,
`codex` resolves to `codex-herdr`: it checks `dotfiles-agent-health --codex`,
then runs `with-proxy --if-available codex --no-daemon`, so hooks stay in the
pane process. `--if-available` is what makes this safe on a host with no proxy:
the launcher then drops inherited variables instead of pointing Codex at a port
nothing serves. The narrow health check behind that gate skips the legacy
proxy readiness (the Mihomo controller and its U.S. egress) for the same
reason, and keeps the Herdr and Codex checks; the strict default and
`--before-restore` checks still require the proxy stack.

The launcher owns the endpoint decision, so the wrapper asks it whether it
answers `--if-available` before it uses the option: a launcher that does not
know the option would exec it as a command and fail. A launcher that cannot
answer keeps the plain proxied route it had before the flag existed, which is
the case on a legacy tree that keeps its own `with-proxy`. The narrow health
set keeps the proxy readiness for such a launcher, because its launch always
proxies and therefore depends on the proxy stack.
`with-proxy codex` resolves the executable on PATH and bypasses the shell
function. Both managed Unix `codex` launchers therefore supply `--no-daemon`
when their input and output are a Herdr terminal. This keeps SessionStart
reports attached to the launching pane for both fresh and resumed threads.
The managed SessionStart hook saves an explicitly proxied conversation as
`codex-herdr --with-proxy resume <id>`. Herdr replays that command through
`with-proxy dotfiles-codex-resume --no-daemon <id>` using the proxy endpoint
on the current host. A normal `codex-herdr` launch and an explicit
`with-proxy --if-available` launch retain their optional proxy.
In a Herdr terminal, `with-proxy codex resume <uuid>` and its `-C` or
`--cd` forms also reach the managed resume command. An explicitly resumed
thread can therefore be saved before its first turn, including when the
caller provides the working directory.
An explicit `--remote` still selects the caller's app server. Launches outside
Herdr and commands with redirected input or output keep their original argv.

The launcher has two routes, and they stay distinct. A fresh launch keeps the
plain route above: it starts a new session, so the configuration of the device
selects its provider. A restore resumes a thread that saved its own provider,
model, and reasoning effort, and Codex refuses a resume whose thread saved
another provider than the current configuration selects. A restore therefore
runs through the managed resume command, which carries provider definitions
only and selects nothing:

```text
codex-herdr resume <id>  ->  with-proxy --if-available dotfiles-codex-resume --no-daemon <id>
```

A launcher that cannot answer `--if-available` receives the plain form of
both routes, `with-proxy codex --no-daemon` and
`with-proxy dotfiles-codex-resume --no-daemon <id>`.

The resume also pins the directory the thread recorded. Codex asks which
directory a resumed thread should use when that directory differs from the
current one, and its picker waits for an answer: a restore runs headless, so
nobody answers it and the thread stays on the picker instead of resuming. The
directory comes from Codex's own thread state, read-only, and only the
directory is taken from it. A caller that names a directory with `--cd` keeps
that choice. When the thread is found, the managed resume command also reports
its ID to Herdr immediately. This keeps an idle restored pane recoverable
before Codex runs its first SessionStart hook.

Both routes keep the health gate, the proxy gate, and the in-process app
server, so the hooks of a restored session still report to the pane that
restored them. See
[the resume layer](adr/0015-neutral-codex-resume-layer.md) for the guarantee
the command carries.

The restore route needs the managed resume command, so the launcher and that
command are refreshed together: a targeted codex update restores the launcher,
the hook script, and `dotfiles-codex-resume` itself, because a launcher
without it cannot resume a thread and a command that predates the
`--no-daemon` passthrough refuses the option the launcher passes. The update
reaches those managed files only: the device's own Codex settings keep their
own values, its own credentials are never written, and its own hook commands
keep their place in the group.

`~/.codex/herdr-codex-resume.sh` is a custom SessionStart hook beside the
Herdr-installed `herdr-agent-state.sh`. It reports the thread ID and the
required or optional proxy mode, so a workspace restore keeps the health gate, proxy, and
`--no-daemon`. The script is managed, but `~/.codex/hooks.json` is device-owned;
register it once after `herdr integration install codex`:

```bash
dotfiles-codex-herdr install
```

The deployment runs that registration after every codex integration install or
reinstall, because Herdr rewrites the hook file when it reinstalls. The final
client-settings merge runs after the Herdr step, so the merge preserves both
the Herdr entry and the managed resume hook.

The installer reconciles at command granularity. The managed command is the
one that runs the managed hook script, and only that command is replaced: a
group that carries a device command beside it keeps its own commands, its own
metadata, and its place in the list, and only a group that held nothing but
the managed command disappears. Herdr's own entry and every other hook event
are untouched. The managed entry is placed last so its resume argv wins, and
a registration that finds it there already writes nothing. The managed
command is the exact invocation of the managed script of this home: the
location decides what a stored command runs, so a command that names another
home's copy, that only mentions the script, or that runs a file beside it
(`herdr-codex-resume.sh.backup`), is a device command and stays. The
invocation has to be complete and simple — the script alone, or the script
under `bash` or `sh`, with no extra argument and no operator — so
`bash "$HOME/.codex/herdr-codex-resume.sh" --resume-all` is a device command
too. A device may store the location of that same script with the path
spelled another way — `$HOME/.codex/…`, `~/.codex/…`, or the expanded path
of its own home — and those are the managed command.

The spelling decides what the shell runs, so a placeholder counts only where
the shell expands it: `$HOME` inside double quotes or unquoted, and a leading
`~` unquoted. A single-quoted placeholder, an escaped placeholder, and a
quoted `~` are literal, so they name a script of the working directory
instead of the managed one, and a command that carries one is a device
command and stays. An absolute path of this home needs no expansion, so every
quoting of it — bare, double-quoted, or single-quoted — is the managed
command. For reference, the entry is:

```json
{"hooks":[{"type":"command","command":"bash \"$HOME/.codex/herdr-codex-resume.sh\"","timeout":5}]}
```

The same command reports and removes the registration:

```bash
dotfiles-codex-herdr status
dotfiles-codex-herdr remove
```

`remove` takes the managed command out of the SessionStart groups and keeps
the device's own commands, their metadata, and the other hook events.

Codex asks for hook trust once; approve it or the override is skipped.


## Worktree persistence

Herdr creates task worktrees under `worktrees.directory` (the repo config,
shipped with the developer bundle, pins the default `~/.herdr/worktrees`). Keep
that root on persistent storage: managed hosts use `~/.herdr` in their home; the
legacy T9K host links `~/.herdr` into `/t9k/mnt/joey/SHELL` through
`deployment/legacy/home-links.tsv`. Never create a task checkout under `/tmp`;
commit, merge, or archive the branch before closing a workspace. See the
worktree persistence rule in the shared agent instructions.

## Preflight

Before a restore, or when a pane cannot reach its provider, run
`~/.local/bin/dotfiles-agent-health`. The full check covers Mihomo, U.S.
egress, the Codex app-server daemon, Herdr, and CodeGraph.
`--codex` narrows it to the Codex launch path (no CodeGraph), `--clients`
reports client binaries, config paths, and the Herdr integration drift,
and `--probe` adds one paid Codex model round trip. After a reboot,
`dotfiles-host-up up` chains the same dependency order and `up --restore`
starts the saved Herdr session. See
[agent health](AGENT_HEALTH.md) and [host bring-up](HOST_UP.md).

## Verified here

On the workstation (herdr 0.9.4, server running):

```bash
herdr status
herdr agent list
herdr pane list
herdr api snapshot
```

All returned JSON state for live panes and agents. `herdr agent start`,
`prompt`, `wait`, and `read` are the supported control path; their help text was
checked against 0.9.4.

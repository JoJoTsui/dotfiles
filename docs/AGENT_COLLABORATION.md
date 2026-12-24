# Cross-agent collaboration

For an interactive request and a two-way task example, see the
[deployed guide](../deployment/agent-payload/COLLABORATION.md) at
`~/.agents/COLLABORATION.md`. Give DSH that path explicitly. It has no
managed instruction block of its own.

Herdr remains the default. See [Orca setup and migration checks](ORCA.md)
before transferring a Run to Orca.

The shared instructions let any installed client start another one for a bounded
task. The rules follow current provider guidance rather than a role playbook.

Findings that shaped the rules (checked 2026-10-28):

- **Context-centric decomposition is the safer default.** Anthropic reports a
  large token multiplier for multi-agent research and warns that every handoff
  loses context; it does not publish a coordination-versus-work split. Splitting
  one feature by role is a design judgment, not a measured rule. Split where
  context can truly be isolated: parallel research, components with a clean
  interface, or a verifier that needs nothing but test commands.
- **Delegation has a fixed cost.** Every call is a round trip plus a re-briefing.
  A small single-step task is cheaper and more accurate in the current agent.
- **Do not assume the child sees the parent conversation.** Some clients inherit
  context and some start fresh, but none guarantees inheritance. Each brief must
  carry paths, constraints, and the report shape.
- **Depth is one by policy.** This contract sets that limit. Clients may support
  configured deeper nesting, so state the restriction in the brief and use client
  flags that restrict sub-agents where available.
- **Sequential phases stay together.** Planning, implementation, and testing of
  the same feature share too much state to split.
- **Progressive disclosure beats permanent specialists.** Skills and tool search
  load detail on demand; a standing roster of agents loads its descriptions into
  every prompt.
- **Shared filesystem, isolated context.** Child agents can read the same tree,
  so restrict them by path and treat their output as evidence. Two agents on one
  working tree collide unless each has a worktree.
- **Provider health is part of the contract.** A client whose provider cannot be
  reached fails at invocation. Codex on this network needs the local proxy:
  `with-proxy codex exec ...` succeeds where the direct call times out. Fall back
  to a healthy client rather than retrying blindly.

Operational commands and the model-selection policy live in the shared instructions.
This note records why they look the way they do.

## Transports

The one-shot CLI is the default because it needs no session, works over SSH, and
returns status. Other transports exist for the cases it cannot cover:

| transport | use when | cost |
| --- | --- | --- |
| one-shot CLI | bounded task, CI, remote host | none beyond the client |
| background job (`&`, `wait`) | several bounded tasks from one shell | log files, exit-status collection |
| tmux / zellij | client must stay interactive or a human watches | a session to clean up |
| Herdr | already inside it; pane and agent state are useful | guarded by `HERDR_ENV=1` |
| [`dotfiles-magpie ask`](MAGPIE.md#one-shot-consultation) | an independent model can answer from an approved text brief | one explicit gateway request, no repository tools |
| `dotfiles-handoff` | same-account clients need a durable brief and replies across sessions | each recipient checks its own queue |
| `ssh host '<cmd>'` | work lives on another machine | host-local credentials and PATH |

All of them keep the same contract: one bounded brief, depth one, no credential
forwarding, verify the output, one worktree per concurrent agent on persistent
storage, and cleanup of every worktree the task created (merge, or archive-tag
then remove). Herdr's command set is in [herdr](HERDR.md); tmux needs no more
than `new-session`, `send-keys`, and `capture-pane`.

Provider health has a preflight: run `dotfiles-agent-health` before delegated
work when the proxy, gateway, or a daemon has restarted, and after a restored
session looks unreachable. See [agent health](AGENT_HEALTH.md).

## Keep the collaboration layer small

[Herdr agent automation](https://herdr.dev/tui/docs/agent-automation/) can
submit a prompt, wait on agent state and read the result in an existing
session. The pinned CLI lists `codex`, `kimi`, `pi` and `opencode` among its
start kinds. Check the installed `herdr agent` help when changing pins.
[MiniMax Code](HERDR.md#minimax-code-under-herdr) has a custom status reporter.
Use the mailbox for mcode and dsh-tui without depending on pane detection.

Use [ACP](https://github.com/agentclientprotocol/agent-client-protocol) when
an editor needs a common protocol for driving coding agents. For a team
that needs searchable shared threads and advisory file reservations,
[MCP Agent Mail](https://github.com/Dicklesworthstone/mcp_agent_mail_rust)
offers a dedicated service. For six clients under one Unix account, the
existing shell and private files suffice. This setup adds no MCP server,
client hook, credential or network listener.

## Mailbox storage and recovery

The [CLI](../dot_local/bin/executable_dotfiles-handoff) uses Python 3 and
stores separate UTF-8 notes under `$XDG_STATE_HOME/dotfiles/handoff`
or `~/.local/state/dotfiles/handoff`. It scopes the queue by a hash of the
local [Git common directory](https://git-scm.com/docs/git-rev-parse) or an
explicit project name. Moving a clone changes its default queue. If you
expect a move, use `--project NAME` from the start. Names start with a
lowercase letter and allow up to 32
lowercase letters, digits, underscores or hyphens.

The mailbox needs a filesystem with Unix permissions and hard links.
Directories are private and each message has mode 0600. Each send or reply
publishes a separate file, so a retry adds a note. Inspect the thread before
retrying. `list` returns JSON metadata and the last reported status.
`read ID` returns the original text and every reply. Input is limited to
64 KiB per note. No operation automatically forwards, executes, encrypts or
expires a message. Keep the state directory outside Git and shared mirrors.

Run the [offline tests](../tests/test_agent_handoff.py) in disposable homes
with `PYTHONPATH=tests python3 -m unittest test_agent_handoff`.

## Research sources

- <https://claude.com/resources/articles/building-multi-agent-systems-when-and-how-to-use-them>
- <https://claude.com/resources/articles/multi-agent-coordination-patterns>
- <https://platform.claude.com/docs/en/managed-agents/multiagent-orchestration>
- <https://www.anthropic.com/engineering/multi-agent-research-system>
- <https://claude.com/resources/articles/building-agents-when-to-fold-subagents-into-your-main-agent-loop>

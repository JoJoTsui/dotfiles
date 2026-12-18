# Client settings and CodeGraph

Use the public bootstrap for client configuration in every deployment mode,
including `--apply-only` and `--agents none`. It merges the defaults in ignored
`deployment/client-settings/` into the actual client files. Direct Chezmoi
application leaves those runtime paths alone, so it cannot discard device
settings before the merge. The renderer uses the already-required Chezmoi;
apply-only does not require Python, Node, Bun, or an installed agent.

`targets.tsv` declares format, source, target relative to the designated home,
ownership policy, an optional owning bundle, the owning agent, and an `enabled`
switch. Setting `enabled` to `no` leaves that target's device file untouched.
`policies.json` names the enforced fields: the seven owned CodeGraph server
entries and the clients' disabled self-updaters. Other defaults fill missing
fields. Existing device values, including false values, custom providers, hooks,
MCP servers, project trust, and authentication survive. The `codegraph` switch
in the provider catalog gates the CodeGraph MCP targets and embedded defaults.

Codex's `.codex/hooks.json` has one compatibility migration: retire the exact
`rtk hook claude` command from `PreToolUse` by replacing it with `exit 0`.
This inert slot preserves both group and command positions in Codex's hook
trust identities without changing device trust records. The Claude adapter emits
`updatedInput` without Codex's required `permissionDecision: "allow"`, causing a
hook failure. All other hook entries and metadata survive, and an unchanged file
retains its bytes and mtime.
Fresh homes receive an empty hook configuration; bootstrap installs no RTK hook.
Use explicit RTK commands as described in `~/.agents/RTK.md`.

An existing value matching the last managed default follows later source
changes. A device override survives instead. This updates OpenCode's watcher
settings when changing host role without freezing the old managed profile.
The explicit disabled-integration policy removes Serena registrations from
known MCP objects and retains existing Serena plugin-enable entries as false.
Other server entries and device values are preserved. The approved legacy
integration adapter uses the same settings codec without replacing defaults.

See [Catppuccin Mocha](CATPPUCCIN.md) for desktop prerequisites and
[theme tests](../tests/test_catppuccin.py) for client defaults and overrides.

OpenCode's Magpie wiring is not a template default: `magpie opencode
<group>` writes its model and the `providers.magpie` block during the Magpie
step, beside the device's own providers. The same step merges the `workhorse`
subagent record into `opencode.jsonc` only when the gateway migration runs; an
apply-only or `--no-magpie` run leaves the file without it. The main session
uses `group/advisor` and the `workhorse` child, automatic helpers and
compaction use `group/workhorse`. A device-owned `workhorse` record is
preserved unless the recorded baseline proves the deployment wrote it. The
merge retires the older managed `supervisor` reviewer record when its shape
matches the deployment's legacy value, while a customized device `supervisor`
record stays in place.

Private baselines under `~/.local/state/dotfiles/client-settings/` omit token,
API-key, password, authorization, and secret fields; authentication is never
used as a replacement baseline.

The adapter parses JSON/JSONC/TOML/YAML and writes normalized files with mode
0600; a written file keeps its values, while its comments and formatting are
not. It validates destination parents, rejects symlinks/type conflicts, and
stages the whole batch before replacing client settings. Invalid input fails at
`apply-source.client-settings` and names the path/format. Parser diagnostics
stay private and are removed, so malformed secret values are not printed.
Separate credential, trust, session, plugin, and cache files stay client-owned.
On Unix one Chezmoi invocation renders every selected target and its redacted
baseline. The adapter checks the complete set of records in private staging
before publishing any of them. If rendering fails, it retries individual rows
to identify the bad file. When targets share a policy, the last selected row
in catalog order supplies its baseline. An unchanged private baseline stays
in place, while a baseline with incorrect permissions is replaced.
A target whose merged content is unchanged keeps its file and its modification
time, so services that read those files are not restarted for nothing. Every
format behaves that way, the TOML targets included: when the merged table and
the device's table are equal, the device's file is kept byte for byte, with
its comments and its layout. A file the merge does change is written in the
normalized layout instead.

The gateway migration points Claude Code and pi at Magpie after readiness
checks. Claude's endpoint is `http://127.0.0.1:3425`. The managed Haiku alias
`ANTHROPIC_DEFAULT_HAIKU_MODEL` and its deprecated predecessor
`ANTHROPIC_SMALL_FAST_MODEL` both select `group/workhorse`. See the
[routing catalog](../deployment/magpie/groups.tsv) for its fallback order.
A route pinned to one
provider's model denies every checked action when that account is exhausted,
so the route is a group that drains to its next member. Claude Code's
documented environment variables
(<https://code.claude.com/docs/en/env-vars>) name the Haiku variable as the
Haiku alias and the background-functionality model, and the small-fast variable
as its predecessor. The Fable, Opus and Sonnet aliases select
`group/workhorse` too: Claude's main loop is the cheap executor, and the
strong model reviews through the native advisor. `CLAUDE_CODE_AUTO_MODE_MODEL`
also keeps `group/workhorse` for the permission classifier. Pi selects the
provider `magpie` and model `group/workhorse`.
Pi's `~/.pi/agent/models.json` is
Magpie-owned: the repository never templates it, and the gateway generates the
provider block and the group model entry. The official OpenCode, Kimi Code,
MiniMax Code, and Codex provider configurations remain device-owned. See
[Magpie](MAGPIE.md) for the ownership split and
[ADR 0014](adr/0014-magpie-owns-the-model-gateway.md).

Scope: this changes the two alias values the gateway merge writes into Claude
Code's settings. It does not claim that all compaction or summary traffic uses
this alias, and it does not enforce child-agent model strength. Runtime
verification that background functionality actually takes this route is
**pending**. `tests/test_magpie_auxiliary_models.py` checks the rendered gateway
settings and that the other managed aliases are unchanged; it makes no model
requests.

Claude keeps a declared plain `opus` default through client installation. The
pinned client can change plain `opus` to `opus[1m]` while initializing plugins;
the final merge restores plain `opus` only when it was selected immediately
before that installation. Explicit `opus[1m]` and custom models survive. The
Magpie wiring declares `group/workhorse` instead, so that restoration does not
apply to it. Claude's own runtime metadata migrations remain client-owned.

Claude Code's `env.CLAUDE_CODE_SUBAGENT_MODEL` is no longer a managed default or
an enforced field. Claude Code normally inherits the parent model when no
higher-priority subagent selection applies, so the deployment does not pin a
separate model for them. Built-in agents and explicit selections can use other
models. On an existing device the
exact previously managed `group/conductor` value is retired once, but only when
the pre-merge baseline records that same value; a different device value, or a
value whose prior ownership the baseline cannot prove, is left untouched. The
ordinary client-settings merge performs this check while the prior baseline is
still present, before the gateway merge replaces it. This is a one-time cleanup
of a deployment-owned value, not a universal ceiling on model strength: a
device may still select any model for its subagents explicitly.

Caveman is skills-only in this repository. Bootstrap creates no CLI/gateway
configuration and leaves existing device-side state untouched. Standalone skills
continue to deploy through the skill catalog. See [Caveman skills](CAVEMAN.md).

| Client | Managed CodeGraph location | Integration |
| --- | --- | --- |
| Claude Code | `~/.claude.json`, `mcpServers.codegraph` | stdio, `alwaysLoad: true` |
| Codex | `~/.codex/config.toml`, `mcp_servers.codegraph` | stdio |
| Kimi Code | `~/.kimi-code/mcp.json`, `mcpServers.codegraph` | inferred stdio |
| OpenCode | `~/.config/opencode/opencode.jsonc`, `mcp.servers.codegraph` | local, enabled, `codemode: false` |
| Pi | `~/.pi/agent/mcp.json`, `mcpServers.codegraph` | stdio, user scope |
| MiniMax Code | `~/.minimax/mcp.json`, `mcpServers.codegraph` | inferred stdio |
| Qoder | `~/.qoder/settings.json`, `mcpServers.codegraph` | user scope stdio |

Every MCP entry launches managed `codegraph serve --mcp`, with no credentials,
downloads through `npx`/`bunx`, or project-specific path. OpenCode's shape is
verified against the MCP schema shipped with the catalog-pinned release,
then its actual loader and connected status. Kimi's location and transport
follow its [MCP configuration](https://moonshotai.github.io/kimi-code/en/customization/mcp.html)
and the catalog-pinned loader. Pi reads user servers from
`~/.pi/agent/mcp.json`. Qoder writes user scope into `~/.qoder/settings.json`
and MiniMax Code reads its user file at `<data-dir>/mcp.json`; both use the same
`mcpServers` object shape, taken from each client's own user-scope reader.

Claude's normal discovery puts settings in `~/.claude/settings.json` and user
MCP/auth fields in `~/.claude.json`. In the pinned release,
`CLAUDE_CONFIG_DIR=~/.claude` instead relocates that user file to
`~/.claude/.claude.json`. Bootstrap clears an inherited override and uses normal
discovery under its designated home. Inactive alternate config files remain
untouched. Native Windows must designate the OS home too; a Linux check does
not prove Windows home discovery.

The shared instructions use CodeGraph when the project has an index and ordinary
search when it does not. Registering a server does not run `init`, `index`, or
`install --init`. Index creation is an explicit project action. The server can
query an indexed project through `projectPath` even when launched in an
unindexed directory; its unindexed response explains the fallback.

Read [verification evidence](verification/codegraph.md) for the checks actually
run and the native coverage that has since passed.

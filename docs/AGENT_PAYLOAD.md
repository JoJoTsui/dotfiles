# Portable agent instructions and skills

Use bootstrap to deploy shared instructions, skills, and merged client settings.
The payload applies even with `--apply-only --agents none`. See the
[payload targets](../deployment/agent-payload/targets.tsv) and
[client settings guide](AGENT_SETTINGS.md).

Keep host-specific text outside the `DOTFILES_AGENT_START` and
`DOTFILES_AGENT_END` markers. Choose the dedicated
[agent integration adapter](LEGACY_APPLY.md#global-agent-integrations) for the
legacy T9K home, which uses the same copier inside the persistent tree.
Device credentials, trust records, plugins, sessions, and caches stay with
their clients. Account integrations and scientific dependencies use their own
setup on first use.

## Shared guides

The copier owns `~/.agents/BIOXAI.md`, `~/.agents/BIOXAI_MODELS.md`,
`~/.agents/ENGINEERING.md`, and `~/.agents/COLLABORATION.md` alongside
`CLIENTS.md` and `RTK.md`. The managed
instruction block points to the guides so each client can load them on demand.
`BIOXAI.md` routes architecture, training, data-representation, and evaluation
work to the model guide without loading that detail for file-format tasks.
Clients without a managed instruction block, including dsh-tui, can read these
files directly.

For reports, CSV, Parquet and interactive pivots, every managed instruction
block points to **Tables and documents** in `~/.agents/ENGINEERING.md`. Use
the [standalone profiles](RESEARCH_SKILLS.md#polars-perspective-and-xberg)
when a project has no matching runtime. Keep `DOTFILES_SKILLS` unchanged.
The three profile names are neither skill selectors nor global CLI names.
When handing work to a client without a managed block, include the guide
path explicitly. A client must verify paths on its own host.

On a regular host, keep the existing profile, bundles, skill selection and
overrides when using the authorized bootstrap `--apply-only` path. It also
refreshes the rest of the payload and client settings. On legacy T9K use the
[scoped procedure](LEGACY_APPLY.md#bioxai-commands-and-guides) to update just
the commands or guides. Both paths leave the [Python environments](RESEARCH_SKILLS.md#environments)
to a separate, explicit setup.

## Choose a skill

The default selection is `auto`. Use `DOTFILES_SKILLS=<tag>` to add a group or
`DOTFILES_SKILLS=<name>` to add one skill. The selection also applies when
`DOTFILES_SKILLS_DIR` supplies an offline library. Each catalog row also has an
`enabled` switch with the same yes/no shape as the agent provider catalog.
Setting it to `no` keeps the row but skips deployment, fetch, refresh, and the
skill's bundled CLI, so a disabled tool is not updated. A same-named `enabled`
switch in `deployment/agents/providers.tsv` or `deployment/common-tools.tsv`
also gates the skill and its CLI. Set the switch back to `yes` to restore the
skill and its updates. See the
[skill catalog](../deployment/skills.tsv) and [selection guide](SKILL_REVIEW.md).

Installation and invocation are separate. An `auto` skill can still require
an explicit request. For a catalog skill with top-level
`disable-model-invocation: true` in its `SKILL.md` frontmatter, both deployment
adapters supply [the Codex policy](../deployment/codex-manual.yaml) when
`agents/openai.yaml` is absent. The policy sets
`policy.allow_implicit_invocation` to `false`. Ask for the skill by name,
for example `$poteto-mode` in Codex.

The policy travels with the skill in every managed copy. The adapters preserve
existing metadata and leave offline libraries, device entries and generated
skills alone. When updating a manual skill that ships its own
`agents/openai.yaml`, verify that it includes the opt-out.

The default [gh skill](../deployment/skill-overlays/gh/SKILL.md) pairs
the GitHub CLI with [its release's command references](https://github.com/cli/cli/tree/v2.107.0/skills/gh).
The shared instructions identify `jojotsui` as the owner's personal
GitHub.com account. Agents verify the active login and target owner before
routine writes. A fork does not confer ownership of the upstream repository.
Destructive actions and publishing still need explicit authorization.
Bootstrap leaves GitHub sign-in and credentials on the device.

The default Lark skills include `lark-doc`, `lark-im`, and `lark-shared`.
They describe document access, chat history, and authentication. The
[Orca guide](ORCA.md#start-from-an-orca-chat) covers the paired Feishu DM,
Dot email, and user-authorized reads. Installing the skills grants no access.

The `desktop` selection follows the bundle on Windows and macOS workstations.
Use [`ego-lite`](EGO_LITE.md#agent-skills) there to check the GUI and load its
bundled browser guide. Requesting the skill or tag through `DOTFILES_SKILLS`
cannot enable it elsewhere. The [Ego Lite area](EGO_LITE.md#prepare-the-launcher-and-skill)
also supplies this one companion on those workstations. Collaboration
uses that area. Its marker keeps the managed companion through a later
full apply without `desktop`. Targeted agent updates leave desktop skill
membership unchanged.

- Ask for `show-me` explicitly for quick visual explanations, or use
  `/show-me` in Claude Code. Open its HTML output in the host browser.
- Ask for `humanizer` or `humanizer-zh` for prose editing. Preserve the
  author's facts and protected file content. Authorship and detector outcomes
  require separate evidence.
- Select `archify-figures` explicitly for the workflow and Nature figure
  renderer. Its pinned layout and offline export smoke live in
  [skill layouts](../deployment/skill-layouts.tsv) and
  [skill smoke checks](../deployment/skill-smoke.tsv).
- Select `academic` for the standalone research skills. Plugin orchestration
  needs the upstream installation for repository-level protocols, commands,
  and hooks. See [research skills](RESEARCH_SKILLS.md).
- Run `fast-anything doctor` before measuring or porting. Scanning needs the
  app runtime and porting needs Rust. Use `fast-anything disable` or
  `FAST_ANYTHING_DISABLE=1` to revert execution to the original code. See
  [agent installation](AGENT_INSTALLATION.md) for the CLI update and Linux
  source-build fallback.

CodeGraph remains the primary code-query tool when an index exists. The common
catalog provides the Graphify CLI and `DOTFILES_SKILLS=graphify` selects its
separate skill. Choose one existing
graph per question and initialize any new index explicitly. Register
`graphify-mcp <absolute graph path>` for a project only when the installed
package exposes the MCP server. See [CodeGraph verification](verification/codegraph.md).

### Overlapping workflows

The default profile keeps one entry point for each task below. To restore
specific shortcuts, set `DOTFILES_SKILLS=grill-with-docs,implement` on each
bootstrap apply. The `optional` tag installs the entire optional group.

| Task | Default | Optional shortcut |
| --- | --- | --- |
| Choose a workflow | `poteto-help` checks the installed skills and playbooks | `ask-matt` describes the upstream Matt Pocock workflow, including optional steps |
| Interview and document a decision | Use `grilling` for questions and `domain-modeling` for the glossary and ADRs | `grill-with-docs` calls both skills |
| Implement work | Use `implement-spec` for a ticket graph or `tdd` and `code-review` for a single ticket | `implement` combines the single-ticket steps |
| Diagnose a regression | `diagnosing-bugs` reproduces the failure and checks the fix | `investigate-first` stops at evidence and a cause |
| Clarify a reply | `bro` restates the last reply in plain language | `wait-what` requests Simplified Technical English |

Choose `baoyu-slide-deck` for slide images and `guizang-ppt-skill` for a
single HTML presentation. Use `baoyu-diagram` for SVG and PNG exports and
`show-me` for a visual explanation in the current conversation.

## Ownership and recovery

Use the catalog and bootstrap to write managed skill roots. Keep manual
`bunx skills` additions and updates in device-owned roots. Bootstrap reads
the skills CLI lockfile at `~/.agents/.skill-lock.json` as device state.
The owner reviews any removal suggestions.

Bootstrap records managed copies in `~/.local/state/dotfiles/managed-skills.tsv`
and generated copies in `generated-skills.tsv` beside it. Reapplying a smaller
selection prunes recorded catalog copies. Preserve device entries, generated
skills, and symlinks. A device directory with the selected bytes can be
adopted on apply and pruned after a later deselection. A directory with
different bytes stays device-owned until the operator resolves the collision.
See the [copy and prune tests](../tests/test_skill_copy_roots.py).

This selection takes effect on a source apply. Relinking a legacy T9K
home leaves its existing library in place. The legacy integration adapter
handles the Graphify opt-in separately.

On Unix, one comparison checks names, types, permissions and bytes across
the managed roots. Matching copies stay in place. A missing Python runtime
or a failed comparison falls back to the regular copier.

Disabled skills are excluded from selection, including offline libraries.
Recovery for a disabled copy from a real discovery root is under
`~/.local/state/dotfiles/disabled-integrations/`. Review the recovery there
before restoring a copy. The executable `uv` is independent of the disabled
DeepMind skill. See the [disabled catalog](../deployment/disabled-skills.tsv)
and [payload checks](../tests/test_agent_payload.py).

```bash
python3 deployment/skill_drift.py           # gate that fails on drift
python3 deployment/skill_drift.py --report  # report for operator review
```

Normal apply reports CLI drift and continues.

## Update and refresh

Update explicitly and review the changed upstream instructions before
committing. Pins identify the bytes. Review decides whether they belong in
the deployment.

```bash
python3 deployment/update_skills.py refresh
git diff -- deployment/skills.lock.tsv
python3 deployment/update_skills.py check
```

The reviewed [lock](../deployment/skills.lock.tsv) selects Git commits and
tarball digests. If upstream changes an archive at the same URL, review an
explicit lock update. The [fetch and refresh tests](../tests/test_skills.py)
cover archive checks, source confinement, and preservation of verified
inputs on failure.

Unix can extract sibling skills from the same pinned commit in one archive
when their source and destination names match. Mapped resources retain
their layout and smoke checks. Each selected tarball is hashed once per
apply, including cache hits. The verified digest goes into the state file.

The automatic cache refresh interval defaults to six hours. Set
`DOTFILES_SKILLS_MAX_AGE` in seconds to change it. Set
`DOTFILES_SKILLS_REFRESH=1` to force refresh or `0` to request cache reuse.
Use `DOTFILES_SKILLS_DIR` to supply a local library for hermetic tests or an
air-gapped host. Selected files are copied without running their helpers.
Cleanup removes only the staging directory created for the current fetch.
Caller-supplied libraries remain intact even inside the temporary root.

## Client discovery

Run `python3 deployment/update_skills.py review` to measure one library and
project its counts for each client. Use `--library` to choose the library.
Check [native discovery](../tests/installed_skill_discovery.py) to see what
installed clients can find. The
[client matrix](../deployment/agent-payload/skill-clients.tsv)
names the managed discovery roots. The shipped
[client guide](../deployment/agent-payload/CLIENTS.md) describes instruction
precedence, invocation limits, and per-client discovery.

Keep one copy of a given skill visible to each client. Pi and OpenCode can
discover device skills alongside the selected profile. Review collisions in
the device's configuration. The [device roots catalog](../deployment/agent-payload/skill-roots.tsv)
identifies the additional roots inspected for reporting.

Run the [payload tests](../tests/test_agent_payload.py) with Python 3.11 or
newer and `DOTFILES_TEST_CHEZMOI`. The tests exercise an apply to a disposable
home, verify every selected fixture resource across the reported roots, and
round-trip synthetic credential values. The pinned-client diagnostics use the
fixture environment variables documented in those tests and private scratch.

The [native Linux discovery gate](../tests/installed_skill_discovery.py)
checks fetched skills after installation and reapplication. The Linux runner
passes the selected clients from the plan. Unsupported clients and unselected
probes are reported separately. The standalone verifier defaults to all six
supported probes. Missing selected launchers, ambiguous selected skill records
and disabled Qoder skills fail verification. The verifier checks the manual
opt-out and matching policy files across roots. The Codex prompt must include
all selected automatic skills and exclude selected manual skills. OpenCode
may listen before loading its catalog, so wait for the expected skill.
MiniMax's copied bytes are
checked, and its client-native discovery remains unverified. See the
[native verification matrix](verification/complete-matrix.md).

See the [shared instructions](../deployment/agent-payload/AGENTS.md) for
tool choice, delegation, supervision, and worktree policy.

# Portable agent instructions and skills

Ordinary bootstrap and `--apply-only` deploy this payload regardless of agent
installation selection. Use the public bootstrap for instructions, fetched
skill resources, and [merged client settings](AGENT_SETTINGS.md).

Instructions and the copy adapters live under `deployment/agent-payload`; their
`targets.tsv` declares each relative source and destination, with four
operations:

- `tree`: copy regular resources and their permissions, preserving unrelated files.
- `file`: replace the owned regular file.
- `block`: replace the `DOTFILES_AGENT_START` / `DOTFILES_AGENT_END` instruction
  block, preserving surrounding device text. A first deployment appends the block.
Host-specific text (absolute shared-mount paths, the proxy route, Caveman/Herdr
daemon names) belongs outside that block in the client's user file; the block
replacement preserves it. Platform command differences live in
`deployment/agent-payload/overlays/<platform>.md` and are concatenated into the
block. The `t9k` preset also appends `overlays/t9k.md`, which routes job requests
to the deployed T9K runbook.
- `retire`: remove a previously owned instruction block from a target that is no
  longer managed, preserving device text and deleting the file when nothing else
  remains. It is idempotent and runs on every deployment.

Bootstrap validates source and destination paths, including nested symlinks,
before writing. Raw payloads live under ignored `deployment/`, so a helper named
`run_*` or a resource ending `.tmpl` retains its name and contents. Copying does
not execute helpers. The native Windows boundary consumes the same catalog,
selection, managed inventory, and agent state;
its native checks run on the Windows runner.

Skill bytes are not vendored. `deployment/skills.tsv` is the owned catalog and
names each upstream source, its kind, and its path:

```text
name|kind|source|ref|path
tdd|git|https://github.com/mattpocock/skills|main|skills/engineering/tdd
lark-im|tarball|https://open.feishu.cn/.../lark-im.tar.gz||
```

Graphify uses the official portable skill from the reviewed release commit.
`deployment/skill-layouts.tsv` maps upstream `skill-agents.md` to `SKILL.md` and
its eight reference files to `references/`, preserving upstream bytes. The
shared tree and existing client adapters expose it to all seven clients. The
upstream installer is not run: its optional search-reminder plugins, project
instruction edits, hooks, and index creation are outside this global integration.
Shared guidance retains CodeGraph priority and explicit project initialization.

The filtered research analysis subset adds 17 K-Dense catalog rows for
single-cell, variant interpretation, and bioinformatics deep learning. Its three
Python environments cannot share one interpreter and are created by
`deployment/kdense/ensure_envs.sh`; [research analysis skills](RESEARCH_SKILLS.md)
records the selection, the routing rules, and the gaps.

HumanLayer's `show-me` deploys through the same catalog and pinned lock, with
its upstream `SKILL.md` and `agents/openai.yaml` unchanged. It is installed by
default but requires explicit invocation: ask to use `show-me` to explain a
topic visually (or `/show-me` in Claude Code). Its frontmatter disables model
invocation, and its Codex policy disables implicit invocation. It provides
instructions for diagrams, code sketches, and focused HTML files; it installs
no rendering engine or executable helpers. Opening an HTML artifact uses the
host's browser (`open` on macOS); other platforms need their native opener.
For a manual global trial, `bunx skills add humanlayer/skills --skill show-me
--global --agent codex claude-code --copy --yes` uses the shared discovery root
and Claude's regular-file adapter. Bootstrap deployment uses the pinned copier,
not this CLI or the upstream Claude plugin installer.

This default applies to Linux, macOS, WSL, and native Windows, for both
workstation and remote-compute roles. All seven managed coding agents receive
`show-me`: Codex, Kimi Code, Pi, OpenCode, and Qoder use the shared tree;
Claude Code and MiniMax Code use their regular-file adapters listed below.
No per-platform skill row, Bun package installation, or Claude plugin is needed.
Herdr is the agent multiplexer; its clients discover the skill through these
same paths. Client discovery and explicit-only behavior are covered by the
shared diagnostics where available; MiniMax's native discovery remains
unverified, as recorded in the client table.

`archify-figures` is an optional, explicit-only workflow skill derived from
Archify. Its catalog row pins the Archify repository; `skill-layouts.tsv`
copies only the workflow renderer, validator, SVG exporter, schemas, and
authoring references. Repo-owned layout rows add the short discovery document,
the Nature-figure wrapper, and the publication recipe. The other Archify
renderers, Code Analysis, explainer pages, stories, video, and PR tooling stay
out of the deployed skill.

The derived skill is smoke-tested after staging and before a refreshed lock is
published. `skill-smoke.tsv` names the offline check; it validates and exports
the bundled Nature workflow without a browser. A failed check leaves the old
pin and managed copies intact. Select it with `DOTFILES_SKILLS=archify-figures`
and invoke it explicitly. `show-me` remains the default quick-explanation skill.

`humanizer` (English prose) and `humanizer-zh` (Chinese prose) use the same
default deployment on all four platforms and all seven coding agents. Both
publish their skill at the repository root. Their layout rows copy only
`SKILL.md`, the upstream license, and Humanizer's `agents/openai.yaml`, keeping
the upstream bytes unchanged. Repository instructions, plugin manifests,
maintenance scripts, and test materials are excluded from discovery.
Windows extracts root skill archives without stripping a directory level.

Ask to use `humanizer` or `humanizer-zh` on the text or file to edit. Unlike
`show-me`, neither upstream disables implicit invocation: agents may select
them for relevant prose-editing requests. The `humanizer-zh` `allowed-tools`
names are interpreted by each client's native skill loader or the shared
client-adapter guidance; no Claude-only tool is required to edit text. They
provide editorial guidance, with no additional runtime dependency or account
setup. Their editing rules require preserving facts and protected file
content; neither skill establishes authorship or guarantees an AI-detector
outcome.

`fast-anything` (EL4CTEO/fast-anything) adds the measure, port, and verify
workflow for moving a hot function to Rust. The catalog pins the single
`skills/fast-anything` skill and deploys it to all seven clients by default,
paired with its CLI from the same deployment: `deployment/agents/providers.tsv`
carries a Bun record (`selection=always`, like CodeGraph) backed by the frozen
project in `deployment/agents/fast-anything/`, so the managed
`fast-anything` launcher is installed with the skill on every run — never
through npm and never by hand. Scanning needs the app's own runtime and
porting needs Rust, and `fast-anything doctor` reports both. No MCP server or
`sitecustomize` hook is vendored, and ports stay reversible with
`fast-anything disable` or `FAST_ANYTHING_DISABLE=1`. The CLI pin is the
latest published npm release (the skill pin tracks the git repository);
`dotfiles-agents update fast-anything` moves both through the catalog.

pstack (cursor/plugins) adds 58 automatic skills under `pstack/skills/`: the
`poteto-mode` entry point with its playbooks and worker brief, the workflow
skills it routes to, and the 24 `principle-` leaves. Each row is the upstream
skill directory, so `poteto-mode`'s `playbooks/` and `worker.md`,
`statechart`'s scripts, and the other bundled resources ship unchanged. Every
upstream skill sets `disable-model-invocation: true`; a client that honors the
frontmatter lists the skill but invokes it only on request, and the deployment
neither strips nor rewrites the field. The catalog omits the upstream `tdd`
and `teach` skills: the catalog already owns those names with the mattpocock
workflows, and one discovery root holds one skill per name. The pstack skills
name Cursor subagent types, model slugs, and sibling plugins such as
`cursor-team-kit`; those references stay in the pinned bytes, and a step that
needs a Cursor-only feature is skipped on the other clients, matching the
upstream Claude adapter. pstack's model roles follow the deployment's
supervision pair instead: the shared instruction block runs executor roles on
the session route and sends review, judge, and verification roles to the
client's advisor or `supervisor` agent, and it refuses a Cursor slug. The
catalog's `setup-pstack` and `poteto-mode` rows are derived documents:
`skill-layouts.tsv` replaces their root documents with repo-owned ones, so
`setup-pstack` reports the live `supervision|` status line and writes no model
rule, and `poteto-mode` points its Subagents section at the mapping instead of
Cursor slugs and the `poteto-agent` type. `typescript-best-practices` is a
third derived root: only its upstream `paths:` line is removed, because
Claude Code does not register a paths-scoped user skill (verified live: the
Skill tool and the slash command both miss it, and removing the line
registers it). The remaining pstack skills keep their upstream defaults; the
shared block overrides them at invocation instead of editing them.

`deployment/disabled-skills.tsv` excludes the complete Google DeepMind group:
36 catalog skills and the installed `scienceskillscommon` helper. They cannot
be selected from the active catalog, even by name. Deployment moves installed
entries from known real discovery roots into private recovery directories under
`~/.local/state/dotfiles/disabled-integrations/`. A symlinked client-owned root
is preserved and skipped rather than followed; managed copy roots are validated
separately. Override libraries are filtered too. Packages and unrelated skills remain installed; the
`uv` executable is independent of its disabled DeepMind skill.

On the legacy T9K home, use the explicit
[agent integration adapter](LEGACY_APPLY.md#global-agent-integrations). It reuses
the public instruction copier and settings codec while validating canonical
destinations inside the persistent tree, and it applies the same copy-root
ownership policy to the skills it writes: a device skill that carries the name
of a selected skill keeps its own bytes and is reported, while a directory the
managed-skill inventory records belongs to the deployment. Ordinary bootstrap
keeps its stricter symlink refusal.

`deployment/skills.lock.tsv` pins Git commits and archive SHA-256 values.
A missing or invalid lock stops fetching; `DOTFILES_SKILLS_DIR` remains the
hermetic bypass.

The catalog's last column is the selection: `auto` skills are deployed by
every host, and a tagged skill is not deployed automatically. `auto` is the
reviewed core: the daily engineering and productivity workflows, graphify,
worktrunk, the humanizers, `show-me`, `pr` and `research`, and the other
general entries. The caveman mode and its compress skill stay in that core,
as do `investigate-first`, `migration`, and `safe-refactor`. The fifteen
specialist or overlapping workflows reviewed in [skill review](SKILL_REVIEW.md)
carry `optional`; select one by name or the whole group with
`DOTFILES_SKILLS=optional`. `archify-figures` is a sixteenth opt-in derived
skill for presentation and journal workflow figures. The other fourteen caveman-branded skills carry
the `caveman` tag. The four diagram, slide-deck, PPT, and front-end design
skills and the lark
documentation cluster are in the default set; the remaining Feishu skills,
including `lark-openapi-explorer`, carry `lark`, and `find-skills` is disabled.
`lark-minutes`, `lark-vc`, and `lark-vc-agent` are disabled as not intended for
use here: upstream removed their archives (HTTP 404), and `lark-meeting` is
the unified entry for meeting records, transcripts, and minutes. The other
tagged lark archives were re-pinned after the upstream repack; each archive
was hash-checked on two downloads and measured for the budget gate.
Raw OpenAPI exploration is excluded from the default library; select it alone
with `DOTFILES_SKILLS=lark-openapi-explorer` or with the full `lark` group.
A host asks for a group with `DOTFILES_SKILLS=<tag>`, or for one skill with
`DOTFILES_SKILLS=<name>`. Their pins stay reviewed, so asking for them deploys
the bytes that were pinned.
The selection applies both to the fetch and to the copy into a managed root,
so a library supplied through `DOTFILES_SKILLS_DIR` deploys the selected
skills and nothing else. A name the catalog does not declare is device
content: it never enters a managed root.
The initial lock records the existing isolated upstream cache, including every
declared skill path; it does not claim to select the latest upstream release.
Bootstrap fetches these reviewed bytes into a staging tree, then the `skills`
payload rows copy that tree to `~/.agents/skills` and the adapters. Moving branch
names in the catalog are discovery inputs for explicit updates, not deployment
versions. Cached archives and newly downloaded archives must match the lock.
On Unix, selected sibling directories from the same repository and commit
share a Git archive when their names map directly to their destinations.
Mapped resources keep their individual layout and smoke checks.

The deployment records the skill directories it wrote into each managed root
in `~/.local/state/dotfiles/managed-skills.tsv`, one `name|root` row per
directory. A root the deployment does not own is never recorded. The prune
step runs after the payload copy: a recorded directory that leaves the
selection is removed from its root, so a tag that a host drops actually
shrinks the library. The exemptions keep the prune inside the deployment's
ownership:

- a device-created skill — a directory the deployment did not write — is never
  removed; it is reported with the root that holds it
- a generated skill named in `~/.local/state/dotfiles/generated-skills.tsv` is
  never removed
- a symlinked entry is refused and preserved: the prune never follows a link
  and never deletes through it
- a root the deployment does not own is never pruned

Reapplying with an unchanged selection changes nothing: the inventory, the
roots, and the report stay the same.

A copy root is inspected before a selected skill is written there, so a
device entry never loses to the deployment:

- a symlink at the skill path is preserved and reported; the copy never
  follows it and never writes through it
- a regular file at the skill path is preserved and reported
- a directory the inventory does not record is adopted when it already holds
  the selected bytes, without a rewrite, and preserved and reported when its
  bytes differ
- a recorded directory belongs to the deployment. When Python is available,
  Unix compares names, file types, permissions and bytes across all roots
  in one pass. It retains matching copies and replaces changed directories,
  including stale resources. Missing Python or a failed comparison falls
  back to the regular copy path
- a missing path is copied

An entry the deployment does not own is never recorded, so it stays device
content. The stale copy a device carried before the inventory existed is
reported rather than deleted. To migrate one deliberately, run the deployment
once with the tags the device should keep
(`DOTFILES_SKILLS=caveman,lark,optional` for all tagged groups); a directory that already holds the selected bytes is
adopted and recorded, and a later apply without the tag prunes it. A catalog
directory whose bytes differ from the pinned copy is preserved and reported until
the operator removes that directory; a device-created skill is never removed.
The report names the skill and the root for each decision.

The repository catalog is the only writer of a managed skill root. `bunx skills
add` and `bunx skills update` must not target `~/.agents/skills` or a client
root the deployment owns: a second writer replaces reviewed bytes with
unpinned ones, and the next apply overwrites the change. A skill added that
way is reported as drift and named for removal.

The `bunx skills` CLI keeps its own lockfile at `~/.agents/.skill-lock.json`.
It is device state, not a second catalog. The deployment reads that file and
never writes it or the directory that holds it. Every entry the catalog does
not own is reported: an uncatalogued skill the device added, and a disabled
skill the CLI still records. Each one is named with the exact command that
tidies the device.

```bash
python3 deployment/skill_drift.py            # the dedicated report; exits non-zero on drift
python3 deployment/skill_drift.py --report   # the same report without failing
python3 deployment/update_skills.py check    # the pin check and the review; reports the drift without failing
```

An apply reports the drift and continues: the lockfile belongs to the device,
and its contents are the device owner's to review. A gate runs the dedicated
report, which exits non-zero while drift remains.

The skill review gate measures the library and applies a description and a
root-document budget to it. The check reads the deployed shared tree by
default, or the library named with `--library`, and reports the per-client
inventory, the budget findings, and the ratchet result. Rows that are already
above a budget are recorded as reviewed exceptions in
`deployment/skill-budget-exceptions.tsv` with their measured values and a
reason; a new row above a budget fails the check by name, and a row whose
measurements no longer match its exception fails as well. A library that
cannot be read is reported as not measured. The per-client matrix is
`deployment/agent-payload/skill-clients.tsv`, and the review reference is
[skill review](SKILL_REVIEW.md).

The six skills the CLI knew and the catalog did not are catalogued rows now.
The four design skills (`baoyu-diagram`, `baoyu-slide-deck`,
`guizang-ppt-skill`, and `impeccable`) and the lark documentation cluster are
`auto`; `find-skills` is disabled and not in the catalog, and
`resolving-merge-conflicts` stays `auto`. Their rows are seeded from the CLI's recorded source and path, and the
lock pins an upstream commit that ships the declared path. `impeccable` was in
neither record, so its upstream path is the one its repository publishes.

The five skills of `Imbad0202/academic-research-skills` (`academic-paper`,
`academic-paper-reviewer`, `academic-pipeline`, `deep-research`, and
`sr-screener`) are also automatic. The catalog copies each upstream skill
folder, matching the project's standalone layout: the skill's own agents,
references, examples, and templates are included (`sr-screener` also its
scripts). The repository-level `shared/` protocols and the plugin commands and
hooks are not part of a standalone copy; the full plugin orchestration remains
a separate upstream install route.

One name belongs to one discovery root per client. Pi reads the shared tree
natively and also scans its own user root (`~/.pi/agent/skills`), so a name in
both roots is a collision: Pi keeps the first copy it finds and warns about
the second. The shared tree is the portable home, and a client root holds only
names the shared tree does not provide. The deployment reports the duplicates
it finds — `deployment/agent-payload/skill-roots.tsv` lists the client roots
that overlap the shared tree — instead of removing a file the client owns.

Pi and OpenCode receive the shared tree as their profile root. Their merged
settings register the designated home's `~/.agents/skills`, and that tree holds
the selected profile plus the generated Herdr skill; no second copy is
deployed for them. OpenCode scans its default root (`~/.config/opencode/skills`)
and the project's `.opencode/skills` beside the configured root, so a device
entry there repeats a profile name; the registered root wins the name, and the
deployment reports the duplicate without writing to that root. The
client-settings merge keeps a device's own skill paths, so an extra configured
root can repeat a profile name too; that root belongs to the device.

A generated skill is not a catalog row. Herdr ships its own instructions, so
the deployment writes them into the shared tree at
`~/.agents/skills/herdr/SKILL.md` from `herdr --skill` and refreshes them
when the installed binary changed. The same generated bytes reach every other
managed copy root — Claude's and MiniMax's roots today — and the copy never
writes through a device entry there. The deployment records every generated
skill in `~/.local/state/dotfiles/generated-skills.tsv` as
`name|root|generator`, one row per name and root, so the pruning step can
tell a generated skill from a catalog row and leave it alone in every root.

Update explicitly, inspect the lock diff and changed upstream skills, then run
the deployment checks before committing:

```bash
python3 deployment/update_skills.py refresh
git diff -- deployment/skills.lock.tsv
python3 deployment/update_skills.py check
```

Refresh validates upstream skill paths and archive structure before atomically
replacing the lock. It does not deploy or execute skill helpers. A failed
proposal leaves the old lock intact. Skill contents still require review;
hashes establish which bytes deploy, not whether instructions are appropriate.

A successful cache refresh is reused for
`DOTFILES_SKILLS_MAX_AGE` seconds (default six hours), `DOTFILES_SKILLS_REFRESH=1`
forces it, and `0` reuses the cache. Git sources are shallow clones under the
XDG cache; tarballs are conditional downloads. The resolved commits and cached
archive hashes are recorded in `~/.local/state/dotfiles/skills.lock.tsv`.
Each apply hashes each selected tarball once, even on a cache hit. The digest
checked against the pin is also the digest written to the state file.
Reusing the cache or falling back after a failed fetch does not reset its age.
An upstream archive that changes at the same URL fails checksum verification;
review an explicit update rather than silently accepting it.
`DOTFILES_SKILLS_DIR` bypasses fetching for hermetic tests and air-gapped hosts.

Archives are rejected when they contain absolute paths, parent traversal, or
symlinks. Copying still executes nothing. A catalog row that the upstream
project no longer ships fails the apply by name instead of silently dropping a
skill. Client built-ins, plugins, credentials, trust records, sessions, and
caches remain outside the owned source.

The common instructions use portable command discovery, a pointer to owned
`~/.agents/RTK.md`, conditional CodeGraph and Graphify guidance, a
preferred-workflows section that names the mattpocock skills, Herdr, Worktrunk,
and RTK as the first choice in their area and points at the detailed section or
skill instead of repeating it, a cross-agent delegation contract with verified
one-shot commands for Codex, Kimi, Pi, OpenCode, Qoder, and MiniMax Code, a
conductor/workhorse route policy asking for children no stronger than their
parents, the collaboration rules recorded in
[cross-agent collaboration](AGENT_COLLABORATION.md),
the optional [Herdr](HERDR.md) multi-pane workflow, the
[resource-budget](AGENT_RESOURCES.md) rules, the
[shared-host and remote-job](AGENT_REMOTE_JOBS.md) pattern with bounded search,
and the cache-discipline rules recorded in
[caching and context budget](AGENT_CACHING.md).

The delegation policy keeps planning and supervision with the conductor and
bounded lightweight work with the workhorse. It asks the parent to use supported
inheritance or verify a child route no stronger than its own, and to skip
delegation when it cannot. A new process may use a different default; static
model groups and fallback do not enforce a dynamic ceiling. On a gateway host
the roles use the groups in [Magpie](MAGPIE.md).

CodeGraph is the primary code-query path: its MCP entry is registered for every
client. Graphify is optional and per repository. The `graphify` command is the
`graphifyy` package in the developer-portable Pixi bundle
(`--bundles developer-portable`), and its skill is already in the default
library, so the separate `graphify install --platform agents` step is not used.
Register `graphify-mcp <absolute graph path>` per project when the installed
package exposes the MCP server. Do not run both indexes for the same question.
Their client capability reference is `~/.agents/CLIENTS.md`. Account integrations and scientific
dependencies use the skill's own setup instructions on first use.

| Client | Global instructions | Portable skills | Offline discovery check |
| --- | --- | --- | --- |
| Codex | `~/.codex/AGENTS.md` | `~/.agents/skills` (global set) | `codex debug prompt-input` |
| Claude Code | `~/.claude/CLAUDE.md` | real-file `~/.claude/skills` adapter (filtered copy) | SDK initialize command catalog |
| Kimi Code | `~/.agents/AGENTS.md` (single copy; the retired `~/.kimi-code/AGENTS.md` block is removed on upgrade) | `~/.agents/skills` (global set) | ACP initialize/new session command catalog |
| Pi | `~/.pi/agent/AGENTS.md` | `~/.agents/skills` (profile root) via `settings.skills` | public SDK resource loader |
| OpenCode V2 | `~/.config/opencode/AGENTS.md` | `~/.agents/skills` (profile root) via `skills` | loopback `GET /api/skill` |
| MiniMax Code | `~/.minimax/AGENTS.md` | real-file `~/.minimax/skills` adapter (filtered copy) | client-native discovery not yet recorded |
| Qoder | `~/.qoder/AGENTS.md` | `~/.agents/skills` (global set) | `qoder skills list` |

The three shapes are the recorded limit of each client's discovery. A filtered
copy and a profile root hold the selected profile; the global set is the whole
shared tree, because Codex, Kimi, and Qoder have no supported persistent
filter. The shapes follow
[ADR 0013](adr/0013-single-owner-skill-library.md).

The instruction block stays one shared source. A simulated apply proves that
all seven client instruction files carry the current block, that every copy
holds the same content, and that the retired `~/.kimi-code/AGENTS.md` file
stays absent. The per-client differences live in the delta table of
`deployment/agent-payload/CLIENTS.md`, not in per-client copies of the block.

MiniMax Code reads global memory from `<data-dir>/AGENTS.md` (default
`~/.minimax`) and skills only from `<data-dir>/skills`, so it needs a real-file
copy of the shared library. Qoder reads `~/.qoder/AGENTS.md` and discovers
`~/.agents/skills` directly; `qoder skills list` reports the shared paths for a
deployed home, so it needs no skill adapter. Both clients keep their own skill
directories and plugin payloads client-owned, and both receive the shared
instruction block and the managed CodeGraph entry documented in
[client settings](AGENT_SETTINGS.md).

These locations follow [Claude skill discovery](https://code.claude.com/docs/en/skills),
[Codex skills](https://developers.openai.com/codex/skills),
[Kimi skill discovery](https://moonshotai.github.io/kimi-code/en/customization/skills.html),
[Kimi global instructions](https://moonshotai.github.io/kimi-code/en/customization/agents.html),
[Pi's skill documentation](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/skills.md),
and [OpenCode V2 skill discovery](https://dev.opencode.ai/v2/docs/skills).
OpenCode's server may listen before its skill catalog is populated: wait for
the owned skill rather than treating the first empty response as completion.

Claude JSON and Kimi TOML credential values use serialized string literals.
The public rendering tests round-trip synthetic quotes, backslashes, newlines,
tabs, dollar signs, and backticks; they do not inspect actual credentials.

Use the managed Python for TOML checks (Python 3.11+). `test_agent_payload.py`
runs copy/isolation checks with `DOTFILES_TEST_CHEZMOI`, and the native diagnostics
when `DOTFILES_TEST_CODEX`, `DOTFILES_TEST_CLAUDE`, `DOTFILES_TEST_KIMI`,
`DOTFILES_TEST_OPENCODE`, `DOTFILES_TEST_PI_MODULE`, and `DOTFILES_TEST_NODE`
identify the pinned installed clients. All diagnostic roots remain temporary.
These checks send no model prompts or authentication requests. Foreign native
execution remains part of the platform/matrix gates.

The native Linux gate additionally runs `tests/installed_skill_discovery.py`
after fresh installation and reapplication. It reads the deployed default lock,
checks the real fetched files and copy adapters, and parses their frontmatter
independently before comparing the selected names and invocation flags with
Pi, OpenCode, Codex, Claude, Kimi, and Qoder. Codex's prompt diagnostic covers
the automatic subset; the other diagnostics also enumerate manual skills.
OpenCode must expose `autoinvoke: false` for manual-only skills. Its optional
flag is absent for ordinary automatic skills; the report records those names
without treating registry discovery as proof of automatic invocation.
Client state and rendered configuration copies stay in private scratch, while
the discovered skill paths must point to the installed library. MiniMax's
adapter is checked for byte parity; its native discovery remains unverified.

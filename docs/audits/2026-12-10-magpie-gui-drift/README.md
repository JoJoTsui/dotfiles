# Magpie: repository catalogs vs. the Magpie GUI — 2026-12-10

Audit basis: repository HEAD `bda3d73` (working tree clean except the
unrelated `tests/test_magpie.py` subclass fix) against the live Magpie app
state on this Mac (`~/.config/magpie/`, gateway `127.0.0.1:3425`, app
`0.1.6068`). No credential was read or printed; provider/account values are
reported as ids and counts only. The GUI's model lists are the reference.

## Conclusion first

1. **The repository's per-agent picked and visible lists already match the
   GUI exactly** (`deployment/magpie/picked.tsv`/`visible.tsv` ==
   `~/.config/magpie/settings.json` `pickedModels`/`visible`, all six
   agents, order included). One picked entry per agent is nevertheless
   dead: `zed/gpt-6.1-sol` is **delisted** in the GUI provider and is not
   served to any agent. The repository fix removes it from `picked.tsv`
   (all agents) and drops the now-unused `zed.sol` role from `models.tsv`.
2. **`qwen4-max` is in neither the repository catalogs nor the GUI's
   served models.** It ran through OpenCode's *native* `opencode-go`
   provider (authenticated in `~/.local/share/opencode/auth.json`), which
   the deployment intentionally leaves selectable beside the Magpie
   provider. 19 explicit
   `opencode run --standalone --auto -m opencode-go/qwen4-max` invocations
   on 2026-12-09 (an external judge harness in `/private/tmp/gs-judge-*`)
   bypassed the gateway entirely: zero `qwen` lines in the gateway usage
   store, 19 `opencode-go/qwen4-max` sessions in OpenCode's store.
   The fix disables that one native model in the OpenCode template with a
   forced policy leaf (`providers.opencode-go.models.qwen4-max.disabled`),
   so re-enabling it takes a repository edit. Every other native model
   stays manually selectable, as today; no automatic slot in the
   repository-managed OpenCode configuration may reference one (see
   "Automatic slots" below). Residual exposure, stated plainly: every
   other native heavy model remains one scripted `-m` away from spend by
   an external tool. The only complete control for the whole set would be
   disabling all of them or dropping the native `opencode-go` auth, both
   of which would also remove manual use, so they were not taken.
3. The remaining differences are unapplied or GUI-only state, listed
   below; none changes a served model list today.

## Per-provider model lists (GUI models are the reference)

| Provider (GUI id) | GUI `models` | Repo picked (per agent) | Repo `models.tsv` candidates | Verdict |
| --- | --- | --- | --- | --- |
| `codex` (repo role `chatgpt`) | gpt-6.2-sol, gpt-6.2-astra, gpt-6.1-terra, gpt-6.1-sol | same 4 | same 4 + optional `gpt-6-astra?` fallback | match (fallback is unpicked, by design) |
| `openai` | gpt-6.2-sol, gpt-6.1-terra, gpt-6.2-astra, gpt-6.1-sol | same 4 | same 4 + optional `gpt-6-astra?` fallback | match |
| `kimi-code-cn` | k3.1-pro, kimi-for-coding | same 2 | k3.1-pro only | match (`kimi-for-coding` is pick-only, never a group member) |
| `minimax-cn` | MiniMax-M3.1-Flash, MiniMax-M4 | same 2 | both (M4 optional) | match |
| `opencode-go` | **deepseek-v4.1-flash only** | deepseek-v4.1-flash only | deepseek-v4.1-flash | match inside Magpie; see native-provider leak below |
| `zed` | **gpt-6-luna only; gpt-6.1-sol delisted** | gpt-6.1-sol + gpt-6-luna | `zed.sol=gpt-6.1-sol` (unused by any group), `workhorse.zed=gpt-6-luna?` | **repo stale → fix** |

Every agent's client-side served list (Pi `models.json`, Codex
`magpie-models.json`, DSH `settings.yaml`, MiniMax Code
`custom_provider.magpie.models`, OpenCode `magpie/*`,
`magpie models <agent>`) equals the GUI picked list **minus
`zed/gpt-6.1-sol`**, for all six agents. The gateway's unauthenticated
`/v1/models` additionally serves the two gateway-owned families
`auto/gpt-6.2-sol` and `auto/gpt-6.2-astra`, which are in no picked list
(`magpie visible` reports them as kept, family-less routes).

## The Qwen4 Max leak (native OpenCode provider, not Magpie)

- `opencode models` today lists 23 `magpie/*` models (no qwen), 17 native
  `opencode-go/*` models (**including `opencode-go/qwen4-max`**), and 9
  native `opencode/*` (Zen, all `-free`) models.
- The GUI provider pool `pickedFrom` for `opencode-go` contains
  `qwen4-max` among 10 fetched-catalog names, but the provider's exposed
  `models` is `[deepseek-v4.1-flash]` — picked in the GUI's provider page
  at some point, never exposed to any agent.
- OpenCode's log records 19 CLI starts on 2026-12-09 with
  `-m opencode-go/qwen4-max` (standalone judge/scoring runs); OpenCode's
  session store holds the matching 19 sessions. The Magpie usage store
  holds no qwen traffic, so the quota it spent was the OpenCode Go
  subscription's, reached natively — the `opencode-go` key in
  `auth.json` enables the native provider *and* is the repository's
  declared key source for Magpie's `opencode-go` provider
  (`providers.tsv`), so removing the key is not the fix.
- Mechanism verified on this machine (OpenCode 2.5.0, temp config):
  `providers.opencode-go.models.<id>.disabled=true` makes
  `opencode run -m opencode-go/<id>` fail fast with
  `provider.no-route` before any model call (verified on the free
  `muse-ember-1.1-free`; the deny path spends no quota). A `policies`
  deny with a model-level resource did **not** enforce; a provider-level
  deny blocks the whole native provider, which would also break native
  free-model sessions in current use (46 `muse-ember-1.1-free`
  `opencode-go` sessions, Dec 9–10), so it was rejected. With the
  qwen4-max leaf in place, the exact leak shape
  (`opencode run --standalone --auto -m opencode-go/qwen4-max`) fails
  `provider.no-route`, while the sibling free model still runs under the
  same merged config — the overlay is per-model, not an allowlist.
- With no auth at all (temp HOME), the disabled overlay creates no
  phantom model: the unauthenticated catalog has no `qwen4-max` entry
  and the overlay stays inert.

## Other differences found

- **Stale rendered catalogs on this host.** `~/.config/dotfiles/magpie/`
  still holds the 2026-12-08 rendering (pre-`50befe3`): claude wiring
  `group/conductor`, codex `group/openai-stack`, supervision claude
  `group/conductor`, codex `profile|no`, and claude/opencode picked
  without `group/advisor`. `dotfiles-magpie status` reads those files,
  so it reports `picked claude`, `picked opencode`, and the stale wiring
  as missing even though the GUI settings already match HEAD. The next
  bootstrap apply re-renders them; nothing here is a repository defect.
- **GUI-side wiring edits after the last apply** (2026-12-08): Claude
  tiers point at `group/conductor` (settings model
  `minimax-cn/MiniMax-M3.1-Flash[1m]`), Codex's Magpie profile model is
  `group/openai-stack`, MiniMax Code's `defaultModel` is
  `custom_provider:magpie/minimax-cn~MiniMax-M3.1-Flash` and its
  `defaultAdvisor.model` is `minimax/MiniMax-M4` (status: drift). These
  are agent *wiring* choices, not model-list differences; aligning them
  to HEAD (`group/workhorse` executors) is the next apply's job and was
  not changed by this audit.
- **GUI-only providers/plugins:** `grok`, `zcode`, `gemini` exist in the
  GUI with `off=true` and no exposed models; the grok/zcode community
  plugins are installed `@latest` (the repository pins only
  `@magpie-community/opencode-zed-auth@0.1.19`, which matches the GUI).
  The repository neither provisions nor needs the off providers.
- **GUI-only groups:** `auto-gpt-5-6-luna`/`auto-gpt-5-6-sol` are hidden
  removed records in the GUI store (gateway-owned; the repository offers
  only the three `auto/*` families in `families.tsv`, all present).
- **Versions:** app binary `0.1.6068`, cask `0.1.5125`, repository pin
  `0.1.4404` (`releases.tsv`). Per the existing-host audit rule a newer
  installed version is accepted as-is; the pin only governs the native
  CLI the deployment installs when the app is absent.
- **Groups:** all six repository groups and three families match the GUI
  group store member-for-member, routing included (verified in
  `providers.json` and `magpie groups`).

## Automatic slots in the repository-managed OpenCode configuration

"Heavy models are manual-only" is enforced as an allowlist on automatic
routes, not as a denylist of provider catalogs (which churn and collide
with the routing catalogs): the deployment-written automatic slots in
`opencode.jsonc` may name only `magpie/group/workhorse` and
`magpie/group/advisor`.

- Default `model`: written by Magpie's wiring step from `wiring.tsv`
  (the template's gateway-migration render declares the same route as a
  default; stage order makes Magpie the last writer, and a test pins the
  template value to the wiring row). Interactive or `-m` selection does
  not persist into this key — sessions in the store ran native models
  while the config default stayed on the cheap route — so a drifted
  device value is a manual choice, not an automatic-path violation, and
  it is not forced.
- `agent.title`, `agent.summary`, `agent.compaction`, `agent.explore`,
  `agent.general`: pinned to `magpie/group/workhorse` in the gateway
  render (template defaults; a device record wins). These are the
  automatic paths OpenCode would otherwise inherit from the session
  model. `small_model` is not a key in the pinned 2.2.0 schema and the
  live 2.5.0 loader translates it into the title agent, so the
  schema-native title record is the pin. `agent.build` and `agent.plan`
  stay unpinned on purpose: they follow the session's manual choice.
- `agent.supervisor`: `magpie/group/advisor` (existing supervision row).

One explicit exception, catalog-owned rather than leaked: the two
allowlisted routes contain members whose names also appear on native
heavy lists — `group/workhorse` drains through `zed/gpt-6-luna` and
`group/advisor` through `minimax-cn/MiniMax-M4`. Those are deliberate
`groups.tsv` memberships on subscription providers, reviewed as routing
intent; removing them is a `groups.tsv` decision, not an OpenCode
configuration fix, and this audit does not claim they are automatic-free.

## Supervisor models are Magpie groups

Every enabled supervision pair names a gateway group as its supervisor —
`group/advisor` (Claude Code, MiniMax Code, OpenCode) or `group/conductor`
(Codex) — never a model the client specifies itself. The catalog
validation already restricted the column to declared groups and now
rejects any group but those two; a catalog test also pins the shipped
values for every row, including the
gated Kimi Code and Qoder rows (which carry `group/conductor` but stay
disabled: neither client is wired to the gateway and neither mechanism
has an adapter, so enabling them would point at a route their sessions
cannot reach; neither live config holds a supervisor record). Pi and DSH
are route-only and have no supervisor. The Codex payload definition
(`agent-definitions/codex/supervisor.toml`) is now test-tied to the
catalog route it claims to carry.

One live exception heals at the next apply: MiniMax Code's
`defaultAdvisor.model` currently names the agent-native
`minimax/MiniMax-M4` (drifted by a GUI-side edit after the 2026-12-08
apply; `dotfiles-magpie status` reports it). The repository editor
already writes `custom_provider:magpie/group~advisor` and a test asserts
those exact bytes; no other enabled agent names a native supervisor
model (Claude `advisorModel` is `group/advisor`, OpenCode's supervisor
record is `magpie/group/advisor`, Codex's definition is
`group/conductor`, and Claude's subagent model, where set, is
`group/conductor`).

## Fixes applied with this audit

- `deployment/magpie/picked.tsv`: drop `zed/gpt-6.1-sol` from every agent.
- `deployment/magpie/models.tsv`: drop the dead `zed.sol` role
  (delisted model, referenced by no group).
- `deployment/client-settings/opencode.jsonc.tmpl`: disable the native
  `opencode-go/qwen4-max` model unconditionally, with the reason recorded
  inline; in the gateway-migration render, declare the default model and
  pin the automatic agent records above.
- `deployment/client-settings/policies.json`: force the
  `providers.opencode-go.models.qwen4-max.disabled` leaf on every merge.
- `docs/MAGPIE.md`: record the delist, the forced native-model disable,
  and the automatic-slot allowlist.
- `tests/test_magpie.py`: visible-containment expectation now names
  `zed/gpt-6-luna`; fake gateway mirrors the delist; the gateway
  migration test asserts the disabled leaf, the agent pins, and the
  automatic-slot allowlist; catalog tests pin every supervisor route to
  `group/advisor`/`group/conductor` and tie the Codex payload definition
  to its catalog route. `tests/test_agents.py`: the pinned-config
  gate now asserts the disabled leaf renders.

Verification boundary, stated plainly: the simulated-home applies did
**not** exercise this change end to end. They abort at
`apply-source.skills` (stage 31, the pre-existing `lark-base` checksum
failure) before `apply-source.client-settings` (stage 34) and
`magpie-apply` (stage 70) run, so they prove catalog rendering and that
pre-existing failure only. Template and merger coverage comes from the
merger/migration test suites (422 tests in `test_magpie.py`, plus the
CodeGraph deploy suite) and the live 2.5.0 temp-config runs above. The
pinned-era 2.2.5 binary has since executed both halves: the
`DOTFILES_TEST_OPENCODE` gate passes with its new disabled-leaf
assertion, and the migration-render temp config (agent pins plus the
disabled leaf) loads on 2.2.5 with the same agent models as 2.5.0 and
denies `opencode-go/qwen4-max` at run time (`provider.no-route`),
while a catalog-present free sibling still runs. Two structural limits
also stand: Codex's supervisor
definition carries no provider, so `group/conductor` resolves only in a
`codex -p magpie` session (already documented in `docs/MAGPIE.md`), and
the payload copier preserves an unrecorded device
`~/.codex/agents/supervisor.toml` — reported by status, not healed.
The gate also covers only the managed global files: a project-level
OpenCode or Claude configuration naming a native supervisor model is
outside `status` and every test here, by design.

Nothing is live yet: on this machine `qwen4-max` is not blocked, the
MiniMax advisor still names the native model, and the GUI picked lists
still carry the dead zed entry. A complete repository change is not a
closed exposure; closing it needs the authorized real-home apply, which
will also revert the GUI-side Claude tier and Codex profile edits noted
above — that side effect belongs in the authorization request.

The fixes take effect on this host at the next bootstrap/magpie apply:
the rendered catalogs refresh, `picked_write` drops the dead entry from
the GUI settings, the OpenCode merge forces the disabled leaf, and the
MiniMax advisor editor rewrites the drifted advisor model to the Magpie
group. Nothing was applied to the real home for this audit.

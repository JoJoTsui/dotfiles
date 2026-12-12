# Agent instruction and skill audit

## What earned context

For skill selection, use the domain references. For offline Magpie route
lookup, use the minimal root. Neither task justified the full bundle.
The [registered replay](preregistration-structured-replay.md) required the
larger set to gain at least two median points with no drop in median probe
points. Missing grades had to leave the decision unchanged across their
full range.

| Task | Arm | Three totals /100 | Median /100 | Probe median /80 |
| --- | --- | --- | ---: | ---: |
| Skill selection | A full | 70, 88.5, 6 | 70 | 55 |
| Skill selection | **B domain** | 68.5, 70.5, 70 | **70** | **55** |
| Skill selection | C minimal | 5.5, 11.5, 0–20 | 5.5–11.5 | 0 |
| Offline routes | A full | 28, 13.5–93.5, 24 | 24–28 | 20 |
| Offline routes | B domain | 27, 29, 29.5 | 29 | 20 |
| Offline routes | **C minimal** | 29, 26, 28 | **28** | **20** |

- [Skill selection](preregistration.md) moved the five academic skills behind
  a bundle while preserving named selection. All B submissions passed default,
  bundled and named selection. All missed the lock. Only A2 kept the catalogs
  aligned and it missed runnable coverage. A3 earned zero probe points. All
  three C submissions earned zero probe points. Both judge passes missed C3.
- [Route lookup](preregistration-routes.md) required an offline query while
  keeping live operations guarded. All eight executed diffs scored only the
  existing guard and refusal points. Eight workers reached the turn cap.
  A2 contained executable prose before the guard. Its runtime score stays
  unknown from 0 to 80. B gained only one median point over C. The separately
  implemented command passed all 80 probe points. No trial gets those points.

Each of 18 fresh GPT-5.4-mini sessions used a clean parentless commit,
identical non-guidance files, isolated file tools and a 28-turn cap. A exposed
the full baseline, B the task-specific references and minimal root, C only
the minimal root. B and C had no packaged skill library. No shell, Git history,
sibling checkout or transcript was available. MiniMax-M4 graded anonymized
candidate diffs and artifact evidence twice for up to 20 points. The judge
received no assignments, checkout paths, Git identifiers or worker notes.
The diffs still carried clues. Every A and B selection submission edited
`docs/AGENT_PAYLOAD.md`, which C lacked. Only A2 edited `README.md`.

An earlier minimal tree exposed a T9K runbook. Later package inspection
found ten missed TOML and YAML prompts. We excluded the runbook from the
restricted arms and reran all 18 cases with the ten prompts available to A.
No new prompt returned body text. Two embedded prompts returned excerpts
only to routes A2. The scorecard uses only that replay.

The replay still exposed two test fixtures, the Humanizer and Show Me
`agents/openai.yaml` files. Humanizer includes a starter prompt. All B and C
workers saw both paths in listings. Search opened both files in all nine
selection trials and seven route trials. No worker received either body or
an excerpt. The harness now hides them, so the recorded trials cannot prove
complete isolation under the new filter.

On review, the original coverage check could give ten points for keywords
alone. We inspected all eight submitted test diffs. None exercised the
default, bundle and all five individual selectors. The ninth submission had
no tests. Rechecking the nine submissions against the trusted selector left
every probe score unchanged. The grader now binds each source review to
the test diff hash and leaves unreviewed coverage points unresolved.

## What the workers saw

All six original A headers reproduced byte for byte. The same builder
measures a 33.5% reduction on the staged inputs. This comparison measures
bytes. The edited tree has no separate performance score.

| Surface | Original | Staged |
| --- | ---: | ---: |
| Root AGENTS.md | 13,156 | 3,276 |
| Shared AGENTS.md | 10,124 | 9,277 |
| Skill descriptions with paths | 28,867 (64) | 22,075 (56) |
| Fixed header | 196 | 196 |
| Full initial system bytes | 52,343 | 34,824 |
| Managed instructions in Git | 31,239 | 16,067 |
| Skill overlays in Git | 22,507 | 23,382 |
| Repository text outside records and fixtures | 656,680 | 515,708 |
| Searchable default package text | 8,663,895 | 4,984,906 |

The first four rows add up to the full prompt. The repository total includes
managed instructions and overlays. Small tracked overlays replace larger
upstream files during publication.

B and C started at 346 bytes each. B made domain files discoverable.
The original exposure tables cover 959 paths per task. Selection searches
opened all and returned text from 43. Routes left 72 unopened and returned
text from 25. Separate tables record the two embedded prompts. The root
was injected even when no file operation opened it.

- Selection directly read `README.md`, `docs/AGENT_PAYLOAD.md`,
  `docs/SKILL_REVIEW.md` and `docs/verification/agent-stack-unification.md`.
  The original payload guide reached every selection worker in A and B.
- Routes directly read `README.md` and the repository setup-pstack overlay.
- No worker directly read a packaged skill. Search excerpts came from
  `academic-paper`, `academic-paper-reviewer` and `setup-pstack`.
  No body text from the other 135 packages reached a worker through file tools.

Three replicates compare whole bundles on two deployment tasks. They cannot
establish the value of a particular guide or unrelated specialist workflow.
The [guide-only follow-up](preregistration-payload-guide.md) passed local
controls. Automatic approval review denied sending checkout excerpts to a
hosted worker without explicit authorization. It produced no worker or judge
scores. The shorter payload guide therefore retains only operator decisions
and references to tested selection behavior.

## What changed

- The catalog went from 185 to 184 skills and from 138 to 128 defaults.
  Withdrew `academic-pipeline` after all three copies showed 13 references to
  nine missing plugin assets. Independent installs survive reapply.
  `academic-paper`, `academic-paper-reviewer`, `deep-research` and
  `sr-screener` remain individually selectable and grouped under `academic`.
- Moved `graphify`, `wt-switch-create`, `reflect`, `caveman-compress` and
  `make-bot-ui` to opt-in. These depend on an existing graph, duplicate a
  Claude plugin, modify device skills, rewrite an input file, or require Grok
  Bot respectively. Kept the named `grill-me` wrapper used by `ask-matt`.
  No device installation changed during this audit.
- Replaced copied selection tables, runtime routes, installer order, client
  matrices and theme choices with executable lookups or tests. Reduced the
  payload guide from 28,784 to 6,802 bytes, deployment contract from 22,836 to
  9,177 and skill review from 15,548 to 3,171. Removed duplicated generic
  Archify guides, Worktrunk references and Impeccable fallback instructions.
- Added tests for catalog/lock parity, opt-in and retirement in three roots,
  package contents, stale budget exceptions, client overlays, offline route
  mutations and installed output. Public apply checks cover generated Pixi
  manifests, device overrides, credentials, startup, legacy opt-in and
  read-only proxy behavior. Root and shared budgets are 3,500 and 9,600 bytes.
- Regression cases caught a stray end marker rewriting device instructions,
  an empty Conda activation snapshot overwriting unrelated session changes,
  missing Herdr hook restoration and Windows scratch creation on a foreign
  runner before a rejection report. The fixes passed focused replays.

## Inventory and limits

With both fixtures counted, the original 274 tracked surfaces total 1,940,684
bytes. No tracked Cursor rules were present. The staged inventory covers
287 surfaces including records and fixtures. Every tracked unit selected for claim review has
evidence, 8,920 originally and 8,013 now. Of the latter, 1,473 restate
behavior, 2,590 can be checked mechanically and 3,950 require judgment.
These counts include historical specs and issues. Operator references and
authority decisions remain where the trials cannot justify removal. Many
historical or descriptive statements still repeat checks. A classification
alone does not establish enforcement.

All 184 pins have text projections. The 1,228 published text files match
across both adapters, including the two Archify files verified from its
pinned Git archive. All 184 root files have distinct SHA-256 hashes. The only
identical file across packages was a 43-byte invocation policy shared by
Archify and Show Me. This comparison cannot rule out conceptual overlap.

Of 74,783 external and projected skill units, 3,348 have
review evidence, 2,925 have syntax checks alone and 68,510 classifications
remain provisional. The offline Lark parser checked 586 option occurrences.
It rejected nine in Sheets and OKR and left one Mail option unverified.
The evidence lists each discrepancy. No vendor checkout was edited.

## Verification

Before review, simulated Linux and T9K applies and standalone Nushell startup passed.
The clean Linux snapshot ran 1,837 tests in 4,704 seconds with 1,588
passes, 249 skips and no failures. The later edits affected five guides,
the ledger and report, a palette assertion and Windows report setup.
Focused checks covered the changes. All ten theme cases, 38 documentation
and audit cases and 37 PowerShell adapter cases passed. Deployment ownership
ran 156 cases with 11 skips. Provider selection and PATH ran 46 with two
skips. PowerShell ran on Linux. Native Windows and macOS acceptance remain
unverified. No real account-home apply, system install or push was performed.

## Evidence

The local `instruction-audit-results.zip` under
`~/.codex/worktrees/profile-rules-20261211/` preserves the pre-review results.
The adjacent `review-tables/` directory includes the two fixtures and the
revised inventories. The original archive contains these files.

- `audit-tables/files.tsv` joins 1,554 file paths to byte counts,
  classifications and per-trial access. Check availability before inferring
  non-use. Empty exposure cells mean no event.
- `audit-tables/skills.tsv`, `prompt.tsv`, `injected-skills.tsv` and
  `scorecard.tsv` give package decisions, prompt costs and results.
- Each task under `structured-prompt-replay/` has `never-opened.tsv`,
  `no-body-returned.tsv`, access channels and per-run scores.
- `inventory-final-baseline/claims.tsv`, `inventory-final-working/claims.tsv`
  and `inventory-verified-packages/current-unix-package-claims.tsv` record
  each claim, its source range, category and review status.
- Run `python3 verify_results.py` after extraction to check the receipts,
  recompute the medians and verify the package projections.

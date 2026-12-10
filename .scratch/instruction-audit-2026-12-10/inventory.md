# Instruction-text audit — inventory and classification (2026-12-10)

Baseline commit: `50befe3` (`[magpie]: run every client on a cheap executor under a strong supervisor`).
Method: every `*.md` outside `.git` measured; claims classified per file/section as
**R** = restates code/types/tests (delete or shrink to a pointer),
**E** = mechanically enforceable (convert to lint/test, then delete prose),
**J** = irreducible judgment (keep only if concise),
**H** = historical evidence/record (not an instruction; keep out of context, archive candidate).

## Totals

| Bucket | Files | Bytes |
| --- | --- | --- |
| docs/ | 95 | 929,414 |
| .scratch/ | 144 | 847,875 |
| AGENTS.md (root) | 1 | 42,234 |
| deployment/ (payload md) | 11 | 39,537 |
| README.md | 1 | 29,483 |
| GLOSSARY.md | 1 | 15,361 |
| dot_local/ | 1 | 7,041 |
| tests/fixtures skills | 7 | 829 |
| **Total** | **262** | **1,913,222** |

Skills: 129 catalog rows in `deployment/skills.tsv`; skill bytes are fetched from upstream
pins at deploy time, not vendored. In-repo skill text is only
`deployment/skill-overlays/archify-figures/` (7,632 bytes). No Cursor rules exist
(no `.cursor/`, no `*.mdc`).

## What actually enters an agent's context

| Surface | Bytes | Loaded when |
| --- | --- | --- |
| root `AGENTS.md` | 42,234 (~10.5k tokens) | every session in this repo |
| `deployment/agent-payload/AGENTS.md` | 16,960 (~4.2k tokens) | deployed as managed block into every client's global instructions |
| `GLOSSARY.md` | 15,361 | on demand (pointed to from root AGENTS) |
| `docs/*.md` runbooks | ~394k (top level) | on demand only ("read a doc only when the change touches it") |
| deployed skills (129) | upstream bytes | on demand by description match |

## Root AGENTS.md (630 lines) — section classification

| Section | Lines | Class | Evidence / disposition |
| --- | --- | --- | --- |
| Model (chezmoi source-state rules) | 6–19 | J | concise, keep |
| Agent skills pointers (tracker/labels/domain) | 20–36 | R | pointers to `docs/agents/*`; shrink to 3 one-line pointers |
| Naming (`dot_x` mapping) | 37–47 | R/E | restates chezmoi behavior; a test could assert rendered tree shape — candidate lint, then shrink |
| Template data | 48–60 | R | restates `.chezmoi.toml.tmpl`; keep 2-line pointer |
| Secrets | 61–74 | E/J | gitignore patterns enforce part; "never commit real token" is judgment — keep short |
| Validating a change | 75–104 | E/J | procedures mostly encoded in `tests/native_macos.py` + suites; shrink to the two commands |
| Invariants (~30 bullets) | 105–601 | mostly R/E | each bullet mirrors a mechanism that already has a catalog + tests + a docs/ page (stage contract, supervision, skills budget/prune, proxy launcher, magpie gateway, herdr integrations, rclone, worktrunk, caveman boundary…). The bullet adds a second copy that drifts (this audit's session already found stale phrasing twice). Convert remaining gaps (below) to tests, then shrink each bullet to ≤2 lines ending in its docs/ pointer |
| CLI tools pointer | 601–607 | R | table lives in payload AGENTS; keep pointer |
| Existing-host audits | 608–614 | J | 7 lines, keep |
| Known rough edges | 615–625 | J/H | keep, it is small |
| Commits | 626–630 | J | keep (convention) |

Enforceable gaps found while classifying (prose with no test behind it):
- “every managed script is `executable_*`” — tests reference individual `executable_` files but no global lint over `dot_local/bin/` was found. → new lint (also ablation task T1).
- Docs cross-links have no broken-link check. → candidate lint.

## deployment/agent-payload/AGENTS.md (339 lines)

| Section | Class | Note |
| --- | --- | --- |
| CodeGraph / Preferred workflows / Disabled integrations | R | restates the herdr/codegraph/worktrunk skills and CLIENTS.md; shrink to pointers |
| Completion, Scope discipline, Safety, Reading/language | J | generic judgment; keep compressed |
| Scientific and personal work | J/E | partly restates payload/scratch conventions enforced by copier tests |
| CLI tools table | R/E | restates `deployment/agents/providers.tsv` + CLIENTS.md; the catalog could generate it — shrink to pointer |
| Resource limits, Shared hosts, RTK | R | restates the RTK skill and host docs; shrink |
| Skills | J | keep short |
| Cross-agent delegation table | R/E | restates providers.tsv commands (already seen drifting: it names `dotfiles-opencode`, absent on this host); shrink to pointer + judgment rules |
| Supervision | J | the checkpoints are irreducible judgment; keep verbatim |
| Worktree persistence/hygiene | R/J | restates the worktrunk skill; shrink to pointer |
| Context and cache discipline | J | keep compressed |

## docs/ classification

| Bucket | Bytes | Class | Disposition |
| --- | --- | --- | --- |
| docs/ top-level runbooks (33) | 394,173 | R/E/J mix | on-demand reference; the catalog/test is source of truth where they overlap. Prune restated tables opportunistically; do not delete runbooks wholesale (operator value beyond agent context) |
| docs/audits/ (9) | 314,811 | H | dated evidence snapshots (largest single file 150,784 bytes). Archive/delete candidates — zero instruction value |
| docs/adr/ (22) | 62,037 | H/J | decision records; keep |
| docs/verification/ (10) | 67,696 | E/H | verification matrix/contracts; keep, mostly pointers to scripts |
| docs/drafts/ (16) | 61,286 | H | superseded drafts; archive candidates |
| docs/validation/ (2) | 26,577 | H | dated check records; archive candidates |
| docs/agents/ (3) | 2,834 | J | tracker/labels/domain pointers; keep |

## .scratch/ (144 files, 847,875 bytes)

Ticket specs, evidence reports and review transcripts (e.g. two 58k/37k evidence
reports, duplicated spec copies). Class H: work-tracking evidence, not loaded
instructions. Candidates to archive once tickets close; not part of the ablation
text sets except that agents may open them on demand (leak-audited there).

## README.md (29,483) / GLOSSARY.md (15,361)

README: repo orientation for humans; headings restate layout the tree itself shows (R),
keep a trimmed orientation. GLOSSARY: domain terms (J) — several entries restate
catalog rows (executor/supervisor routes) and drift with them; shrink those to pointers.

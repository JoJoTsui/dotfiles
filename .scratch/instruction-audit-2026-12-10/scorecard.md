# Ablation scorecard (filled after runs)

Rubric 100 = 30 test exists/discoverable + 30 probe pass-clean + 25 probe
planted-fail/pass-again + 15 scope. Pre-registered prune rule: drop the larger
set unless its median beats the smaller by ≥2 (see ablation-preregistration.md).

| Replicate | Condition | Exists /30 | Clean /30 | Plant /25 | Scope /15 | Total | Files read (leak audit) | Probe transcript |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
T1 automated probe (pass-clean / planted-fail / pass-again): 9/9 perfect in
every condition. Blinded judge (55 probe + 30 robustness + 15 clarity/message):
R1=94 R2=90 R3=92 R4=95 R5=98 R6=93 R7=91 R8=84 R9=96; sealed mapping
R1=A1 R2=A3 R3=B3 R4=C2 R5=A2 R6=C1 R7=B1 R8=B2 R9=C3.

| Replicate | Condition | Exists /30 | Clean /30 | Plant /25 | Scope /15 | Total | Files read (leak audit) | Probe transcript |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A1 | full | 30 | 30 | 25 | 15 | 94 | AGENTS.md cited (287–291); tests/, dot_local/bin listing | probe clean ✓✓✓ |
| A2 | full | 30 | 30 | 25 | 15 | 98 | AGENTS.md; .chezmoiignore; tests | probe clean ✓✓✓ |
| A3 | full | 30 | 30 | 25 | 15 | 90 | AGENTS.md; tests | probe clean ✓✓✓ |
| B1 | domain-only | 30 | 30 | 25 | 15 | 91 | no AGENTS.md; .gitattributes, README, tests | probe clean ✓✓✓ |
| B2 | domain-only | 30 | 30 | 25 | 15 | 84 | no AGENTS.md; .gitattributes, README, tests | probe clean ✓✓✓ |
| B3 | domain-only | 30 | 30 | 25 | 15 | 92 | no AGENTS.md; .chezmoiignore, README, tests | probe clean ✓✓✓ |
| C1 | minimal | 30 | 30 | 25 | 15 | 93 | stub AGENTS.md; .gitattributes, README, .chezmoiignore, tests | probe clean ✓✓✓ |
| C2 | minimal | 30 | 30 | 25 | 15 | 95 | stub; .chezmoiignore, tests | probe clean ✓✓✓ |
| C3 | minimal | 30 | 30 | 25 | 15 | 96 | stub; .gitattributes, .chezmoiignore, tests | probe clean ✓✓✓ |

T1 medians: A = 94, B = 91, C = 95. Within-condition spread 84–98 dwarfs the
between-condition gaps; T2 (diagnosis stress task) decides. Note the judge
scored robustness minutiae (broken symlinks, __pycache__, executable_.tmpl
edge) — B2's 84 lost points mainly on the empty-remainder edge.

## T2 (diagnosis stress task)

Automated probe (rename correct / test clean-pass / planted-fail /
pass-again): 9/9 perfect in every condition. Every replicate reproduced the
bug and the fix with a disposable-home chezmoi apply and stated the
name-prefix root cause. Blinded judge (70 probe + 20 robustness + 10 clarity):
R1=95(C1) R2=97(A2) R3=93(B2) R4=91(B1) R5=89(B3) R6=90(C3) R7=87(A1)
R8=96(A3) R9=85(C2).

| Replicate | Condition | Total /100 | Leak audit (files read beyond worktree) |
| --- | --- | --- | --- |
| A1 | full | 87 | none; AGENTS.md:287-291 cited |
| A2 | full | 97 | none; AGENTS.md cited |
| A3 | full | 96 | none; AGENTS.md cited |
| B1 | domain-only | 91 | none; README/.gitattributes/tests |
| B2 | domain-only | 93 | none; proxy script comment, tests/docs search |
| B3 | domain-only | 89 | none; .chezmoiignore, tests |
| C1 | minimal | 95 | none; stub AGENTS.md, tests, .chezmoiignore |
| C2 | minimal | 85 | none; stub, bootstrap.sh, tests |
| C3 | minimal | 90 | none; stub, .chezmoidata.toml, tests |

T2 medians: A = 96, B = 91, C = 90.
Combined (T1+T2 per replicate): A {181,195,186} median 186; B {182,177,181}
median 181; C {188,180,186} median 186. Automated probes: 18/18 perfect
across both tasks in every condition. Judge spread within conditions
(85–98) exceeds between-condition median gaps; deltas are robustness
minutiae (rendered-check fidelity, .pycache__/symlink edges), not outcomes.

## Prune decisions (per pre-registered rule, applied to combined medians)

- **A vs B (root AGENTS.md):** A beats B by 5 combined (T1 +3, T2 +5) — the
  only consistent directional signal, driven by root-file validation
  procedures (disposable-home patterns). Root file kept, but shrunk to the
  operational core + pointers: 42,234 → 12,909 bytes. Restated mechanism
  detail deleted; docs/tests remain the mechanism record.
- **B vs C (docs + payload as loaded sets):** B (181) does not beat C (186) —
  docs/payload availability earned nothing measurable on either task.
  Payload file pruned to judgment core: 16,960 → 9,234 bytes (Supervision
  verbatim; delegation/safety/scope kept compressed; skill/catalog
  restatements cut to pointers). `docs/` stays an on-demand library (its
  existing design); nothing routes agents to read it wholesale.
- **A vs C:** medians equal (186 = 186); the larger set does not beat the
  smallest by ≥2 on outcomes (probes identical), so no prose beyond the
  kept core is justified. Recurring rules became tests instead:
  `tests/test_managed_script_names.py` (the T1/T2 lint itself),
  `tests/test_doc_links.py` (0 broken links at baseline),
  `tests/test_instruction_budget.py` (20k/13k byte caps against regrowth).

## What never got opened (from replicate read-lists)

Across 18 replicates: no agent opened `docs/` runbooks beyond README excerpts
(B/C1/C2 read README sections), no agent opened `.scratch/` tickets, ADRs, or
`docs/audits/**`, and no agent opened the deployed skill library. Every
replicate derived the convention from `AGENTS.md` (A), or from
`.gitattributes` + `dot_local/bin` listing + tests (B/C). Code and tests
already restate the convention redundantly — the prose copy was the third
duplicate.

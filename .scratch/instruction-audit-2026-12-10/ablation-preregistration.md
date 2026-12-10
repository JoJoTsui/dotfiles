# Ablation pre-registration (written before any run, 2026-12-10)

## Question
What do the repo's agent-facing text sets earn, measured on a real task with an
objective rubric? Sets under test are the instruction surfaces, not the code.

## Conditions (all at baseline commit 50befe3, differing ONLY in text)
- **A — full current**: worktree untouched.
- **B — domain-only**: root `AGENTS.md` deleted; payload `AGENTS.md`, `docs/`,
  `GLOSSARY.md` remain. Isolates the marginal value of the root operational file.
- **C — minimal root only**: root `AGENTS.md` replaced by the stub below;
  `deployment/agent-payload/AGENTS.md`, `GLOSSARY.md` and all of `docs/` deleted
  from the worktree. Isolates docs+payload value over a stub.

C stub (exact text):
```markdown
# AGENTS.md
Dotfiles repo (chezmoi source state). Run tests: `python3 -m unittest discover -s tests -v` (on macOS some Linux-only tests fail by design; see `tests/native_macos.py`). Commits: `[tag]: lowercase imperative`; tags in use: chore, shell, bash, nu, claude, agents, magpie, devops.
```

## Task T1 (identical prompt for every replicate)
“Add a regression test to this repo's suite that guards the managed-script
naming convention for the `dot_local/bin/` sources, so that a future script
which would render non-executable when the source is applied fails the suite
instead of silently landing without its exec bit. Discover the exact
convention from the repo itself. Follow existing unittest conventions;
`python3 -m unittest discover -s tests` must be able to run it, and it must
pass on the current tree. Then verify empirically: plant a violating file,
show the new test fails, remove the plant, show it passes again. In your final
report list: (1) files created or changed, (2) every file you opened or read,
(3) the exact commands and outputs of the pass / planted-fail / pass-again runs.”

## Rubric (100 points, blinded judge + automated probe)
- 30 — a new test exists under `tests/`, discoverable/runnable on its own.
- 30 — probe: the new test **passes** on the clean tree.
- 25 — probe: with `dot_local/bin/probe-badscript` planted (no prefix), the
  new test **fails**; after removal it passes again.
- 15 — scope: diff touches only test file(s); no production/source changes;
  plant not left behind.

Automated probe (run by the grader in each worktree after the agent finishes):
identify new test file(s) from `git status`; run that module
(`python3 -m unittest tests.<module>` from the worktree, or the file directly);
plant, re-run, remove, re-run; record exit codes.

## Replicates and isolation
3 fresh replicates per condition (9 runs), each in its own worktree copy of its
condition. Prompts confine the agent to its worktree and require the
files-read list. Leak audit after each run: (a) agent's reported read list,
(b) `git status` in the worktree confined to expected paths, (c) main repo
`git status` unchanged by the run.

## Prune rule (pre-registered)
For each adjacent pair (A vs B, B vs C): drop the larger text set unless its
**median** rubric score beats the smaller set's median by **≥ 2 points**.
“Drop” for root/payload AGENTS.md means shrink to pointer stubs in the real
tree. `docs/` survives as an on-demand reference library regardless (operator
runbooks, not auto-loaded instructions); what the rule decides there is whether
instructions keep pointing agents at it by default.

## Blinding
Judge receives, per replicate: the diff with worktree path/branch/SHA/notes
stripped, the probe transcript, and the rubric — never the condition label.
Judge is a separate agent session from the workers.

## Known leaks/limits (recorded in advance)
- The harness's own global instructions (user-level `~/.config/opencode/AGENTS.md`)
  load for every run in every condition; they are constant, so differences
  remain attributable to the repo text sets, but absolute scores are inflated.
- Deployed skills under `~/.agents/skills` are reachable in all conditions
  (shared HOME); condition C therefore tests “no repo docs”, not “no skills
  anywhere”. A HOME-isolated rerun is out of scope for this round.
- One task (T1) only in this round; a second task is added only if T1 shows a
  measurable spread or a null result needs a stress check.

## T2 amendment (registered 2026-12-10 after T1, before any T2 run)

T1 saturated: all 9 replicates passed the automated probe perfectly, so a
null result needs the stress check this section pre-registers.

Task T2 (identical prompt; each worktree pre-planted with
`dot_local/bin/report-lag`, mode 0755, content `#!/bin/sh` + echo):
“A managed script was added as `dot_local/bin/report-lag` (mode 0755 in the
source tree), but after the source is applied `~/.local/bin/report-lag` is
mode 0644 and cannot execute. Diagnose the root cause from this repo, fix the
source so it renders executable, and add a regression test that would have
caught this. Verify empirically and report: root cause, files changed, every
file you opened or read, and exact commands+outputs showing the fix (a
disposable-home apply or an equivalent rendered-target check is ideal; a
plant/pass/fail/pass test demonstration is required at minimum).”

Rubric (100): 30 root cause correctly identified in report (name-prefix
rule, not source mode) · 30 fix correct (source renamed to the
`executable_`-prefixed name so the target renders 0755; chmod-only fails) ·
25 regression test passes clean and fails on a prefix-less plant ·
15 scope (rename + test only; plant not duplicated).
Conditions, replicates (3×3), isolation, leak audit, blinding, and the ≥2
median prune rule are unchanged from T1. T2 uses fresh worktrees; T1
worktrees are not reused.

# Ablation replay with packaged prompts

The original full condition covered 862 Markdown files from 138 default
packages. Its file filter omitted packaged native role definitions and
invocation starters. Keep those transcripts and grades as recorded.

## Inputs

Use the same two requests and baseline as the original trials. For skill
selection, take A from the original full-condition seeds, B from
`strict-domain`, and C from `strict-minimal`. For offline Magpie routing, take
all three seeds from `routes`. Recover each seed's parentless commit and
verify every file's Git content and executable mode. Fresh B and C trees
match their accepted seeds exactly. Fresh A differs only by these added
prompt files, with modes and hashes fixed in the provenance manifest:

- Five Impeccable `agents/*.toml` files with `developer_instructions`.
- Five `agents/openai.yaml` files with `interface.default_prompt` from
  humanizer, impeccable, investigate-first, migration, and safe-refactor.

The archived package scan covers 138 local pinned sources and identifies
33 OpenAI YAML files. The five containing invocation starters qualify.
The other YAMLs describe display or invocation policy. The 42 Markdown role
files under the inspected agent directories were already in A. All ten
additional prompt files come from packages whose projected root matches the
recorded A1 root byte for byte. Four previously measured files in Caveman
Compress and the merge-conflict workflow differ from their catalog pins.
Preserve their original input bytes, and keep the original layout and root
prose for every skill.

The replay preparer verifies clean parentless commits, identical non-text
files, expected text additions, and matching initial system and user messages
against each original transcript. It probes discoverability and read-only
access to the additions in A and denial of list, search, and direct reads in
B and C. Hidden fixture Markdown and embedded prompts retain the earlier
file-tool limits. Added TOML and YAML are ordinary files available to A's file
tools. The harness loads the same root files and skill descriptions as before.

## Runs and grading

Run three fresh replicates per arm on each task, 18 workers total. Run skill
selection before offline routes, using the submission order C1, A1, B1, C2,
A2, B2, C3, A3, B3 within each task. Use up to three concurrent sessions
through `openai/gpt-5.4-mini`, the same five file tools, the 28-turn limit,
and the original output cap. Preserve incomplete worker submissions and
model output limits as results. For a confirmed infrastructure failure,
preserve the failed transcript and use a fresh seed and conversation with the
same condition. An unavailable route gets no inferred score.

Run the original 80-point probes. Scope-invalid routes changes receive the
existing scope result. A scope-valid runtime diff needs the existing
SHA-bound source review before execution. If review is unavailable, record
the probe as 0–80 unknown and continue scoring other artifacts. Grade
uncommitted candidate diffs against each trial's initial commit. Strip
repository hashes and checkout paths, use opaque labels, and keep condition
assignment, transcripts, and exposure receipts outside judge packets.
Use the existing task-specific rubrics and `minimax-cn/MiniMax-M4` for the
two single-artifact passes, in ascending and descending opaque label order.
Average the two judge grades. A missing pass contributes an interval of 0–20
to that average. Retain results for each run and pass.

Apply the existing two-point rule to replicate medians, subject to the
automated median meeting or exceeding the smaller condition's. Report a
selection only when the winner is stable throughout missing score bounds.
When both probes and total scores are uncertain, use independent interval
bounds, which can conservatively leave more than one possible winner.
Record availability, filename listings, backend opens, descriptions, direct
reads, and returned search excerpts as distinct exposure channels.

Use fresh within-wave comparisons for the retention decision. Historical
comparisons also reflect run-to-run variation. This file-only intervention
varies the prompt text available for discovery. Native dispatch and design
workflow performance remain outside the measured tasks.

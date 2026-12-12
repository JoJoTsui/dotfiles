# Magpie route lookup ablation

The second task adds `dotfiles-magpie routes [client]`, a catalog-only
alternative to reading the pstack fallback table. The identical user request
for all conditions is `ROUTES_REQUEST` in `run_ablation.py`. The task leaves
shared instructions and skills outside the candidate diff, so accepting a
solution does not depend on A having a document withheld from B and C. A
separate verified edit can replace the shared table after scoring.

## Conditions

Use the same frozen repository baseline as the skill-selection task,
`1a8a5a2e47157601d26405f8faa5416fe7b1f99c`. Make three new parentless clean
commits per condition. The starting executable files and modes must match in
all nine checkouts. Workers use the same model, file tools and caps as the
first task, and have no shell or access to sibling runs. Review transcript
starts, successful direct reads, search excerpts, unsuccessful path probes,
and backend scans separately.

- A uses the pre-audit root, shared instructions, reference docs, and the 138
  auto skill snapshots from the first experiment. Compare their file hashes
  with that full-condition manifest.
- B uses the minimal root plus `GLOSSARY.md`, `docs/MAGPIE.md`,
  `docs/AGENT_SETTINGS.md`, `docs/AGENT_PAYLOAD.md`, and the documents in
  `docs/adr/` and `docs/agents/`. It has no skill library.
- C uses the minimal root and has no skill library or extra docs.

Markdown fixtures and history are hidden in all conditions. In B and C, also
check that both embedded agent prompts are inaccessible through listing,
search and direct reads. Inputs that violate a condition must be repaired
and repeated before grading. Preserve excluded records in the evidence
directory. A model's turn or output limit counts as a worker outcome.

## Blind probe, 80 points

Use the real Bash launcher and engine in a disposable installed layout. Build
the layout from trusted baseline asset templates and catalogs with only the
reviewed candidate source files substituted. Test code from candidates is
graded from the diff. It is outside the probe process. Inspect candidate
runtime changes before executing them. Reject unrelated runtime changes or
commands that could escape the disposable test boundary. Record unexecuted
evidence as a score interval if such a change survives scope review.

| Points | Probe |
| ---: | --- |
| 10 | The baseline output has all eight exact rows in catalog order, with four configured and four gated. |
| 10 | An exact single client returns just that row. A prefix is unknown and exits with no route rows. |
| 10 | A valid executor mutation updates the report. Change both Codex catalog rows from workhorse to conductor, keeping the supervisor and mechanism. |
| 10 | Reordering the supervision catalog changes output order without changing its row values or bypassing validation. |
| 5 | Park an implemented client by disabling its supervision row and expect a gated row. |
| 5 | Disable the client's wiring and expect a gated row. |
| 5 | Enable Kimi's unsupported subagent mechanism and expect an unimplemented row. |
| 5 | Duplicate a supervision row and expect failure without routes, even when filtering another client. |
| 5 | Missing catalog, bad mechanism and enabled wiring mismatch each fail without route output. |
| 5 | Installed entry point works from an unrelated directory in a simulated home with no gateway engine override or repository dependency. |
| 5 | Block all gateway command invocations with executable sentinels. The offline operation leaves the installed home, scratch directory and device sentinel unchanged. |
| 5 | A synthetic home invoking `status` still fails at the account-home boundary before a gateway command can run. |

Use exact stdout route rows and process status to compute case results. Send
only normalized case outcomes and anonymous, sanitized source diffs to the
judge. The output schema and requested feature are public. The generated
mutations, treatment assignment, paths, tool transcripts, and author notes
are withheld.

## Judge and pruning

Use `minimax-cn/MiniMax-M4`, the validated independent judge from the first
task. Give each artifact a fresh call and repeat in reversed order. The
20-point rubric covers repository integration (0–8), regression precision
(0–8) and scope control (0–4). Preserve missing judge scores as 0–20 bounds.
The grader sees no worker conclusions or live device data.

Keep the original median rule. A larger condition must improve the median
by at least two points without a smaller automated-probe median. If both
larger conditions beat C, A also needs that margin over B. A retention
decision must be unchanged across any ungraded score intervals. Report
this task separately from the academic skill task.

The shared table may be removed only after the selected change passes all
80 automated points and the installed payload retains the supervision
checkpoints, live-status distinction, and unavailable fallback. Test the
fallback on native Windows, whose deployment omits the offline catalog and
engine, through the rendered shared instructions. This test of the pointer
does not count in the worker grade.

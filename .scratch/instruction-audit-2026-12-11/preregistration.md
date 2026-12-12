# Skill selection and instruction ablation

## Work request

Move the five standalone skills from Imbad0202's academic research suite out of the default installation. A user should be able to install the suite with `DOTFILES_SKILLS=academic` or continue to select any one of its five skills by name. Leave the other skill selections as they are. Update the user-facing documentation and the relevant regression coverage.

The catalog currently installs five standalone skills automatically. They do not include the shared protocols, hooks, or plugin commands shipped by the full upstream plugin. The request exercises a real default-selection decision surfaced by the skill audit. It crosses the catalog, the Unix and native Windows consumers, documented opt-ins, and their neighboring verification. The probe does not require network installs.

## Conditions and assignment

- **A** uses the baseline root instructions, the shared payload, repo docs and rules, and the current deployed copy of the catalog's automatic skill set. Skill descriptions can be discovered through the tool index. A skill body must be opened to read its instructions. Historical audit reports are withheld in all conditions. Record missing managed default skills and the origin of the snapshot. Device-only and opt-in skills are outside the default profile being measured.
- **B** has the minimal root plus the glossary, ADRs, and the repository domain, skill payload, Caveman and skill review references. It has no discoverable skill library.
- **C** has the minimal root only. It has no discoverable skills or extra guidance. Markdown fixtures used as test data are hidden from the tools in all conditions.

Root minimum: `This repository manages dotfiles through Chezmoi. Work only on this checkout. Apply and exercise changes only in disposable homes. Keep credentials and device state outside the checkout.`

Three independent fresh replicates per condition use the same worker route (`openai/gpt-5.4-mini`), request, tool definitions, maximum steps, and baseline code, catalog, and test data. Conditions are clean, parentless Git commits with the same code tree. Changes to the visible instruction surfaces are the experimental manipulation. Each replicate has a separate root and conversation. The file tools restrict operations to the own checkout and log the paths returned to the worker. The model cannot use shell, network, host homes, Git history, Git metadata, sibling roots, or harness output. The worker's claims about reading and verification are never evidence. Record automatically supplied text separately from content returned by the read and search tools. Any worker infrastructure failure is reported and retried under the same condition and settings. A worker's incomplete change within the allotted steps is a result.

## Automated probes, 80 points

- Default selector (15). None of the five academic skills are selected without an opt-in, and the rest of the active catalog is preserved including pins, sources and paths.
- Bundle selector (15). `academic` selects the exact five intended names as well as the automatic profile. An unrelated bundle never selects those five.
- Name selector (15). Each name independently adds only the requested academic skill, preserving the default profile and existing parsing semantics for combined requests.
- Catalog integrity (15). All five rows keep source, ref, and path and their checked-in lock selection changes with them without repinning. No skill is disabled or newly added, no unrelated metadata changes, and the diff is limited to the catalog, lock, selection docs, and directly relevant verification. Check the Bash selectors with a fresh HOME and identical trusted source, swapping in only parsed and validated candidate catalog data.
- Behavior coverage (10). The submitted regression coverage specifies default, explicit bundle, and per-name outcomes through a selector entry point. Grade from the changed source. Candidate test code must be inspected before execution. A probe that cannot safely run is recorded as unverified.
- Deployment parity (10). The existing Windows and Unix paths keep consuming the same `DOTFILES_SKILLS` metadata, without a platform-specific branch or magic new tag in production code. Public native verification is recorded as skipped if PowerShell is unavailable.

Structure and references in the mechanism can score without the candidate author claiming verification. Missing baseline docs in an arm may be restored only if directly needed for the work request. Compare against the arm's own clean tree.

## Blinded judge, 20 points

A separate DeepSeek route (`opencode-go/deepseek-v4.1-flash`) reviews sanitized diffs and probe results for correctness of operator guidance (0–8), regression test precision (0–8), and justified change scope (0–4). No worker notes, model name, history, filenames from the harness, Git blob IDs, or conditions. Score each independently in the same request, then repeat with reversed order and average the two scorecards. Record disagreement and any content that inherently reveals treatment. Do not send candidate prose reports to the judge.

Provider deviation recorded before any scorecard was returned or labels were opened. DeepSeek returned HTTP 502 on both attempts. The verified MiniMax route (`minimax-cn/MiniMax-M4`) receives the same packet, rubric, and order settings. If either pass fails, record the failed judge attempt before reassessing.

The whole-packet MiniMax request also returned HTTP 502. Keep that provider and split the frozen label order into batches of three. Reverse both batch order and order within each batch in the second pass. This changes request size and peer context, with identical per-output data and intended independent scoring. Sealed assignments remain closed until both passes finish.

The three-output requests also failed. MiniMax completed a single-artifact diagnostic. Request one artifact per fresh judge conversation, twice per artifact in reverse sequence, and use the same aggregate rule. With each artifact alone there is no within-conversation position or peer-output effect. The diagnostic was checked only for successful transport and did not enter the scorecard.

Single-output requests returned valid, truncated, and failed responses. Cache the first rubric-valid reply for each label and pass. Retry only a transport failure or schema-invalid reply, with unchanged content and settings and at most three new attempts per missing reply. Preserve invalid responses and error status for review.

MiniMax returned HTTP 502 on every retry for one anonymous artifact. Give both passes for that artifact to the verified Kimi route (`kimi-code-cn/kimi-for-coding`), with identical data and criteria. Compute a sensitivity range for its entire 0–20 judge component when interpreting the result. This provider difference is a scoring limitation.

The same artifact returned HTTP 502 through Kimi as a JSON-encoded packet.
Keep all its bytes and use section-delimited text for the diff and probe
instead. Finish scoring other artifacts if the provider still fails. Report any
missing grade as a 0–20 bound, and apply the prune rule only if the result is
unchanged throughout that bound.

The independent base-tree check after the first round found one shared product
runbook in C, along with the hidden test fixtures. The C workers received no
runbook excerpts, but the requested no-extra-documents condition is stricter
than the effective exposure that round measured. Keep the original scorecard.
Run three new C sessions with the runbook absent from the checkout, all fixture
skills and two embedded agent prompt templates inaccessible, and the same code
tree, prompt, model, and limits. Use
the same independent single-artifact judging. Compare the stricter C against
the already frozen A and B and show both comparisons. This correction is
registered before any of the three stricter C sessions starts.

The later domain-only snapshot check found the same deployable T9K runbook in
all three original B checkouts. The file was outside the B allowlist. No B
transcript returned a body or search excerpt from it or from either embedded
agent prompt file. Availability still differed from the registered condition.
Run three new B sessions from the same original code and catalog. Exclude the
runbook and hide both embedded prompt files from the B tools while preserving
the underlying non-text tree. Enforce the existing fixture exclusion with
the file tools. Before launch, verify the exact B document allowlist, identical
non-text bytes and modes to the frozen A snapshot, and denial of direct reads,
search and listing for excluded material.

Use the same request, worker route, limits, automated probes and single-output
MiniMax judge protocol used for strict C. Preserve all original runs and report
the original and corrected comparisons. Replace only B with the three new
scores when applying the registered threshold to frozen A and strict C. Score
changes across B batches include between-run variation and do not establish a
causal effect of a file whose body reached none of the original workers. This
correction is registered before any new B worker starts.

## Prune rule

Compare medians on the 100-point scale. A larger optional text set earns retention only if it beats the smallest set by at least two points and matches or exceeds that set's automated-probe median. If A and B pass, A must also beat B by two points to retain A's additional text. Keep the smallest set that satisfies the rule. Findings apply to the representative task and to the bundles actually varied. Remove failed prose from automatic injection and remove redundant agent docs outright when their operator function is covered. Safety and human ownership decisions outside the skill-profile task require their own enforcement before deletion. Operator runbooks, historical decisions, and fixtures are listed and analyzed as text surfaces but do not earn or lose their operator purpose by these scores. A skill that was unopened on this single task is a candidate for removal from defaults only when evidence of duplication, an unavailable dependency, or a separate operational reason also exists. Never treat absence from one trace as general evidence that a specialized skill is unnecessary.

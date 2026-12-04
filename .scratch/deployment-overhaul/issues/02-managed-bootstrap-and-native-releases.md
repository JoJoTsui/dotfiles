# 02. Resolve verified bootstrap and native releases when needed

**Status:** in-progress (first-manager checkpoint committed)

**Blocked by:** 01.

## What to build

New devices resolve qualifying upstream artifacts, and existing devices repair or explicitly update the selected native installation.

- [ ] Share resolution, verification, and installation recording after the minimal native first stage. Reuse native release and publication primitives.
- [ ] Migrate managers/runtimes, native Windows assets including PortableGit, Magpie, Mihomo including the temporary deployment instance, and the Atuin installation and history compatibility contract.
- [ ] Test correct and wrong target, missing trust evidence, accepted repair, explicit update, and failure preservation. Use a trusted alternative or report unavailable when verification is missing.

## Checkpoint: verified release resolution and the accepted installation record

The shared primitive is in place and committed. `deployment/releases.tsv` is the
release policy: one record per component and target with the provider, the
provider's own target name, the version policy, the channel metadata, the
asset, and the evidence that proves the bytes. `deployment/releases.sh`
resolves a candidate from the provider's stable channel, verifies it against
publisher-published metadata, and records the accepted result in the device's
`~/.local/state/dotfiles/installations.tsv`. `deployment/release-adoption.tsv`
is one-time historical evidence: it proves a pre-record installation by the
digest of the installed executable, so the adoption never trusts a probe
alone.

The first real manager is migrated end to end through `bootstrap.sh`:
`install_pixi` reuses an accepted installation, repairs a missing one from
the bytes its receipt names, adopts a proven legacy installation, resolves and
verifies a cold candidate, and advances only under an explicit
`--release-update`. The publication and the receipt are one transaction: a
failed record write restores the previous runnable version, and a failed
candidate never replaces it. An update never moves an accepted installation
backward.

The tests are local fixtures: `tests/test_verified_releases.py` replaces the
seam's three fetch functions, so no case reaches the network. It covers the
cold path, the warm path with no request at all, a wrong digest, missing trust
evidence, an artifact that reports another version, a corrupt policy, an
unproven file at the managed path, a proven legacy migration that distinguishes
the release archive from its extracted member, an accepted repair, unavailable
accepted bytes, an explicit update, a failed update, a refused receipt write,
a receipt artifact outside the policy, a receipt digest that is not a
SHA-256, a backward channel, and the publisher listing parser's exact-asset
binding.

### Checkpoint: native Windows minimal manager stage

`deployment/windows-releases.ps1` carries the cold native seam for the two
managers the stage needs before any managed runtime exists: Pixi and Chezmoi.
It reads the same `deployment/releases.tsv` rows, resolves the stable
`github-tag` redirect once, verifies the publisher's sidecar or checksum
catalog, and records the nine-column receipt in the selected home's
`.local/state/dotfiles/installations.tsv`. The receipt keeps the archive
digest (the artifact that can be fetched again) separate from the installed
member digest (the executable that must be proven before its probe runs).
Eight-column receipts remain readable, so a device is never unable to read the
record it already has.

The native lifecycle is reuse, adopt, repair, cold, and explicit update. A
warm apply hashes the installed leaf offline and runs the probe only when the
bytes match the receipt; a missing or modified leaf is repaired from the exact
artifact and digest the receipt names; a cold install and an explicit update
resolve the provider once and verify the candidate before publication. The
live manager is replaced in one filesystem operation; a failed receipt write
restores the displaced accepted bytes, and a kill between the replacement and
the receipt leaves the verified candidate live with the accepted bytes in a
transaction backup, which an offline retry restores after checking its digest.
A backup that is a link is never hashed or published; recovery copies a
matching regular file into a fresh sibling it owns, confirms the copy,
publishes from it, and preserves the source. A successful run removes only
its own GUID-named backup. A device file at a managed path
without a receipt or historical proof is
preserved and reported, never executed or overwritten.

An explicit update advances only to a strictly newer release. The comparator
orders dotted numeric versions with an implicit trailing zero, so `9.9.9.0`
equals `9.9.9`; a candidate that is older, equal under another spelling, or
not orderable at all (`9.9.8-rc.1`) preserves the accepted installation and is
reused or repaired from its own receipt at its exact accepted version. The
same rule covers a proven legacy installation with no receipt.

Historical adoption uses `deployment/windows-adoption.tsv` with the agreed
six-column record and the prior bootstrap's verified Pixi archive/member and
Chezmoi executable digests. The adapter ignores rows for other components and
targets, so the rows can move into the shared six-column
`release-adoption.tsv` (957bdb7) unchanged; consolidation then changes only
`$script:ReleaseAdoptionCatalog` in the native seam. Until then the shared
table in this branch still carries the five-column pre-957bdb7 schema, so the
Windows rows live beside it rather than forcing a mixed-schema file that the
Bash reader would reject.

`bootstrap.ps1` keeps its offline no-write `-Plan` and adds the release target
with each accepted identity. `-ReleaseUpdate LIST` (or `all`) validates the
scope before the plan, rejects components the native path does not manage,
and runs only `install-managers`; it is refused with `-ApplyOnly`,
`-AgentsOnly`, and `-AgentUpdate`. A scoped update plans and preflights only
the selected managers and the receipt: the optional agent, bundle, asset, and
Magpie catalogs are not read, no agent or CLI is advertised, and an unrelated
device alias cannot block the run. It creates no state before the stage:
scratch and the selected manager/receipt parents are created on demand behind
the safe-path guard. An apply holds a per-home manager lease from the state
preflight through the last receipt write; a second apply waits, the handle is
released by process exit, and a plan takes no lease. Apply-only still resolves
Chezmoi and never
installs Pixi. The remaining Windows assets (Bun, Atuin, PortableGit, Helix,
jq, Rustup) and the Magpie CLI keep their existing repository records;
`deployment/windows-assets.json` and `deployment/update_versions.py` are
untouched, so the updater still bumps the two rows this seam no longer reads.

Fixtures in `tests/test_windows_releases.py` (58 tests, PowerShell 7 on Linux)
cover cold install, warm offline reuse, provenance-checked repair, a modified
leaf, the exact-artifact repair refusal, missing trust evidence, a wrong
digest, failed-update preservation, explicit update and backward channel,
strict advancement (a pre-release suffix and an equal numeric spelling both
preserve the accepted version; a repair keeps its exact accepted version),
audited legacy adoption and repair, unproven device files, malformed receipts
and aliases, eight-column compatibility, wrong target, policy/adoption grammar,
the manager-scoped plan and preflight, `.exe` staging, receipt duplicate and
provider validation, interrupted and cold publication preservation with
digest-checked recovery that copies rather than consuming a matching device
file, and a gated two-apply lease case. The three publication-failure cases
(pre-publication copy, staged digest, refused receipt write) remain.
`tests/test_windows_deployment.py` (98 tests, 3 native skips) and the public
plan matrix also passed at the pre-follow-up checkpoint; the large suite was
not re-run after these focused changes. Native Windows PowerShell 5.1, the
native Windows filesystem, and the remaining native consumers are not verified
by this checkpoint.

### Open for the next increment

- A cold publication interrupted after the verified bytes become live but
  before the receipt write leaves an unrecorded, runnable manager. The
  ordinary retry cannot prove it, so it preserves the bytes and reports
  manual disposition instead of adopting or deleting them. That is safe but
  not self-healing. A confined pending-publication record written before the
  live replacement and validated on retry is the candidate design; it sits
  outside the current manager transaction and is not part of the copy/preserve
  recovery fix.
- The remaining native consumers are not migrated yet: Rustup, the native
  Windows assets including PortableGit, Magpie (including its signed channel),
  Mihomo and the temporary deployment instance, and the Atuin installation and
  history compatibility contract.
- The native adapter must not become a second copy of the decision and
  receipt module. The shared resolver and receipt implementation is reused
  once the managed runtime is available, with thin native publication
  adapters where the operating system behaviour differs. The cold Bash 3.2
  and PowerShell 5.1 paths keep only what the first verified manager needs.
- The policy and the adoption table still need the components above, and the
  retired manager digests in `deployment/update_versions.py` need the rest of
  their migration.

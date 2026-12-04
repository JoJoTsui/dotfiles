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

### Open for the next increment

- The explicit release update is scoped by component but still runs the
  ordinary deployment stages. It needs its own plan and execution path that
  shows the selected components and their prerequisites instead of revisiting
  skill pruning, settings merges, agent installs, and shell preparation.
- The remaining native consumers are not migrated yet: Chezmoi and Rustup,
  the native Windows assets including PortableGit, Magpie (including its
  signed channel), Mihomo and the temporary deployment instance, and the
  Atuin installation and history compatibility contract.
- The native adapter must not become a second copy of the decision and
  receipt module. The shared resolver and receipt implementation is reused
  once the managed runtime is available, with thin native publication
  adapters where the operating system behaviour differs. The cold Bash 3.2
  and PowerShell 5.1 paths keep only what the first verified manager needs.
- The policy and the adoption table still need the components above, and the
  retired manager digests in `deployment/update_versions.py` need the rest of
  their migration.

# Evidence behind the lifecycle design

- Yeast growth experiments found that functional requirements often appeared only under a specific environmental stress. The design inference is to test deployment claims under the conditions that can change them. A working default plan gives little evidence about missing artifacts, interrupted writes, a cold native runtime, or a delayed proxy. The experiments motivate condition-specific tests and give no estimate of software failure rates. [Hillenmeyer et al., Science](https://pmc.ncbi.nlm.nih.gov/articles/PMC2794835/)
- Nextflow checks the run's inputs and execution context and confirms that expected outputs exist before reusing cached work. The nf-core RNA-seq pipeline reports observed tool versions. Here, a device records what resolved and checks current outputs before skipping repair. Scientific reproduction may require stronger environmental constraints than workstation operation. [Nextflow cache and resume](https://docs.seqera.io/nextflow/cache-and-resume), [nf-core RNA-seq output](https://nf-co.re/rnaseq/3.26.0/docs/output)
- PyTorch checkpointing keeps optimizer state alongside weights for training resume. MLflow aliases let a stable name refer to a selected version. For deployment, preserve durable session identity and validate a candidate before publishing it behind the usual launcher. Prove behavior on each supported runtime. [PyTorch checkpoints](https://docs.pytorch.org/tutorials/beginner/saving_loading_models.html#saving-loading-a-general-checkpoint-for-inference-and-or-resuming-training), [MLflow model registry](https://mlflow.org/docs/latest/ml/model-registry/#concepts), [PyTorch reproducibility](https://docs.pytorch.org/docs/stable/notes/randomness.html)
- Homebrew and Pixi distinguish install/sync from upgrade. Bun can generate an exact lock in device state. This allows explicit updates and accepted-version repair without a repository pin cadence. The actual provider governs artifact availability and rollback. [Homebrew version behavior](https://docs.brew.sh/Brew-Bundle-and-Brewfile#versions), [Pixi global commands](https://pixi.prefix.dev/dev/reference/cli/pixi/global/), [Bun lockfile](https://bun.com/docs/pm/lockfile)
- GitHub release metadata provides asset digests, and immutable releases attest to the tag, commit, and assets. Verification depends on trust in the metadata and publisher. An integrity error stops a candidate before execution. [GitHub release API](https://docs.github.com/en/rest/releases/releases#get-the-latest-release), [GitHub immutable releases](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases), [TUF metadata roles](https://theupdateframework.io/docs/metadata/)
- Herdr uses current integration-reported references or resume commands. Eligible panes resume after attach supplies terminal context. Default-on native restore matters for explicit consent. State since the last snapshot can be lost on abrupt shutdown. Verify identity after a real PTY attach and verify host restart separately. [Herdr session state and restore](https://herdr.dev/tui/docs/session-state/), [Herdr resume command interface](https://herdr.dev/tui/docs/add-herdr-support/#report-the-resume-command)
- A listener may exist before its required route works. Recovery probes usable proxy and gateway readiness independently of process startup. [systemd service readiness](https://freedesktop.org/software/systemd/man/latest/systemd.service.html), [systemd unit ordering](https://freedesktop.org/software/systemd/man/latest/systemd.unit.html)

## Local observations for implementation

- Unauthenticated GitHub REST release discovery returned HTTP 403 for the PowerShell repository in this environment. The GitHub latest release redirects for Pixi, Chezmoi, Bun, Mihomo, Git for Windows, and Magpie succeeded. Rustup's stable TOML advertised schema version 1 and a release. Release redirects and stable metadata can identify candidates when API access fails. Verify an asset digest for the selected release before executing it. [Pixi releases](https://github.com/prefix-dev/pixi/releases/latest), [Chezmoi releases](https://github.com/twpayne/chezmoi/releases/latest), [Rustup stable metadata](https://static.rust-lang.org/rustup/release-stable.toml)
- Atuin's importer already checks SQLite schemas before the history merge and commits a receipt in that transaction. Its version condition reads a generated profile and currently derives the minimum from the package pin. Use a capability or verified minimum as appropriate and preserve the independent schema check and rollback test.
- Installed Herdr 0.9.5 help names `HERDR_CONFIG_PATH` for alternate config and `--session` for selection. Check where the selected version actually locates saved state and whether a running server rechecks the restore option before choosing a mechanism. [Herdr CLI environment variables](https://herdr.dev/tui/docs/cli-reference/#environment-variables)

## Native release evidence

- Pixi publishes per-artifact SHA-256 sidecars, including those for Unix bootstrap and native ARM64 Windows. Chezmoi publishes per-release checksum catalogs. Bun publishes `SHASUMS256.txt` and its signature as release assets. These providers permit discovery by stable release redirect and verification against the selected tag without using GitHub's REST API. Keep the asset naming and target mappings as policy data. [Pixi releases](https://github.com/prefix-dev/pixi/releases), [Chezmoi download verification](https://www.chezmoi.io/install/#verify-your-download), [Bun release assets](https://github.com/oven-sh/bun/releases/expanded_assets/bun-v1.4.5)
- Rustup provides the schema-tagged stable manifest and versioned per-target SHA-256 files. Confirm the checksum file’s exact target and parse the manifest with a finite schema. [Rustup stable manifest](https://static.rust-lang.org/rustup/release-stable.toml), [Rustup installer verification](https://rust-lang.github.io/rustup/installation/other)
- Git for Windows publishes the stable tag as text and signs portable executables in the production release workflow. The two sampled portable executables embedded a certificate naming Johannes Schindelin. Prove full Authenticode validity and expected publisher on native Windows before trusting that path. Use the official tag and target-specific asset convention. [Git for Windows stable tag](https://gitforwindows.org/latest-tag.txt), [PortableGit signing](https://raw.githubusercontent.com/git-for-windows/git-for-windows-automation/main/.github/workflows/git-artifacts.yml#L488-L536), [PowerShell Authenticode cmdlet](https://learn.microsoft.com/powershell/module/microsoft.powershell.security/get-authenticodesignature?view=powershell-5.1)
- Mihomo's upstream asset generator uses GitHub release metadata and its build has no checksum sidecar. The local official REST probe returned HTTP 403. Use a trusted packaging source or authenticated release metadata with the selected asset digest. Expose unavailable and preserve the active installation when neither works. Upstream's Linux x86-64 baseline is the `amd64-v1` variant. [Mihomo build and asset production](https://raw.githubusercontent.com/MetaCubeX/mihomo/Meta/.github/workflows/build.yml)
- Magpie's vendor Stable channel resolved independently of the GitHub latest tag. Its release feed publishes signed checksums and documents a fallback without the REST API. Preserve the publisher's Ed25519 verification policy with a verifier proven on each relevant target. Availability of a SHA-256 file alone leaves that policy unverified. [Magpie Stable metadata](https://raw.githubusercontent.com/yetone/magpie/channels/stable.json), [Magpie update contract](https://raw.githubusercontent.com/yetone/magpie/main/docs/reference.md#L3421), [signed release feed](https://github.com/yetone/magpie-releases)

Use current releases to test the rolling path, with deterministic tests for offline and failed verification. The release strings in these references identify the sampled evidence. Production policy obtains versions from the selected source.

Follow-up availability check: the public GitHub asset listings were reachable even while GitHub REST returned HTTP 403 in this environment. For both Linux Mihomo archives and the Windows Helix archive, the listing paired an exact download link with a SHA-256 labeled for the same asset. These listings establish that verified metadata is available through GitHub. Prefer a documented structured provider interface when available. A fallback parser needs to require the expected HTTPS repository, tag and asset, one matching digest, and failure on ambiguous or missing metadata. [Mihomo release asset listing](https://github.com/MetaCubeX/mihomo/releases/expanded_assets/v1.19.34), [Helix release asset listing](https://github.com/helix-editor/helix/releases/expanded_assets/25.07.1)

## Atuin history compatibility

The existing Linux fixture passed with Atuin 18.24.6 and a simulated profile
minimum of 18.0.0. It used temporary account and runtime directories, preserved
an existing history row, imported the requested row, kept its filter and
settings, survived deletion of the disposable runtime, and skipped the repeat
import. Use the current transfer-schema and receipt checks when replacing the
rendered catalog version with device acceptance. Verify a candidate on a copy
of existing history before publishing an update that can migrate the database.
[Atuin's database compatibility check](https://github.com/atuinsh/atuin/blob/main/crates/atuin-client/src/database.rs)

## Magpie publisher signature check

The official Stable marker selected 0.1.4916. Its release published 15 entries
in `SHA256SUMS` and an Ed25519 signature. OpenSSL 3.6.5 verified that signature
over the version line and exact checksum bytes using the upstream release
public key. Relabelling the same manifest with another version failed
verification. This Linux probe downloaded metadata only. The provider's own
updater also checks Sigstore workflow provenance for newer artifacts. Native
macOS and Windows verification remain untested.
[Vendor signing code](https://github.com/yetone/magpie/blob/main/internal/update/signed.go)
[Vendor verification policy](https://github.com/yetone/magpie/blob/main/docs/reference.md)

## Rustup publication check

The official Stable manifest selected Rustup 1.29.3. The versioned SHA-256
matched the Linux x86-64 installer. With temporary `HOME`, `CARGO_HOME`
and `RUSTUP_HOME`, the installer created the manager and its proxies without
installing a toolchain. The manager still reported 1.29.3 after moving the
staged bin directory to a second temporary Cargo home. This supports staging
before publication on Linux. The deployer's ownership checks and rollback
still need public-command coverage so unrelated Cargo tools and existing Rust
toolchains are preserved. [Rustup installation guide](https://rust-lang.github.io/rustup/installation/index.html)

## Bash 3.2 compatibility check

GNU Bash 3.2.57 was built on Linux from a tarball verified against GNU's
release keyring. The bundled generated parser was older than its grammar.
The scratch build used the call signature and helper from the signed grammar
to make the generated source compile.

With this Bash and the exact `28a2cf7` source, Linux, WSL and macOS offline
plans passed for x86-64 and AArch64 and left all six target homes absent. The
public Linux Pixi cold install, offline warm reuse and exact accepted repair
passed with disposable provider fixtures. A later working snapshot also
passed historical adoption, exact repair and offline reuse. These tests
exercise Bash 3.2 on Linux and leave the native macOS and WSL gates open.
[GNU Bash source and signature](https://ftp.gnu.org/gnu/bash/)

## Windows first-manager baseline

Five Windows adapter fixtures passed for `28a2cf7` under PowerShell 7.5.13
on Linux. They covered source-only application with device files preserved,
offline plans and phase selection, mirror validation, and bundle and native
asset selection. The native PowerShell 5.1 gate remains pending.

The official Pixi Stable redirect resolved to 0.85.0. Its
`pixi-x86_64-pc-windows-msvc.zip.sha256` file contained one matching Windows
archive checksum. The official Chezmoi Stable redirect resolved to 2.74.2.
Its release checksum catalog contained one matching
`chezmoi-windows-amd64.exe` row. The probe fetched metadata only. The existing
native Windows scope is x86-64. WSL keeps its own architecture selection.
[Pixi releases](https://github.com/prefix-dev/pixi/releases)
[Chezmoi download verification](https://www.chezmoi.io/install/#verify-your-download)

## Windows historical adoption proof

The prior Windows bootstrap catalog recorded Pixi 0.83.0 and Chezmoi 2.73.3.
Their checksum rows matched the official publisher metadata. The historical
Pixi ZIP also matched its checksum after download in scratch. Its sole
`pixi.exe` member had a different SHA-256 from the ZIP, so adoption uses the
member digest for the installed file and the archive digest for repair.
Chezmoi distributes the executable directly, so the same digest proves both.
No Windows executable was run. The draft PowerShell resolver also resolved
a current Stable version and matching publisher checksum for both managers
under PowerShell 7.5.13 on Linux. Native 5.1 remains pending.
[Pixi historical release](https://github.com/prefix-dev/pixi/releases/tag/v0.83.0)
[Chezmoi historical release](https://github.com/twpayne/chezmoi/releases/tag/v2.73.3)

## Cold deployment proxy ordering

The first Unix manager stage invokes the temporary deployment proxy before
installing Pixi or provisioning managed Python. The proxy invokes its
Mihomo installer before trying the Python profile builder. In a disposable
no-Python fixture, the real startup path reached the installer and then
reported direct downloads because it could not build the profile. A resolver
that always requires managed Python would fail earlier and could block the
first manager. Preserve a verified cold acquisition path or schedule the
verified runtime prerequisite before temporary proxy startup. Rehearse a
configured cold proxy separately from reuse of a healthy endpoint. The
explicit saved-session restore rules remain the recovery ticket's policy.

## Pixi capability and version floor

A publisher-verified Pixi 0.82.0 Linux x86-64 build synchronized the local
fixture with both concurrency flags, kept a healthy accepted package on warm
sync, advanced one requested package, and restored an accepted package to a
lost prefix. It also advertised the concurrency flags for `pixi exec`.
As with 0.83.0, a lost launcher could advance during ordinary sync and a
missing package file was not repaired in place. This establishes the same
lifecycle constraints for both tested releases. It gives no evidence that
0.83.0 is a minimum for these operations or that 0.82.0 qualifies every
platform-specific scenario. Retain the old pin only as historical adoption
evidence and derive runtime compatibility from behavior.
[Pixi 0.82.0 release](https://github.com/prefix-dev/pixi/releases/tag/v0.82.0)

## Shared adoption catalog rehearsal

A disposable export combined the in-progress Unix and Windows first-manager
changes. Moving the two Windows historical rows into the six-column shared
adoption table allowed both adapters to plan from the same source. A test
receipt carried distinct synthetic accepted Pixi versions for Linux and
Windows. Bash 3.2 and PowerShell 7.5.13 on Linux each reported its own target's
version and left the receipt checksum unchanged. Repeat this rehearsal after
integration with the temporary Windows-only table removed. Native Windows
5.1 and macOS verification remain separate.

## Scoped Linux Pixi install

A disposable export of the Unix draft ran the public Pixi-only release update
on Linux x86-64 with GNU Bash 3.2.57. The initial offline plan reported the
release update as its sole stage and left the target home absent. The install
resolved the official Pixi Stable channel, verified the release archive and
installed Pixi 0.85.0. The executable's SHA-256 matched the recorded installed
member digest. A follow-up plan reported 0.85.0 as accepted, and the target
had no Chezmoi executable. Only the Pixi release was under this live test.
[Pixi release](https://github.com/prefix-dev/pixi/releases/tag/v0.85.0)

## PortableGit publisher metadata

The official Stable marker and GitHub asset listing agreed on
`v2.56.1.windows.2`. The shared release-listing parser found one SHA-256
for the exact x86-64 self-extractor named `PortableGit-2.56.1.2-64-bit.7z.exe`.
The equivalent historical listing for `v2.56.0.windows.2` matched the old
Windows archive checksum. A request for the corresponding nonexistent
32-bit asset was rejected. This probe used metadata only. It did not
execute the self-extractor or exercise the native Authenticode path.
[Git for Windows Stable marker](https://gitforwindows.org/latest-tag.txt)
[Git for Windows release assets](https://github.com/git-for-windows/git/releases/tag/v2.56.1.windows.2)

## Mihomo historical adoption proof

All four historical Mihomo 1.19.29 archives matched the repository's
previously verified digest. A bounded streaming decompression produced a
separate SHA-256 for each installed binary for Linux and macOS on x86-64
and AArch64. None of the binaries was executed. The original Linux x86-64
`compatible` archive and the new naming scheme's `v1` archive were both
present for the sampled tag and had different published checksums. Retain
the exact historical artifact and its member digest for legacy repair,
while resolving later releases from the normal publisher policy.
[Mihomo historical assets](https://github.com/MetaCubeX/mihomo/releases/expanded_assets/v1.19.29)

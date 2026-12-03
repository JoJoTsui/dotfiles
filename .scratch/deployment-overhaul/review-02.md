# Native release checkpoint review

Both review axes inspected commit `28a2cf7` on the native release task
branch. The checkpoint remains open.

| Finding | Required evidence before approval |
| --- | --- |
| An adopted Pixi executable cannot be restored from its recorded archive because the receipt uses the member digest for both. | Adopt verified historical Pixi, remove its executable, and repair that same version from its exact artifact on ordinary apply. |
| The manager runs an unproven file, reuses modified bytes reporting the accepted version, or overwrites a nonexecutable device file. | Check the installed-member digest before probing. Reject the occupied unowned path without execution or overwrite. |
| A directory at the receipt path produces a false success. Plan reads a receipt through an alias outside the selected home and reports success for a malformed receipt. | Validate the receipt path and type on read and write. An invalid receipt fails before installation or successful JSON output. |
| Re-resolving a legacy update after a transient first lookup can downgrade it. | Resolve once and compare that candidate with the accepted or proven live release. Exercise a rollback of the provider channel. |
| Invalid, empty, or incompatible explicit update selections can run unintended stages or silently do nothing. | Public offline plan names the runnable scope and prerequisites. Public execution touches only that scope. Invalid requests leave no state. |
| Compound provider names pass catalog validation. The Windows pin updater can raise the Unix repair floor. | Test exact policy tokens and give the Unix capability floor an independent owner during migration. |

Cold install, healthy offline reuse, repair after cold install, preservation
on a failed candidate, preservation when a recorded release's channel moves
backward, and missing trust evidence passed local fixtures. The separate
adopt-then-repair probe failed with a SHA-256 mismatch on the exact commit.

Shared post-bootstrap policy and the remaining native consumers are still
open under [ticket 02](issues/02-managed-bootstrap-and-native-releases.md).
The native Windows and macOS gates have not run for this checkpoint.

## Pixi receipt follow-up

All 39 public release fixture invocations passed on exact commit `957bdb7`
under GNU Bash 3.2.57 on Linux. Independent probes verified historical
adoption followed by exact repair and offline reuse, refusal before executing
an unowned binary, same-version substitution repair, and preservation after
candidate or receipt publication failure. A legacy update made one provider
lookup and preserved the installed version when the lookup failed or offered
an older candidate.

This commit still needs corrections before integration. Plan can report
success for malformed or directory receipts. Plan and apply follow a receipt
parent symlink outside the selected home. With an accepted receipt, a device
directory at the Pixi executable path is moved to a hidden backup during
publication. The commit also references the undefined `RUSTUP_MINIMUM` in
the existing Rustup handler, which exits under Bash nounset even with the
current Rustup present. Scoped dispatch and the remaining providers are open.

Follow-up `e8e16d8` restored the existing Rustup pin name. The same healthy
Rustup fixture that had exited on an undefined variable passed under strict
GNU Bash 3.2.57. Receipt confinement and destination type checks remain open.

## Windows draft review

The draft PowerShell adapter produced ordinary and scoped Pixi and Chezmoi
plans under PowerShell 7.5.13 on Linux. Each scoped plan contained only the
manager stage. Empty scope, a conflict with the agents-only mode, and a
component still on the previous installer were rejected. None of the six
plans created its target home.

An injected stage-copy failure reproduced deletion of the previous Windows
Pixi executable before it could be backed up. The rollback handler must
distinguish files it successfully moved or published from pre-existing files.
Verify both a failure before replacement and a failed receipt write after
replacement. The executable-publish and native PowerShell 5.1 gates remain
open.

Later draft checks verified that the Windows staged-copy failure left the
previous executable intact. A failed receipt write after publication restored
the old bytes for an upgrade and left a cold destination absent. Unix draft
checks rejected malformed or aliased receipts before producing plan JSON and
preserved an existing directory at the Pixi executable path during update.
These checks need to be repeated against the next committed revisions.

## Unix receipt preflight follow-up

All 42 public release fixture invocations passed at `72de5ed` on Bash
3.2.57. Direct probes verified no successful plan JSON or provider request
for wrong-arity or directory receipts or for symlinks below the selected
home. A directory at the occupied Pixi path and its contents stayed in place,
and the previous receipt remained intact.

Two plan cases still block approval. A symlink passed as the selected home
can expose the target directory's receipt even though apply rejects that
home. A nine-field receipt with an invalid version string is reported as an
accepted installation. Check the selected home before reading its receipt,
and validate selected receipt fields before reporting accepted identity.

## Scoped Unix update draft review

The latest draft rejected both an aliased selected home and an invalid
receipt version without emitting plan JSON. A guarded Pixi-only update
advanced the fixture from 9.9.9 to 9.9.10 and called none of the unrelated
source, settings, skill, shell or other manager handlers.

Under normal defaults, an independent Pixi-only run still triggered the
unselected Magpie account-home guard. The plan advertised the gateway while
its only stage was the release update. The release update path also called
its handler directly instead of dispatching through the common stage network
policy, bypassing the configured proxy prerequisite. Cover these cases
without suppressing Magpie or transport selection in the test fixture.

A later Unix draft passed execution with default settings. The public update
no longer hit the unselected Magpie guard. An isolated configured-route
fixture observed the shared manager proxy stage, route setup, then the chosen
proxy on the release metadata request. The offline plan never called route
setup. The plan's top-level Magpie flag still showed the configured preference
while the update omitted the gateway. Repeat these checks on the committed
revision and verify that the plan represents effective scope.

## Strict release ordering

The full Unix draft release suite passed 63 tests under Bash 3.2.57. An
additional public update fixture then showed that Unix accepted
`9.9.9.0` over the numerically equivalent accepted `9.9.9`. The Windows
decision fixture also selected `9.9.9.0`, and selected an unorderable
`9.9.8-rc.1` over accepted `9.9.9`. Both drafts correctly retained
`9.9.9` when the candidate was the plainly older `9.9.8`.
Require a strictly newer qualifying release before replacing accepted bytes.
Test older, equivalent, unorderable, newer and exact-version repair cases.

After the ordering fixes, the Unix public Pixi update preserved 9.9.9 when
its provider offered the equivalent 9.9.9.0. The Windows decision fixture
preserved 9.9.9 for all three rejected forms and selected 9.9.10. The updated
Unix and Windows draft suites passed 65 cases on Bash 3.2.57 and 38 cases on
PowerShell 7.5.13 on Linux, respectively. Review the next exact commits before
integrating either draft.

## Exact Windows review and interrupted publication

Commit `d398d1d` passed 38 release fixtures and seven existing deployment
regressions under PowerShell 7.5.13 on Linux. Review found that the native
Chezmoi probe runs an extensionless staged executable and needs a real
Windows PowerShell 5.1 check with an executable suffix. A Pixi-only plan
still depends on unrelated Magpie metadata, and broad preflight rejects an
unrelated agent path alias. Plan also accepted duplicate or unknown-provider
receipts and followed a symlink above the selected home.

Interrupting the exact Windows fixture immediately after the live Chezmoi
file moved to its backup left the old receipt and backup intact and removed
the live executable. An isolated Unix public Pixi update reproduced the
same failure when its process was killed after moving the existing Pixi.
Both offline retries failed with the accepted manager still absent. The
release transaction must keep the executable available or recover the
verified accepted backup before resolving an external artifact. Test the
interruption boundary through the public entry point.

A separate same-directory Linux fixture retained the accepted backup while
publishing the candidate, using POSIX replacement and .NET `File.Replace`
under PowerShell 7. In each case the offline continuation checked the backup
SHA-256 against the old receipt and restored the accepted bytes. This proves
the recovery operation on those fixtures. The deployment transaction and
native Windows failure paths still need coverage.
[Microsoft file replacement](https://learn.microsoft.com/en-us/windows/win32/fileio/moving-and-replacing-files)

## Exact scoped release checkpoints

Unix `4fc574e` passed 65 release fixtures under Bash 3.2.57. Windows
`ff9187d` passed 47 release fixtures and seven existing deployment
regressions under PowerShell 7.5.13 on Linux. The Windows follow-ups refuse
duplicate and unknown receipt providers and aliased target ancestors, and
pass the staged Chezmoi executable to its probe with an `.exe` suffix.

Targeted review reproduced two outstanding confinement failures. A real
Unix routed update with a synthetic subscription wrote through an aliased
Mihomo directory that ordinary apply rejected. On Windows, narrow scope
validation was followed by unconditional creation of unrelated config and
cache paths, which followed aliases outside the selected home. Unix plans
also advertised unrelated selections and disagreed with execution trace
labels. Keep path validation and planned work tied to the selected operation.
Manager replacement after interruption remains separately open.

The declared stable Mihomo policy identified the exact publisher metadata
for Linux and macOS on both x86-64 and AArch64 at 1.19.34. This probe used
metadata only. [Mihomo release assets](https://github.com/MetaCubeX/mihomo/releases/expanded_assets/v1.19.34)

## Replacement follow-up

A disposable Unix public update was killed immediately after the staged
Pixi executable replaced the live file. The process exited with SIGKILL,
the executable path remained present, and the previous receipt and backup
survived. With the fixture provider empty, ordinary apply restored the
accepted 9.9.9 executable and returned success. This checks the publication
boundary on the Unix working draft under Bash 3.2.57. Review must repeat
against an exact commit after the backup ownership follow-up.

Windows `01db6ee` confines manager-only setup to selected state. Its next
commit, `9d18748`, used .NET replacement but a synthetic receipt-matching
backup symlink could become the live executable. The same code removed
an unrelated `.chezmoi.exe.previous-personal` file on a successful update.
`cf6ae45` rejects reparse backups, restricts success cleanup to the
transaction's own backup, and tries offline recovery when the live leaf is
missing. Exact fixture review is underway on PowerShell 7.5.13 on Linux.
Native Windows PowerShell 5.1 and filesystem behavior remain open.

The exact Windows recovery review found that a device-created regular
backup with bytes matching the receipt could still be consumed by the
recovery scan, including a file with a GUID-shaped name. Matching bytes
authorize restoring a copy. Transaction ownership authorizes removing
the source. Eight existing recovery controls passed on PowerShell 7.5.13
on Linux, alongside this independently reproduced defect.

An exact Windows two-process probe paused an explicit update after
`File.Replace` and before the receipt write. Ordinary apply restored
2.74.1, then the publisher recorded 2.74.2. Both calls returned success
with 2.74.1 active. The equivalent public Unix draft probe paused after
replacing Pixi with 9.9.10. Ordinary apply restored 9.9.9 and both runs
returned success, with the updater reporting acceptance of 9.9.10.
Cover recovery and publication with the same exclusion through the receipt
write, including the shared receipt read-modify-write when components
differ. Plans remain read-only.

On Linux, an isolated native host probe verified util-linux `flock` and
Zsh's `zsystem flock` each excluded a second Bash process and released
after SIGKILL of the owning process. Apple publishes the Zsh module used
by the probe. Availability and behavior on the native macOS baseline
remain a platform gate. [Zsh module documentation](https://zsh.sourceforge.io/Doc/Release/Zsh-Modules.html#The-zsh_002fsystem-Module) [Apple Zsh module source](https://github.com/apple-oss-distributions/zsh/blob/main/zsh/Src/Modules/system.mdd)

Windows `bb5f376` stages and verifies a copy while retaining the recovery
source. All 56 release fixtures passed from that exact commit under
PowerShell 7.5.13 on Linux. The overlap fix is a separate change in review.
The Unix SIGKILL control also passed with Bash 3.2.57 explicitly selected
on PATH and an empty fixture provider during ordinary recovery.

The Mihomo draft's stop handler still performed unconditional cleanup using a
path computed from the shell PID. In an isolated fixture with an empty proxy
PID and an aliased cache parent, the cleanup removed a pre-existing marker
outside the selected home. Only cleanup of a privately created and confined
stage is authorized. An external proxy reuse needs no stage cleanup.

Unix `e2b6194` passed 73 fixtures and `373060e` passed 79 fixtures on
Bash 3.2.57. The latter proves regular backup staging and source
preservation. Its historical recovery authority needs separate review when
the live file has no receipt or the accepted record has no member digest.
The public scoped Unix plan now reports the same stage as execution and
keeps the destination absent. Independent plans still show unrelated Unix
agent and tool entries, and Windows `bb5f376` shows unrelated tools.

Windows `47f4416` passed 58 release fixtures on PowerShell 7.5.13 on
Linux, including the gated two-process overlap under the per-home lease.
The earlier `cf6ae45` existing Windows deployment suite ran 98 cases
with 95 passes and three skips. Native Windows, PowerShell 5.1, and
native Nu startup remain separate checks. An interrupted first Windows
publication that places verified bytes before writing a receipt still
requires manual disposition of the unreceipted file.

While reviewing the revised Mihomo stage tracking, a no-network fixture
found that the normal staged script lookup and the profile lookup create
separate temporary directories. The stop handler can clean only the first.
A second fixture used a symlinked managed script parent and confirmed the
profile function ran a synthetic script outside the home. Select one
confined script directory and use that selection throughout profile setup.

An independent exact Bash 3.2.57 review confirmed all three Unix authority
failures at `373060e`. A matching historical backup overwrote an unrecorded
device executable. A legacy receipt with no member digest allowed historical
9.9.9 to displace working accepted 9.9.10. An aliased receipt-state directory
was reported invalid after the live file was already replaced.

An exact `47f4416` PowerShell 7 review held the actual lease during publication.
The public plan returned the old accepted identity with identical home files
and modification times. Public apply waited before state preparation and
continued after the lease holder was killed. The offline manager-handler
fixture restored the prior identity with no network requests. A separate
fixture verified that malformed unselected Chezmoi value fields reject a
Pixi-only public plan while the scoped manager preflight and leased Pixi
handler succeed. Native Windows mutation still requires a native runner.

## Exact Mihomo checkpoint

`62b4276` ran 101 proxy fixtures with 99 passes and two skips on the
Linux verification host. Bash 3.2.57 was selected for subprocesses using
PATH, and the independent reproductions used the Bash 3.2.57 executable
directly. The four historical version, archive URL, and archive digest
tuples match the previous committed catalog.

The real public adapter with local release fixtures accepted
`--release-update mihomo` with no subscription and returned success,
without querying upstream or changing the binary. The plan included
ordinary stages. Adding `--proxy` and simulating the listener and profile
enabled both temporary and persistent code to resolve the same update.
The temporary path accepted a newer binary, followed by a second fetch
failure in the persistent path and a failure exit with the new receipt
already present. Select one named update handler even without a
subscription and keep temporary proxy resolution on the ordinary path.

Separate exact controls confirmed the persistent refresh and temporary
node-selection helpers execute through symlinked files, and publishing the
subscription consumes an existing regular `subscription-url.part`.
The scoped helper needs checks for the individual executable paths. The
subscription stage needs its own private, mode-0600 temporary file.

The `62b4276` native Mihomo handler resolved and installed 1.19.34
from the official GitHub asset listing on disposable Linux x86-64 with
Bash 3.2.57. The verified archive SHA-256 was
`2763f5b414527f7baf6dc57e3f82f3ab561eedf34bfd7c2f2cde1f7e592efe06`.
The executable reported 1.19.34 and its SHA-256
`5b6644c487e5dffae86b0e0e9bb5cec445579a3a9d03977c09576fee2aeefc01`
matched the mode-0600 receipt. After disabling curl, a healthy apply
reused the file and a missing executable was repaired byte-for-byte from
the cached archive. Direct transport attempts failed. This successful
run used the configured host HTTPS transport with curl over HTTP/1.1 and
invoked the binary handler only, without starting a proxy process.
[Official Mihomo publisher checksums](https://github.com/MetaCubeX/mihomo/releases/expanded_assets/v1.19.34)

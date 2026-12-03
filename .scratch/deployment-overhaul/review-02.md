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

# 06. Reconcile selected dotfiles safely

**Status:** ready-for-agent

**Blocked by:** 01, 03, 04, 05.

## What to build

An operator can preview, apply, inspect drift, and repair a scoped selection of files from the working tree.

- [ ] Reuse Chezmoi, native discovery, merge behavior, and derived-resource owners. Surface shell preparation, client policy, and owned scope in the lifecycle.
- [ ] Keep real-home and system changes explicit, simulated homes isolated, and legacy T9K confined.
- [ ] Rehearse fresh and existing layouts with a working-tree edit, targeted repair, protected device settings, bad destination, and read-only plan and status.

## Chezmoi scope rehearsal

Chezmoi 2.73.3 repaired one selected template in a disposable device using
an absolute target path and `--recursive=false`. It rendered the edited
working-tree template and preserved both a modified managed neighbor and a
device-created file. Scoped status left all target file fingerprints and the
existing state database unchanged. With no state database, `diff` left it
absent, while `init` created one. Render configuration for a read-only
operation in scratch before checking a selected home. Applying a target that
had been removed from the source returned an error and preserved the file.

Direct targeted apply followed a symlinked parent in a disposable device and
overwrote the marker it reached outside that device. Preflight every selected
target and its ancestors before applying any of them. Reuse the existing
copy-boundary guards, with normalized, managed target paths. Test both the
protected marker and exit status through the public adapter.
[Chezmoi target selection](https://www.chezmoi.io/reference/commands/apply/)
[Chezmoi status](https://www.chezmoi.io/reference/commands/status/)

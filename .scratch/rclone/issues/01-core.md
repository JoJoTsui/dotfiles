# 01: Common rclone, managed PVC remote, and shortcuts

Status: done
Blocked by: none

**What to build:** deploy rclone by default on macOS and Windows, manage the
`pvc:` remote without owning device credentials or T9K forwarding, and expose
portable pull/push/list shortcuts.

- [x] Common package pin and macOS installer floor.
- [x] Shared remote overlay rendered into POSIX and Nu environments.
- [x] Existing `rclone.conf` preservation.
- [x] POSIX wrappers and Nu shortcuts.
- [x] macOS and native Windows Nu discovery wiring.
- [x] Focused behavior tests and documentation.

## Comments

The operator confirmed the `pvc-pull`, `pvc-push`, and `pvc-ls` interface and
the deployment/shell test boundaries. No live T9K connection is part of the
acceptance checks.

### Verification

- `tests.test_rclone`: 4 tests passed, including real rclone remote recognition
  and Bash/Zsh/Nu argument forwarding through a fake executable.
- Focused macOS, deployment, installer, Nu completion, provider, override, and
  shell regression suites passed. The deterministic Windows fixture reported
  98 tests with 87 native/PowerShell skips on this host.
- Pixi resolved `rclone==1.76.0` for `linux-64`, `linux-aarch64`, `osx-64`,
  `osx-arm64`, and `win-64`.
- Native macOS acceptance passed with `acceptance: true`, rclone v1.76.0, both
  installation/reapplication scenarios, native remote/shortcut discovery, and
  49 behavior tests with zero skips. The report is
  `/private/var/folders/s1/j5nmfngn1hn8cryh2s_vyc5h0000gn/T/opencode/rclone-native-macos-cached.json`
  and names source digest
  `09baf0d146aea446eaa8e484dbbc8f8b07ae69c539dd458044d8db2a3d3ad12f`.
- Native Windows execution remains unrun on this host. ShellCheck was
  unavailable; POSIX/Bash/Zsh syntax checks and `git diff --check` passed.

### Incremental macOS deployment

The existing-settings rehearsal passed all 42 tests and its projected home
applied successfully. The authorized live source apply then left no Chezmoi
drift. The device's `rclone.conf` checksum and `0600` mode stayed unchanged.
POSIX and native Nu both discovered `pvc:`, all three shortcut wrappers were
executable, and a read-only `pvc-ls /t9k/mnt --max-depth 1` returned 59 entries
through the existing notebook forwarder. No copy or T9K lifecycle command ran.

The protected pre-apply backup is
`/private/var/folders/s1/j5nmfngn1hn8cryh2s_vyc5h0000gn/T/opencode/dotfiles-rclone-backup-wyr6h7c2`.

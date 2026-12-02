# Managed rclone and PVC shortcuts

Status: done

## Problem

The current Mac's rclone install, `pvc:` SFTP remote, notebook forwarding, and
copy history are device-managed. The repository deploys to macOS and native
Windows by default but does not install rclone or provide portable shortcuts.

## Decision

- Add rclone 1.76.0 to the common catalog for every platform and adopt a
  compatible Homebrew command on macOS.
- Render the `pvc:` SFTP values from `.chezmoidata.toml` as a remote-specific
  environment overlay. Preserve the device's `rclone.conf`, other remotes,
  credentials, SSH keys, and `known_hosts`.
- Provide `pvc-pull`, `pvc-push`, and `pvc-ls` in POSIX shells/Git Bash through
  executable wrappers and in Nushell through an adjacent module. Native macOS
  and Windows Nu discovery copy the module.
- Leave `t9k-pf`, `t9k`, `kubectl`, notebook URLs, and forwarding lifecycle to
  the operator.

## Acceptance

1. macOS and native Windows plans select rclone by default; macOS records the
   Homebrew adoption floor and all platforms retain the exact Pixi fallback.
2. Simulated macOS and Windows applies render the same remote values, preserve
   an existing device config, and publish the Nu module to the canonical path.
3. Real rclone recognizes `pvc:` from the rendered environment without reading
   a device config or making a network request.
4. Bash, Zsh, and Nu forward paths, optional destinations, and rclone flags to
   `copy`/`lsd` through a fake executable.
5. Native macOS validation passes. Native Windows execution is reported as
   unavailable on this host and remains covered by its public fixture/native
   gate rather than being claimed as passed.

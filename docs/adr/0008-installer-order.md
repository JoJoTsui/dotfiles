---
status: accepted
---

# Resolve commands through a per-platform installer order

Adopt compatible commands before installing anything. Homebrew is useful
on an existing Mac, but bootstrapping it would run an unpinned installer
outside the account home. Use only a device-provided Homebrew. Formula and
cask writes require an authorized account-home apply, even when the destination
is outside the home.

An installer updates on its own schedule. Accept a version floor where
compatible and retain a pinned fallback. Atuin needs an exact match because
history migration depends on its storage schema. Preserve incompatible device
installs and stop on conflicts with unowned launcher files.

The [installer catalog](../../deployment/installer-tools.tsv) and
[common pins](../../deployment/common-tools.tsv) define the choices.
[Provider tests](../../tests/test_common_providers.py) cover group adoption,
Atuin and Pixi fallback. [Installer tests](../../tests/test_installer_tools.py)
cover missing Homebrew and write authority. For coding agents, see
[ADR 0011](0011-agent-provider-chain.md), which supersedes the exact Codex
exception in [ADR 0009](0009-adopt-matching-macos-codex.md).

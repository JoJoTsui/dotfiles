---
status: accepted
---

# Install coding agents through a per-agent provider chain

A Bun launcher once shadowed Homebrew's Kimi 2.6.2 with 2.4.1 and OpenCode
2.3.0 with 2.2.5 on the same Mac. Resolve ownership per platform using
[ADR 0008](0008-installer-order.md). Let the
[agent catalog](../../deployment/agents/providers.tsv) choose providers
and the [path tests](../../tests/test_path_precedence.py) check which
executable the shell actually finds.

Homebrew updates independently. A version floor avoids reinstalling after
each upgrade, at the cost of different builds across Macs. This supersedes
[the exact Codex exception](0009-adopt-matching-macos-codex.md). Keep a
pinned fallback for offline recovery and exact device overrides. Keep the
parallel Pixi copy of Codex for diagnostics without giving it precedence.

See the [plan checks](../../tests/test_agent_catalog.py),
[adoption and fallback tests](../../tests/test_macos_brew_first.py) and
[launcher checks](../../tests/test_agent_updates.py). Use
`dotfiles-agents status` to investigate drift on a device.

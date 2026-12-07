# 04. Reconcile selected agents and Herdr integrations

**Status:** ready-for-human

**Blocked by:** 02, 03.

## What to build

An operator installs and updates selected clients and their integrations without changing tracked locks or rolling versions.

- [ ] Share provider selection and accepted state. Stage Bun resolutions with device-owned locks and verify native client releases through the common provider contract.
- [ ] Expose explicit selection, install, update, and status for Herdr itself on its supported targets. Adopt a qualifying device installation when selected. Observe the running server separately and preserve its panes during ordinary apply and update.
- [ ] Migrate old installs, recognized launcher links, and adopted packages. Preserve clients, hooks, auth, configs, sessions and unselected installs. Keep Herdr the official integration writer. Reconcile a broken selected integration on ordinary apply.
- [ ] Prove cold, warm, migration, explicit update, failed activation, selected integration repair, and saved Codex resume behavior through the relevant entry points.

## Comments

A disposable loopback registry and Bun 1.4.2 resolved an unconstrained first installation at 1.0.0. With 1.1.0 available, a warm frozen install retained 1.0.0 and identical lock bytes. Removing the installed CLI file and running a frozen install in the same prefix left the file missing. Rebuilding `node_modules` from the accepted lock restored both the file and 1.0.0. Explicit `bun update <package>` advanced the installed version and lock to 1.1.0. Test the missing-file case through agent repair and stage a clean generation from the accepted device lock.

Qoder relies on the publisher's per-version manifest and exact host artifact checksum. Today its default version accommodates hosts that lack AVX and AVX2 and need the manifest's Linux baseline build. Choose an eligible stable artifact using its actual target and CPU capability. Preserve a healthy accepted older build when the current candidate lacks the required asset. Cold installation and explicit updates need coverage for both target classes. [Current repository installation contract](../../../docs/AGENT_INSTALLATION.md)

## Verification (2026-12-07)

`tests/test_herdr_integrations.py` ran 36 tests: OK. They cover the selected-agent
integration install (only missing/outdated kinds), current integrations left
alone, an agent without a kind never passed to Herdr, the recorded
`herdr.tsv`, the generated Herdr skill in every managed root, targeted Codex
launcher/hook repair, and saved Codex resume registration.

Still open: Herdr itself is documented as optional and self-managed
(`docs/HERDR.md`), so the deployment has no provider row, selection,
install/update/status command, or pane-preserving update path for the Herdr
binary. Adding those is a design change to the agent provider model and needs
the provider work from tickets 02/03 first.

The missing Herdr lifecycle needs one decision before implementation:

1. Keep Herdr self-managed, as `docs/HERDR.md` says today, and narrow this
   ticket to the integrations (already verified). The `herdr update` and
   `herdr status server` commands remain the operator's.
2. Add a `device` provider kind to the agent provider catalog: it adopts an
   existing Herdr at or above a floor, never installs one, exposes it through
   `--agents herdr` and `dotfiles-agents status`, and runs `herdr update` only
   on an explicit update. The running server is observed with
   `herdr status server --json` and never restarted by an ordinary apply.
3. Install Herdr through the common Pixi tools like any other pinned CLI,
   which gives up its self-update and needs a repository pin.

## Decision (2026-12-07)

The operator chose Pixi management for the Herdr binary. `deployment/common-tools.tsv` now pins `herdr==0.9.5` with `herdr=herdr` exposed on Unix, and `dot_config/dotfiles/pixi-global.toml.tmpl` renders it into the desired registry. `docs/HERDR.md` no longer recommends the curl installer or `herdr update` on a managed host. The running server is observed separately and is never restarted by an ordinary apply or update.

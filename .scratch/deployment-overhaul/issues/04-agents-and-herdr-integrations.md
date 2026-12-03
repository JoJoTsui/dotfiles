# 04. Reconcile selected agents and Herdr integrations

**Status:** ready-for-agent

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

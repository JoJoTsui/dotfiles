# 04. Reconcile selected agents and Herdr integrations

**Status:** ready-for-agent

**Blocked by:** 02, 03.

## What to build

An operator installs and updates selected clients and their integrations without changing tracked locks or rolling versions.

- [ ] Share provider selection and accepted state. Stage Bun resolutions with device-owned locks and verify native client releases through the common provider contract.
- [ ] Expose explicit selection, install, update, and status for Herdr itself on its supported targets. Adopt a qualifying device installation when selected. Observe the running server separately and preserve its panes during ordinary apply and update.
- [ ] Migrate old installs, recognized launcher links, and adopted packages. Preserve clients, hooks, auth, configs, sessions and unselected installs. Keep Herdr the official integration writer. Reconcile a broken selected integration on ordinary apply.
- [ ] Prove cold, warm, migration, explicit update, failed activation, selected integration repair, and saved Codex resume behavior through the relevant entry points.

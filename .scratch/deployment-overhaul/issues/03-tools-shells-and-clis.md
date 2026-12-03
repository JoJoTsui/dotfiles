# 03. Reconcile tools, shells, and CLIs by selection

**Status:** ready-for-agent

**Blocked by:** 02.

## What to build

An operator can inspect, apply, repair, and explicitly update the selected tools, bundles, and supported shells.

- [ ] Share package intent, remove rolling package pins, and preserve installer order, adoption, native shell choices, capabilities, and local entries and overrides.
- [ ] Apply the same explicit-update policy to the opt-in K-Dense setup. Preserve its three separate environments and proven interpreter and backend compatibility requirements. Keep the environment resolution and rollback evidence on the device.
- [ ] Repair accepted installs and generated shell resources. Scope update to declared selections and necessary dependencies. Expose adopted, provisioned, and observed state.
- [ ] Verify profile and bundle selection, local registries, independent shell startup, and standalone and interactive Nu startup where applicable.

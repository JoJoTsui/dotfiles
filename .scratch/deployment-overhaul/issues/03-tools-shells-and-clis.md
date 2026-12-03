# 03. Reconcile tools, shells, and CLIs by selection

**Status:** ready-for-agent

**Blocked by:** 02.

## What to build

An operator can inspect, apply, repair, and explicitly update the selected tools, bundles, and supported shells.

- [ ] Share package intent, remove rolling package pins, and preserve installer order, adoption, native shell choices, capabilities, and local entries and overrides.
- [ ] Apply the same explicit-update policy to the opt-in K-Dense setup. Preserve its three separate environments and proven interpreter and backend compatibility requirements. Keep the environment resolution and rollback evidence on the device.
- [ ] Repair accepted installs and generated shell resources. Scope update to declared selections and necessary dependencies. Expose adopted, provisioned, and observed state.
- [ ] Verify profile and bundle selection, local registries, independent shell startup, and standalone and interactive Nu startup where applicable.

## Comments

A disposable local-channel probe with Pixi 0.83.0 found that an unconstrained global manifest retained a healthy 1.0.0 installation after 1.1.0 appeared. Recreating only a missing exposed launcher advanced the installation to 1.1.0 during ordinary `pixi global sync`. After removing the package executable inside the prefix, sync failed to repair it. The selected `pixi global update` advanced to 1.2.0. Supplying the accepted 1.2.0 resolution in the disposable device manifest let sync rebuild a missing prefix at 1.2.0 while 1.3.0 was available.

In the managed repair test, remove the launcher and the installed executable in separate scenarios with a newer compatible artifact available. One exact package proved the local-resolution mechanism in the probe. An environment with transitive dependencies needs proof that it repairs from its accepted closure and preserves unrelated device registry entries. Treat a missing receipt or a healthy warm sync as separate cases. [Pixi global sync](https://pixi.prefix.dev/latest/reference/cli/pixi/global/sync/), [Pixi global update](https://pixi.prefix.dev/latest/reference/cli/pixi/global/update/)

For the isolated Python stacks, uv can prefer installed versions on ordinary resolution and compile an exact requirements output at a device-owned path. Rebuilding an empty environment from broad requirements can still resolve differently. Verify the accepted environment against its recorded resolution while preserving actual interpreter and backend compatibility. [uv resolution preferences](https://docs.astral.sh/uv/concepts/resolution/#dependency-preferences), [uv environment locking](https://docs.astral.sh/uv/pip/compile/)

## Accepted dependency closure

A real Pixi 0.83.0 fixture used a temporary local Conda channel and a package
with one transitive dependency. Removing the prefix and retaining only the
direct package's exact version kept that package at 1.0.0 but advanced its
dependency from 1.0.0 to 1.1.0. Rebuilding from device-generated constraints
for the complete installed package set restored each original version,
build, SHA-256 and the expected dependency payload. Adding the recorded
SHA-256 to the constraints also made Pixi refuse changed bytes republished
under the same dependency version and build.

Use installed artifact metadata to retain enough device state for accepted
repair. Keep repository declarations free of the resulting concrete versions
and hashes. Retain device-owned manifest entries, and stage and verify the
whole accepted package set before switching launchers.
[Pixi package specifications](https://pixi.prefix.dev/v0.77.1/concepts/package_specifications/)

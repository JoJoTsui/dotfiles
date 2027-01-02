# Preserved optional inventory

`legacy-pixi-global.toml` and `legacy-bun-package.json` preserve the inventories
used to plan the migrations. Bootstrap applies the current
[common](../common-tools.tsv), [bundle](../bundle-tools.tsv), and
[installer](../installer-tools.tsv) catalogs. Use the public plan for the target
role and consult [bundle requirements](../bundles.tsv) before selecting a bundle.
The [installer order](../../docs/adr/0008-installer-order.md) describes when
macOS can adopt Homebrew packages.

The Linux-specific developer inventory adds specialist tools to the common
catalog. Select `--bundles developer,developer-portable` for the maintained
Linux developer inventory and its optional settings, or `developer-portable`
on another supported platform as a compatibility/configuration selector. All
former portable packages are common defaults; the portable selector adds no
package rows. This split does not uninstall previously deployed tools. Both
roles have the same bundle selection rules. No bundle is selected by default.
Use `--bundles bio,gpu` or `DOTFILES_BUNDLES`; explicit CLI selection overrides
the environment, and `none` selects none.

The `bio` bundle has 12 environments. On Linux and WSL, `bio-extra` separately
selects DuckDB CLI, GDC Client, KMC, Salmon and Sambamba, plus the
common-catalog curl environment. Select `--bundles bio,bio-extra` for both
sets of tools.

Each tool retains an independent environment. This permits tgv's older HTSlib
constraint to coexist with the current samtools environment and keeps optional
KMC's Python constraint independent of common Python. On Linux and WSL,
the common `duckdb` environment exposes the Python API as `duckdb-python`.
The optional `duckdb-cli` environment exposes `duckdb` for SQL queries.

All platforms expose `ast-grep` for structural code searches. The package's
`sg` alias stays private to avoid shadowing the Linux system command.
Linux, WSL and macOS include ShellCheck and shfmt for `dotfiles-dev-check shell`.
Managed Node is common, and no version manager is
initialized automatically. Eza and fzf are the default directory lister and
fuzzy finder; lsd and skim are common alternatives on their declared targets.
Existing device installations remain intact when those tools are omitted.

## Explicit coreutils and migration

The common uutils environment exposes only its `coreutils` multicall command:
use `coreutils ls`, `coreutils cp`, or another explicit subcommand. System
utilities retain their ordinary names, and Nu's structured built-ins retain
their normal behavior. The uutils library `libstdbuf.so` stays a package
resource.

For an existing installation, an ordinary reapply includes the common uutils
environment. The registry merge retires only known former identity mappings
such as `cp=cp` inside that environment. It preserves custom aliases, modified
mappings, other environments, dependencies, and channels. Unselected optional
environments are preserved. `--bundles none` deselects optional bundles but not
common tools, so it does not prevent this common-coreutils migration.

Before the first alias migration, the merger saves the exact previous registry
as `~/.pixi/manifests/pixi-global.toml.before-coreutils-namespacing.bak` with
private permissions. Reapplication preserves that backup. Validation failures
leave the registry untouched. For rollback, restore the backup and run
`pixi global sync`, or reapply the previous source with its former alias map.
Both rollback paths intentionally restore the old command replacements; the
backup does not downgrade packages or remove device data. Keep it private and
stop concurrent Pixi operations while restoring it.

Herdr/Zellij settings deploy only with `developer`; the bio helper deploys only
with `bio`. Desktop supplies Zed without Firefox. Firefox package rows are
disabled and its legacy launcher is always ignored. Deselection or omission
never deletes an existing device Firefox installation.
Source application creates a separate desired
`~/.config/dotfiles/pixi-bundles.toml`. The installer merges common and selected
bundle entries atomically into the device registry before one Pixi sync. It
verifies all selected command exposures. Deselection neither deletes registry
entries nor silently uninstalls tools or previously deployed optional settings.

GPU drivers/devices, a graphical session, cloud/service accounts, reference
data, and project-specific SDKs are host or setup-on-use prerequisites. Package
installation does not provision those facilities. The tested Linux bundle
resolution baseline is glibc 2.28; macOS desktop requires macOS 14.2 or newer.
Actual WSL, macOS, Windows, GUI, and GPU telemetry checks are separate from a
Linux solver or help/version diagnostic.

Preserve bootstrap-only ownership as well: gping 1.21.0's earlier Linux release
installation, Rust compiler/toolchain setup, Lark CLI, and Headroom's optional
local service. Rustup itself is now a pinned common manager installed without
a default toolchain; `cargo`/`rustc` use requires deliberate toolchain setup.
Headroom's MCP is disabled until its optional capability is configured. The
historical Gping upstream release and Lark CLI remain discoverable in the
legacy bootstrap/Bun inventory; they are setup-on-use capabilities rather than
implicit defaults. Lark account/app prerequisites and Headroom's local service
are not activated by a tool bundle. Neither a legacy version seed nor its
presence on the current device is new-target execution evidence.

Common deployment does not install these specialist tools or enable their
dependent configuration. Selecting fewer tools must preserve existing device
installations; changes to owned entries merge with the device's registry.

Validation and remaining runtime limits: [bundle evidence](../../docs/validation/bundles.md).

# 08. Retire rolling pins and verify the platform matrix

**Status:** ready-for-agent

**Blocked by:** 02, 03, 04, 05, 06, 07.

## What to build

The complete lifecycle works without repository version and lock maintenance, with evidence for each claimed native behavior.

- [ ] Audit consumers then remove old catalog pins, manual lock maintenance, obsolete update paths, and outdated checks and documentation. Keep true compatibility requirements and standalone fixture versions.
- [ ] Use standards and spec review on the combined branch. Fix and retest the findings. Record exact revision and scenario outcomes.
- [ ] Pass isolated applications and relevant native Linux, macOS, WSL and Windows checks. Identify unsupported and unverified scenarios using authoritative results.

## Comments

Remaining pin consumers observed at integration revision `238c1b8`. Recheck this inventory against the final revision.

| Owner | Live inputs and consumers to audit |
| --- | --- |
| 02 | Unix bootstrap manager constants and checksums, Windows asset metadata and native asset installers, Magpie's release table and rendered copy, Mihomo's permanent and temporary startup paths, and the Atuin history compatibility checks. |
| 03 | The common and optional bundle package catalogs, their desired Pixi manifests, and the opt-in K-Dense requirements. The latter are live inputs to `deployment/kdense/ensure_envs.sh`, which provisions three independent environments. |
| 04 | The coding-agent provider catalog, nine tracked Bun locks and their package manifests, the native agent release path, and the Herdr installer and integration entry points. |
| 05 | The tracked skill resolution lock, both skill loaders, explicit legacy apply, the skill update helper, and the smoke gates. |
| 08 | The pin updater and its public callers, portable and native assertions that derive their expectations from tracked pins, and live documentation and CI commands. Review archived inventories, CI tooling identities, and deterministic fixtures in context. Their immutable identities may remain when they do not drive a managed installation. |

# 02. Resolve verified bootstrap and native releases when needed

**Status:** ready-for-agent

**Blocked by:** 01.

## What to build

New devices resolve qualifying upstream artifacts, and existing devices repair or explicitly update the selected native installation.

- [ ] Share resolution, verification, and installation recording after the minimal native first stage. Reuse native release and publication primitives.
- [ ] Migrate managers/runtimes, native Windows assets including PortableGit, Magpie, Mihomo including the temporary deployment instance, and the Atuin installation and history compatibility contract.
- [ ] Test correct and wrong target, missing trust evidence, accepted repair, explicit update, and failure preservation. Use a trusted alternative or report unavailable when verification is missing.

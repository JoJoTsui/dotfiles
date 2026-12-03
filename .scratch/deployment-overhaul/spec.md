# Dotfiles lifecycle overhaul

Status: ready-for-agent

## Problem Statement

Both public adapters implement portions of the same deployment policy. Updating an agent requires editing the checkout and regenerating tracked locks. Device owners need predictable repair, customizable selection, and an explicit way to recover saved Herdr sessions after an abnormal reboot. The native platforms need evidence that the capabilities claimed for them actually work.

## Solution

Use one deployment plan to select and order independently owned stages and native adapters for first launch and platform-specific execution. Keep provider, channel, platform, and compatibility policy in the source. Resolve a missing install when needed and record the accepted result on the device. Explicit scoped updates advance accepted installations. Explicit restore prepares the saved route before handing an eligible durable session back to Herdr.

## User Stories

1. As a maintainer, I want to change common stage selection once so that native adapters agree.
2. As an operator, I want an offline plan before first install so that I can inspect selection without downloads or writes.
3. As an operator, I want the apply trace to match the plan so that I can diagnose where a run stopped.
4. As a macOS operator, I want cold bootstrap from system Bash 3.2 so that I need no separate language install.
5. As a Windows operator, I want cold bootstrap from PowerShell 5.1 so that I need no WSL shell.
6. As an operator, I want to select platform, architecture, role, and optional dependencies independently so that I can customize a device.
7. As a maintainer, I want one owner for each shared provider declaration so that adding a provider does not require maintaining equivalent platform metadata.
8. As an operator, I want cold install to resolve an eligible stable candidate so that the checkout needs no rolling version changes.
9. As an operator, I want ordinary apply to keep accepted versions so that config changes cannot silently upgrade executables.
10. As an operator, I want missing launchers and payloads repaired from the accepted installation so that repair is predictable.
11. As an operator, I want a clear failure when accepted bytes are no longer available so that replacing them remains my choice.
12. As an operator, I want a scoped explicit update so that unrelated packages, settings, and skills stay untouched.
13. As an operator, I want a failed managed upgrade to leave the previous usable installation available so that I can retry.
14. As an operator, I want policy, last accepted result, and live observations reported separately so that I can diagnose drift.
15. As an operator, I want release verification and capability probes before activation so that a bad candidate stays inactive.
16. As a device owner, I want valid existing provider choices and version overrides respected so that managed defaults do not take them over.
17. As an operator, I want tools, shells, and startup resources selected together so that their dependencies are visible.
18. As an operator, I want selected agents, launchers, and Herdr integrations reconciled together so that installation yields usable clients.
19. As a device owner, I want conversations, authentication, personal hooks, and client settings preserved during updates.
20. As an operator, I want selected skill updates to follow declared sources so that I no longer edit a repository lock.
21. As a device owner, I want personal skills and disabled integration policy respected so that updates preserve discovery ownership.
22. As a device owner, I want to inspect and apply selected dotfiles from the working tree so that I can repair owned settings and preserve device settings.
23. As an existing operator, I want historical managed installations recognized so that I can migrate with a recovery path.
24. As a Herdr user, I want post-interruption recovery to start only after I request it.
25. As a Herdr user, I want a saved required-proxy session to stay pending when its route is unavailable.
26. As a Herdr user, I want the same durable session in its saved workspace so that I can continue with the saved provider, model, and reasoning effort where supported.
27. As a Herdr user, I want retried or interrupted recovery to preserve snapshots and avoid duplicate agents.
28. As a maintainer, I want native results tied to the tested revision and scenario so that a simulated result and a host restart each support the right claim.
29. As a Herdr user, I want to select a managed Herdr install or use my existing one so that I can inspect its CLI, running server, and integration status through the same lifecycle.

## Implementation Decisions

- Keep the Bash and PowerShell public adapters, flags and precedence, working-tree application, explicit home isolation, and existing standalone commands. A shared engine may use a managed runtime after bootstrap. Offline planning and the first installer must work from Bash 3.2 and PowerShell 5.1. Start with one ordered contract for stage selection, native handlers, and network policy. Plan and dispatch consume the same resolved sequence. Each stage keeps ownership of its own writes and errors.
- Expose offline plan, read-only status, scoped apply and repair, and explicit scoped update through the public deployment commands. Existing wrappers forward lifecycle decisions. Use shared component selection and device overrides. Preserve native platform capabilities, installer order, shell choices, and role distinctions.
- Replace rolling installation versions, digests and locks for managers, packages, native releases, agents, and skills with provider declarations. Retain genuine compatibility floors or capability probes. Provider-owned locks and automatically generated installation records live in device state. Existing workflow tooling and deterministic fixture identifiers outside deployment policy are out of scope.
- A selected missing install resolves a stable compatible candidate. Healthy accepted outputs are reused. Repair keeps the accepted identity or reports that an explicit update is needed. Adopted binaries retain installer/device ownership and expose live changes if upgraded externally. Keep optional device-owned version overrides under their provider rules. Adopt historical managed installs only where existing state or validated bytes prove ownership.
- Data recorded at acceptance includes provider, target, resolved identity, integrity evidence as applicable, and successful capability probes. Publish only after verification. Preserve a usable previous generation where the deployment owns publication. Report the installer’s actual guarantees for device-owned installs. An installation record by itself cannot make an unhealthy command healthy.
- Verify native artifacts with publisher-supported authenticated metadata or a trusted package manager. Preserve an existing install when verification fails. Report an unavailable cold-install provider when no qualifying source works. Exclude secrets from the plan, status, receipts, and diagnostics.
- Keep Chezmoi as the copy-mode source reconciler and make scoped preview, drift, and repair available with the same profile and selected home. Keep native discovery, shell completion publication, and client settings merge at their existing ownership seams. Keep legacy T9K adapters explicit and confined.
- Herdr owns its official integrations, saved layout, and durable references, and the client owns session identity. Explicit recovery verifies the required proxy and gateway, then hands the eligible session to Herdr. Required routes stay pending when unavailable. Direct fallback is allowed for a saved policy that permits it. Distinguish process ready, route ready, server ready, client attached, and session confirmed. Account for Herdr's default-on upstream restore so that ordinary managed invocation cannot bypass the explicit opt-in. Preserve unmanaged settings and disclose the behavior of unwrapped vendor commands.
- Supersede the old pin-ownership decisions when their implementation is migrated. Keep installer order, native execution boundaries, proxy ownership, and provider-neutral Codex resume. Retire the old pin checks and update code after the last operational consumer migrates.

## Testing Decisions

- Validate through the public bootstrap commands, managed apply, status, update, restore, and source preparation paths. Use fixtures for controlled provider and process failures and actual tools to establish native behavior.
- Cover no-write plan and status, cold install, warm apply, accepted repair, scoped update, failed candidate and interrupted publication, existing state migration, and device ownership. Exercise unavailable provider metadata and wrong-architecture candidates.
- Run the portable plan matrix, both legacy Linux profile simulations and rendered Nu startup, and applicable Linux, macOS, WSL and Windows gates. Use an actual attach after killing a disposable Herdr server. Verify actual host restart separately. Record revision and scenario outcome including unavailable native runs.

## Out of Scope

Real account-home application, installing packages into the operator account, external publication, and rebooting the user's host need their existing authority and deployment gates. Agent transcript formats, credential ownership, automatic startup services, and project indexing are unchanged by this work.

## Further Notes

Baseline: `ee21ae6799431e14720ba82d60e775e0a02cac18`. Existing version edits stay in the original checkout. Pi implements the ticket frontier with its configured default model. Codex owns design, standards and spec review, repair guidance, and integration acceptance. The adjacent research memo explains the design evidence.

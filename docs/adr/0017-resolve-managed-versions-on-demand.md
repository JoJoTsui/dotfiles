---
status: proposed
---

# Resolve managed versions on demand

The previous deployment policy stores exact versions, digests, and locks in
source control. It couples normal operating changes to an upstream version
update schedule and assumes the checkout describes every installed device.
Device overrides already show where that assumption fails.

Repository policy will declare the eligible providers, release channels,
compatibility requirements, and supported targets. A cold install resolves
and validates a stable candidate. An ordinary apply reuses healthy accepted
installations and repairs their accepted bytes. Explicit scoped update can
resolve a newer candidate. If the accepted bytes are unavailable, repair
reports that finding and leaves replacement to the operator.

Record the accepted identity and the evidence used to trust it in device
state. Keep provider locks there when necessary to reproduce a managed
candidate. The native adapter validates the exact artifact against provider
metadata or obtains it from a trusted package manager before publication.
Existing local overrides and legitimate externally owned installations stay
under their current ownership.

Resolving the latest version on every apply would remove pin files but make
a configuration repair an upgrade. Keeping one generated repository lock
would preserve the rolling source update obligation. Device records give a
working installation a stable repair target and let different devices
advance independently. A provider may stop offering an old artifact, so a
repair needs locally retained or otherwise verifiably retrievable bytes.
A native provider without a trusted verification mechanism cannot install a
new binary through this path. Verification detects substituted artifacts
relative to the trusted metadata, with trust in the publisher still required.

This decision supersedes the repository-default pin portions of
[ADR 0006](0006-pinned-versions-have-one-owner.md) and
[ADR 0010](0010-device-version-overrides.md) as their consumers migrate.
